"""
네트워크 오케스트레이터.

모든 IntersectionAgent 를 관리감독하며:
1. 병목(bottleneck) 교차로 탐지
2. 그린웨이브 코디네이션 (하류 준비도 확인 후 지시)
3. 각 교차로 에이전트에 DIRECTIVE 발행
4. GUI 로그 패널용 이벤트 로그 유지
"""

import collections
from typing import Dict, List, Optional, Tuple
import config
from agents.base_agent import BaseAgent, AgentRole


# 오케스트레이션 판단 주기 (시뮬레이션 스텝)
ORCHESTRATE_INTERVAL = 50

# 병목 임계값 (교차로 총 대기 차량)
BOTTLENECK_QUEUE_THRESH = 12

# 하류 수용 가능 임계값 (이 미만이어야 그린웨이브 지시 허용)
DOWNSTREAM_ACCEPT_THRESH = 0.65

# 최대 동시 그린웨이브 체인 길이
MAX_WAVE_CHAIN = 4

# 오케스트레이터 이벤트 로그 최대 보관 수
MAX_LOG_ENTRIES = 100


class OrchestratorEvent:
    """GUI 로그 패널에 표시되는 오케스트레이터 이벤트."""

    def __init__(self, sim_time: float, event_type: str, description: str):
        self.sim_time = sim_time
        self.event_type = event_type   # 'BOTTLENECK'|'WAVE'|'DIRECTIVE'|'INFO'
        self.description = description

    def __str__(self):
        mm = int(self.sim_time) // 60
        ss = int(self.sim_time) % 60
        return f"[{mm:02d}:{ss:02d}] {self.description}"


