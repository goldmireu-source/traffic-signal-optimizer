"""
교차로별 교통신호 에이전트.

각 교차로에 하나씩 배치되어:
- 자신의 방향별 대기행렬·하류 점유율 감시
- 오케스트레이터의 지시(DIRECTIVE) 수신 및 실행
- 현재 상태(STATE_REPORT) 주기적 오케스트레이터 보고
"""

from typing import Dict, List, Optional
import config
from agents.base_agent import BaseAgent, AgentRole
from simulation.traffic_light import TrafficLight


# 하류 도로 점유율이 이 값 이상이면 "막힘" 으로 판단
DOWNSTREAM_BLOCK_THRESH = 0.80

# 대기행렬 수가 이 값 이상이면 "심각 정체" 로 판단
QUEUE_SEVERE_THRESH = 8

# 상태 보고 주기 (시뮬레이션 스텝)
REPORT_INTERVAL_STEPS = 30

# 자율 녹색 연장 최대치 (오케스트레이터 지시 없이)
AUTO_EXTEND_MAX = 8.0


class IntersectionAgent(BaseAgent):
    """
    단일 교차로 전담 에이전트.

    오케스트레이터가 발행한 DIRECTIVE 를 받아 신호를 조작하며,
    주기적으로 STATE_REPORT 를 오케스트레이터에게 전송한다.
    """

    def __init__(self, intersection_id: str, simulator):
        agent_name = f"ia_{intersection_id}"
        super().__init__(agent_name, AgentRole.OPTIMIZER)
        self.intersection_id = intersection_id
        self.simulator = simulator

        self._step_count = 0
        self._last_action: str = "초기화"
        self._last_queue_per_dir: Dict[str, int] = {}
        self._last_downstream: Dict[str, float] = {}
        self._report_offset = hash(intersection_id) % REPORT_INTERVAL_STEPS

    # ── 공개 API ──────────────────────────────────────────────────────────────

    def tick(self):
        """시뮬레이션 step() 마다 호출."""
        self._step_count += 1
        self._process_messages()

        # 자율 로컬 판단 (오케스트레이터 지시 없이)
        if self._step_count % 10 == 0:
            self._autonomous_adjust()

        # 주기적 상태 보고
        if (self._step_count + self._report_offset) % REPORT_INTERVAL_STEPS == 0:
            self._report_state()

    def get_state(self) -> Dict:
        """오케스트레이터가 직접 읽는 최신 상태 스냅샷."""
        tl = self._get_traffic_light()
        queue_map = self._measure_queues()
        downstream_map = self._measure_downstream()
        total_queue = sum(queue_map.values())
        green_dirs = tl.get_green_directions() if tl else []
        is_green = tl.is_in_green() if tl else False
        remain_green = tl.get_remaining_green_time() if tl else 0.0
        return {
            'intersection_id': self.intersection_id,
            'queue_per_dir': queue_map,
            'total_queue': total_queue,
            'downstream_occ': downstream_map,
            'green_dirs': green_dirs,
            'is_in_green': is_green,
            'remain_green': remain_green,
            'last_action': self._last_action,
        }

    # ── 내부 메서드 ───────────────────────────────────────────────────────────

    def _process_messages(self):
        """AgentBus 수신 메시지 처리."""
        for msg in self.receive_all():
            if msg.msg_type == 'DIRECTIVE':
                self._execute_directive(msg.payload)

    def _execute_directive(self, directive: Dict):
        """
        오케스트레이터의 지시 실행.

        directive 구조:
          {
            'action':  'EXTEND_GREEN' | 'EARLY_TRANSITION' | 'HOLD',
            'params':  { 'extra': float, ... }
          }
        """
        tl = self._get_traffic_light()
        if tl is None:
            return

        action = directive.get('action', '')
        params = directive.get('params', {})

        if action == 'EXTEND_GREEN':
            extra = float(params.get('extra', 5.0))
            tl.extend_green(extra)
            self._last_action = f"녹색연장 +{extra:.0f}s"
            self.log(f"[지시수행] {self._last_action}")

        elif action == 'EARLY_TRANSITION':
            tl.trigger_early_transition()
            self._last_action = "조기전환(황색)"
            self.log(f"[지시수행] {self._last_action}")

        elif action == 'HOLD':
            # HOLD = 아무것도 하지 않음 (연장/조기전환 모두 금지)
            self._last_action = "대기(HOLD)"
            self.log(f"[지시수행] {self._last_action}")

    def _autonomous_adjust(self):
        """
        오케스트레이터 지시와 무관한 로컬 자율 최적화.
        심각 정체 방향이 현재 녹색이면 소량 연장.
        하류가 꽉 막혔으면 조기전환.
        """
        tl = self._get_traffic_light()
        if tl is None or not tl.is_in_green():
            return

        queue_map = self._measure_queues()
        downstream_map = self._measure_downstream()
        green_dirs = tl.get_green_directions()

        # 현재 녹색 방향의 최대 대기열
        green_queue = max((queue_map.get(d, 0) for d in green_dirs), default=0)

        # 하류가 모두 막혀있으면 조기전환
        if green_dirs:
            downstream_blocked = all(
                downstream_map.get(d, 0.0) >= DOWNSTREAM_BLOCK_THRESH
                for d in green_dirs
            )
            if downstream_blocked and green_queue < 3:
                tl.trigger_early_transition()
                self._last_action = "자율-하류막힘→조기전환"
                return

        # 심각 정체 → 소량 자율 연장
        if green_queue >= QUEUE_SEVERE_THRESH:
            tl.extend_green(3.0, max_total_extension=AUTO_EXTEND_MAX)
            self._last_action = f"자율-심각정체({green_queue}대)→연장3s"

    def _report_state(self):
        """오케스트레이터에게 STATE_REPORT 전송."""
        state = self.get_state()
        self.send('network_orchestrator', 'STATE_REPORT', state)

    def _measure_queues(self) -> Dict[str, int]:
        """방향별 대기행렬 수 측정."""
        inter = self.simulator.network.intersections.get(self.intersection_id)
        if inter is None:
            return {}
        result: Dict[str, int] = {}
        for direction, road in inter.incoming_roads.items():
            cnt = sum(len(lane.vehicles) for lane in road.lanes)
            result[direction] = cnt
        self._last_queue_per_dir = result
        return result

    def _measure_downstream(self) -> Dict[str, float]:
        """
        방향별 하류 도로 점유율 측정.
        현재 녹색 방향의 출구 도로를 "하류" 로 정의한다.
        """
        inter = self.simulator.network.intersections.get(self.intersection_id)
        if inter is None:
            return {}
        result: Dict[str, float] = {}
        for direction, road in inter.outgoing_roads.items():
            total_cap = sum(lane.capacity for lane in road.lanes)
            total_veh = sum(len(lane.vehicles) for lane in road.lanes)
            occ = total_veh / total_cap if total_cap > 0 else 0.0
            result[direction] = occ
        self._last_downstream = result
        return result

    def _get_traffic_light(self) -> Optional[TrafficLight]:
        ctrl = self.simulator.signal_controllers.get(self.intersection_id)
        if ctrl and ctrl.traffic_lights:
            return ctrl.traffic_lights[0]
        return None

    # ── BaseAgent 추상 메서드 ─────────────────────────────────────────────────

    def act(self, state: Dict) -> Dict:
        return self.get_state()

    def explain(self) -> str:
        q = self._last_queue_per_dir
        total = sum(q.values())
        return (f"[{self.intersection_id}] 총대기={total}대 "
                f"마지막={self._last_action}")
