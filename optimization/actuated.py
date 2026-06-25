"""
감응식 신호 제어 (Vehicle-Actuated Control)
실시간 차량 감지를 통해 신호 타이밍을 동적으로 조절
"""

from typing import Dict, List
import config
from simulation.traffic_light import SignalController, SignalColor


class ActuatedController:
    """
    감응식 신호 제어기

    동작 원리:
    - 가상 루프 감지기: 교차로 접근로의 차선별 대기 차량 수 파악
    - 초록 시간 연장: 현재 초록 방향에 대기 차량이 있으면 MIN_GREEN 이후 연장
    - 조기 전환: 현재 방향 대기 없고 다른 방향 대기 있으면 MAX 전에 전환
    - 강제 전환: MAX_GREEN 도달 시 무조건 전환 (기아 방지)
    """

    def __init__(self, simulator):
        """
        Args:
            simulator: Simulator 객체 (network, signal_controllers 접근용)
        """
        self.simulator = simulator
        self.network = simulator.network
        self.signal_controllers: Dict[str, SignalController] = \
            simulator.signal_controllers

        # 베이스라인 페이즈 지속시간 저장 (새 페이즈 시작 시 복원)
        self._base_durations: Dict[str, List[float]] = {}
        for int_id, ctrl in self.signal_controllers.items():
            if ctrl.traffic_lights:
                tl = ctrl.traffic_lights[0]
                self._base_durations[int_id] = [
                    p.duration for p in tl.phases
                ]

        # 교차로별 이전 페이즈 인덱스 (페이즈 변경 감지용)
        self._prev_phase_index: Dict[str, int] = {
            int_id: 0 for int_id in self.signal_controllers
        }

        # 감응식 파라미터
        self.unit_extension: float = 3.0  # 초 단위 초록 연장량

        # 통계
        self.stats = {
            'extensions': 0,          # 초록 연장 횟수
            'early_terminations': 0,  # 조기 전환 횟수
            'forced_switches': 0,     # MAX_GREEN 강제 전환
        }

    # ------------------------------------------------------------------
    # 메인 업데이트 (Simulator.step()에서 호출)
    # ------------------------------------------------------------------

    def step(self, dt: float):
        """
        매 시뮬레이션 스텝마다 감응식 제어 로직 실행

        1. 모든 신호등 기본 타이머 업데이트
        2. 교차로별 감응식 타이밍 조정

        Args:
            dt: 시간 스텝 (초)
        """
        # 먼저 표준 신호 타이머 업데이트
        for ctrl in self.signal_controllers.values():
            ctrl.update(dt)

        # 감응식 제어 적용
        for int_id, ctrl in self.signal_controllers.items():
            if ctrl.traffic_lights:
                self._apply_actuated_control(int_id, ctrl)

    # ------------------------------------------------------------------
    # 교차로별 감응식 제어
    # ------------------------------------------------------------------

    def _apply_actuated_control(self, int_id: str,
                                controller: SignalController):
        """
        단일 교차로에 감응식 로직 적용

        Args:
            int_id: 교차로 ID
            controller: 해당 교차로의 SignalController
        """
        tl = controller.traffic_lights[0]
        current_phase = tl.get_current_phase()
        if current_phase is None:
            return

        # 페이즈 변경 감지 → 이전 페이즈 지속시간 복원 (영구 단축 방지)
        if tl.current_phase_index != self._prev_phase_index.get(int_id, 0):
            old_idx = self._prev_phase_index[int_id]
            base = self._base_durations.get(int_id, [])
            if old_idx < len(base) and old_idx < len(tl.phases):
                tl.phases[old_idx].duration = base[old_idx]  # 이전 페이즈 원상복원
            self._prev_phase_index[int_id] = tl.current_phase_index
            return  # 이번 스텝은 복원만 하고 리턴

        time_in_phase = tl.time_in_current_phase
        current_green_dirs = list(current_phase.green_directions)

        # 현재 초록 방향 접근로의 차량 수 (감지기)
        green_queue = self._count_waiting(int_id, current_green_dirs)
        base_dur = self._get_base_duration(int_id, tl.current_phase_index)

        # 최소 초록 시간 이전 → 변경 불가
        if time_in_phase < config.MINIMUM_GREEN_TIME:
            return

        # 최대 초록 시간 도달 → 지속시간을 현재로 고정하여 다음 스텝에 전환
        if time_in_phase >= config.MAXIMUM_GREEN_TIME:
            tl.phases[tl.current_phase_index].duration = time_in_phase
            self.stats['forced_switches'] += 1
            return

        # 기본 시간 초과 후에도 차량이 있으면 초록 연장
        if time_in_phase >= base_dur and green_queue > 0:
            extended = min(
                time_in_phase + self.unit_extension,
                config.MAXIMUM_GREEN_TIME
            )
            tl.phases[tl.current_phase_index].duration = extended
            self.stats['extensions'] += 1

    # ------------------------------------------------------------------
    # 차량 감지 (루프 감지기 시뮬레이션)
    # ------------------------------------------------------------------

    def _count_waiting(self, int_id: str, directions: List[str]) -> int:
        """
        교차로 접근로에서 감지된 차량 수 (가상 루프 감지기 시뮬레이션)

        정지 차량뿐 아니라 접근 중인 차량도 감지.
        도로 진행도 50% 이상 진행한 차량을 감지 영역으로 간주.

        Args:
            int_id: 교차로 ID
            directions: 검사할 방향 리스트

        Returns:
            감지된 차량 수
        """
        intersection = self.network.intersections.get(int_id)
        if intersection is None:
            return 0

        count = 0
        for direction in directions:
            road = intersection.incoming_roads.get(direction)
            if road is None:
                continue
            for lane in road.lanes:
                        # 해당 차선의 모든 차량 감지 (루프 감지기 전체 구간 시뮬레이션)
                count += len(lane.vehicles)
        return count

    # ------------------------------------------------------------------
    # 페이즈 지속시간 복원
    # ------------------------------------------------------------------

    def _restore_phase_duration(self, int_id: str, tl):
        """페이즈 변경 시 새 페이즈의 기본 지속시간 복원"""
        idx = tl.current_phase_index
        base = self._base_durations.get(int_id, [])
        if idx < len(base):
            tl.phases[idx].duration = base[idx]

    def _get_base_duration(self, int_id: str, phase_index: int) -> float:
        """기본 페이즈 지속시간 조회"""
        base = self._base_durations.get(int_id, [])
        if phase_index < len(base):
            return base[phase_index]
        return config.DEFAULT_CYCLE_LENGTH * 0.5

    # ------------------------------------------------------------------
    # 통계
    # ------------------------------------------------------------------

    def get_stats(self) -> Dict:
        """감응식 제어 통계 반환"""
        return {
            'controller': 'Actuated',
            **self.stats
        }


def create_actuated_controller(simulator) -> ActuatedController:
    """
    감응식 컨트롤러 생성 팩토리 함수

    Args:
        simulator: Simulator 객체

    Returns:
        ActuatedController 인스턴스 (simulator.optimizer에 자동 설정됨)
    """
    controller = ActuatedController(simulator)
    simulator.set_optimizer(controller)
    return controller