class NetworkOrchestrator(BaseAgent):
    """
    전체 신호망 관리 에이전트.

    per-intersection IntersectionAgent 들로부터 STATE_REPORT 를 수집하고
    병목·그린웨이브 분석 후 DIRECTIVE 를 발행한다.

    동시 녹색 충돌 방지:
    - DIRECTIVE 는 "연장" 또는 "조기전환" 만 발행 → phase 상태머신이 황색·전적색을 보장
    - 두 서로 충돌하는 방향을 동시에 EXTEND_GREEN 하는 지시를 절대 발행하지 않음
      (하나의 교차로 내에서 하나의 지시만, 여러 교차로는 독립적이므로 충돌 없음)
    """

    def __init__(self, intersection_agents: Dict[str, 'IntersectionAgent'],
                 simulator):
        super().__init__('network_orchestrator', AgentRole.COORDINATOR)
        self.agents: Dict[str, 'IntersectionAgent'] = intersection_agents
        self.simulator = simulator

        self._step_count = 0
        self._latest_states: Dict[str, Dict] = {}
        self._events: collections.deque = collections.deque(maxlen=MAX_LOG_ENTRIES)
        self._last_bottlenecks: List[str] = []
        self._active_waves: List[List[str]] = []   # 진행 중인 그린웨이브 체인들

    # ── 공개 API ──────────────────────────────────────────────────────────────

    def tick(self):
        """시뮬레이션 step() 마다 호출."""
        self._step_count += 1
        self._collect_reports()

        if self._step_count % ORCHESTRATE_INTERVAL == 0:
            self._orchestrate()

    def get_events(self, last_n: int = 20) -> List[OrchestratorEvent]:
        """GUI 로그 패널용 최근 이벤트 목록."""
        return list(self._events)[-last_n:]

    def get_bottlenecks(self) -> List[str]:
        return list(self._last_bottlenecks)

    def get_agent_summary(self) -> List[Dict]:
        """GUI 패널용 교차로별 요약 정보."""
        summary = []
        for int_id, state in self._latest_states.items():
            summary.append({
                'id': int_id,
                'queue': state.get('total_queue', 0),
                'green_dirs': state.get('green_dirs', []),
                'action': state.get('last_action', '-'),
                'is_bottleneck': int_id in self._last_bottlenecks,
            })
        summary.sort(key=lambda x: x['queue'], reverse=True)
        return summary

    # ── 내부 오케스트레이션 ───────────────────────────────────────────────────

    def _collect_reports(self):
        """에이전트 STATE_REPORT 메시지 수집 (AgentBus)."""
        for msg in self.receive_all():
            if msg.msg_type == 'STATE_REPORT':
                s = msg.payload
                self._latest_states[s['intersection_id']] = s

        # 버스 외 직접 폴링 (초기화 직후 버스 미전달 케이스 보완)
        for int_id, agent in self.agents.items():
            if int_id not in self._latest_states:
                self._latest_states[int_id] = agent.get_state()

    def _orchestrate(self):
        """주기적 오케스트레이션 판단."""
        # 1. 전 교차로 상태 스냅샷 갱신
        for int_id, agent in self.agents.items():
            self._latest_states[int_id] = agent.get_state()

        # 2. 병목 탐지
        bottlenecks = self._detect_bottlenecks()
        self._last_bottlenecks = [b[0] for b in bottlenecks]

        if bottlenecks:
            worst_id, worst_q = bottlenecks[0]
            self._add_event('BOTTLENECK',
                f"병목 감지: {worst_id} 대기={worst_q}대")

        # 3. 그린웨이브 계획 수립 및 지시 발행
        for bot_id, bot_q in bottlenecks:
            self._plan_green_wave(bot_id)

        # 4. 하류 막힘으로 인해 불필요하게 녹색인 교차로 → 조기전환 지시
        self._suppress_blocked_greens()

    def _detect_bottlenecks(self) -> List[Tuple[str, int]]:
        """대기행렬이 많은 교차로를 병목으로 분류, 내림차순 정렬."""
        result = []
        for int_id, state in self._latest_states.items():
            q = state.get('total_queue', 0)
            if q >= BOTTLENECK_QUEUE_THRESH:
                result.append((int_id, q))
        result.sort(key=lambda x: x[1], reverse=True)
        return result

    def _plan_green_wave(self, bottleneck_id: str):
        """
        병목 교차로에서 시작하는 그린웨이브 체인 계획.

        병목 교차로 → (출구 방향 도로) → 다음 교차로 순서로 탐색.
        각 교차로가 수용 가능(하류 점유율 < DOWNSTREAM_ACCEPT_THRESH) 한 경우에만
        EXTEND_GREEN 또는 EARLY_TRANSITION 지시를 발행한다.
        """
        chain = self._build_wave_chain(bottleneck_id)
        if not chain:
            return

        chain_str = ' → '.join(chain)
        self._add_event('WAVE', f"그린웨이브: {chain_str}")

        for i, int_id in enumerate(chain):
            agent = self.agents.get(int_id)
            if agent is None:
                continue
            state = self._latest_states.get(int_id, {})

            if i == 0:
                # 병목 교차로 → 현재 정체 방향 녹색 연장
                self._directive(int_id, 'EXTEND_GREEN', {'extra': 8.0})
            else:
                # 후속 교차로 — 하류 수용 여부 확인
                downstream_occ = state.get('downstream_occ', {})
                green_dirs = state.get('green_dirs', [])
                # 현재 녹색 방향 중 하류가 여유 있는 방향이 하나라도 있으면 유지
                has_room = any(
                    downstream_occ.get(d, 0.0) < DOWNSTREAM_ACCEPT_THRESH
                    for d in green_dirs
                )
                if has_room and state.get('is_in_green', False):
                    # 이미 녹색이고 하류에 여유 → 유지 (HOLD)
                    self._directive(int_id, 'HOLD', {})
                elif not state.get('is_in_green', False):
                    # 황색/전적색 → 개입하지 않음 (신호 주기 자동 처리)
                    pass
                else:
                    # 하류 막힘 → 조기전환으로 다음 방향에게 기회 양보
                    self._directive(int_id, 'EARLY_TRANSITION', {})

    def _build_wave_chain(self, start_id: str) -> List[str]:
        """
        start_id 에서 출발하여 하류 도로를 따라 연결된 교차로 체인 구성.
        MAX_WAVE_CHAIN 길이까지, 이미 방문한 교차로는 스킵.
        """
        chain = [start_id]
        current_id = start_id
        visited = {start_id}

        for _ in range(MAX_WAVE_CHAIN - 1):
            state = self._latest_states.get(current_id)
            if state is None:
                break

            # 가장 정체가 심한 방향의 출구 도로를 따라감
            inter = self.simulator.network.intersections.get(current_id)
            if inter is None:
                break

            # 현재 녹색 방향의 출구 도로 중 다음 교차로 찾기
            green_dirs = state.get('green_dirs', [])
            next_id = None
            for d in green_dirs:
                road = inter.outgoing_roads.get(d)
                if road and road.to_intersection_id not in visited:
                    next_id = road.to_intersection_id
                    break

            if next_id is None:
                # 녹색 방향에 출구 없음 → 출구 도로 전체에서 가장 빈 쪽 선택
                for d, road in inter.outgoing_roads.items():
                    if road.to_intersection_id not in visited:
                        next_id = road.to_intersection_id
                        break

            if next_id is None or next_id not in self.agents:
                break

            chain.append(next_id)
            visited.add(next_id)
            current_id = next_id

        return chain if len(chain) > 1 else []

    def _suppress_blocked_greens(self):
        """
        하류가 완전히 막혀있는데도 녹색인 교차로 → 조기전환.
        차량을 보내봤자 하류에서 막히므로 다른 방향에 양보.
        """
        for int_id, state in self._latest_states.items():
            if not state.get('is_in_green', False):
                continue
            green_dirs = state.get('green_dirs', [])
            downstream_occ = state.get('downstream_occ', {})
            total_q = state.get('total_queue', 0)

            all_blocked = green_dirs and all(
                downstream_occ.get(d, 0.0) >= DOWNSTREAM_ACCEPT_THRESH
                for d in green_dirs
            )
            # 대기행렬이 많지 않고 하류가 꽉 막혔으면 조기전환
            if all_blocked and total_q < 5:
                self._directive(int_id, 'EARLY_TRANSITION', {})
                self._add_event('DIRECTIVE',
                    f"{int_id} 하류포화→조기전환")

    def _directive(self, int_id: str, action: str, params: Dict):
        """특정 교차로 에이전트에 DIRECTIVE 발행."""
        self.send(f"ia_{int_id}", 'DIRECTIVE', {
            'action': action,
            'params': params,
        })

    def _add_event(self, event_type: str, description: str):
        evt = OrchestratorEvent(self.simulator.current_time, event_type, description)
        self._events.append(evt)
        self.log(str(evt))

    # ── BaseAgent 추상 메서드 ─────────────────────────────────────────────────

    def act(self, state: Dict) -> Dict:
        return {
            'bottlenecks': self._last_bottlenecks,
            'active_waves': self._active_waves,
        }

    def explain(self) -> str:
        bots = ', '.join(self._last_bottlenecks) if self._last_bottlenecks else '없음'
        recent = str(self._events[-1]) if self._events else '-'
        return f"오케스트레이터: 병목={bots} | 최근={recent}"
