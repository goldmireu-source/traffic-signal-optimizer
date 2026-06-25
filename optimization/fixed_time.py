"""고정 신호 제어 전략 (베이스라인)"""

from typing import Dict, List, Optional
import config
from simulation.traffic_light import TrafficLight, TrafficLightPhase
from simulation.simulator import Simulator


class FixedTimeController:
    """사전 정의된 사이클 길이·페이즈 비율로 모든 교차로를 제어하는 고정 신호 전략."""

    def __init__(self, simulator: Simulator,
                 cycle_length: float = config.DEFAULT_CYCLE_LENGTH):
        """
        Args:
            simulator: Simulator 객체
            cycle_length: 신호 사이클 길이 (초)
        """
        self.simulator = simulator
        self.cycle_length = cycle_length
        self.config_applied = False

    def apply_fixed_time_plan(self, plan: Optional[Dict] = None):
        """
        고정 신호 계획 적용.

        Args:
            plan: {intersection_id: {'phases': [{'directions': [...], 'duration': float}]}}
                  None 이면 _get_default_plan() 으로 자동 생성.
        """
        if plan is None:
            plan = self._get_default_plan()

        for intersection_id, intersection_plan in plan.items():
            ctrl = self.simulator.signal_controllers.get(intersection_id)
            if ctrl is None or not ctrl.traffic_lights:
                continue

            tl = ctrl.traffic_lights[0]
            tl.clear_phases()

            for i, phase_info in enumerate(intersection_plan.get('phases', [])):
                tl.add_phase(TrafficLightPhase(
                    phase_id=i,
                    green_directions=phase_info.get('directions', []),
                    duration=phase_info.get('duration', self.cycle_length / 2),
                ))

        self.config_applied = True

    def _get_default_plan(self) -> Dict:
        """교차로 방향 수에 따라 N-S/E-W 페이즈를 자동 생성."""
        plan = {}
        for intersection_id in self.simulator.signal_controllers:
            intersection = self.simulator.network.intersections[intersection_id]
            directions = intersection.get_all_directions()

            if len(directions) >= 4:
                phases = [
                    {'directions': ['N', 'S'],
                     'duration': self.cycle_length * 0.6},
                    {'directions': ['E', 'W'],
                     'duration': self.cycle_length * 0.4},
                ]
            elif len(directions) == 3:
                phases = [{'directions': [d],
                           'duration': self.cycle_length / 3}
                          for d in directions]
            else:
                phases = [{'directions': [d],
                           'duration': self.cycle_length / 2}
                          for d in directions]

            plan[intersection_id] = {'cycle_length': self.cycle_length,
                                     'phases': phases}
        return plan

    def set_cycle_length(self, cycle_length: float):
        """사이클 길이 변경."""
        self.cycle_length = cycle_length

    def set_phase_duration(self, intersection_id: str,
                           phase_id: int, duration: float):
        """특정 교차로의 페이즈 지속 시간 수정."""
        ctrl = self.simulator.signal_controllers.get(intersection_id)
        if ctrl is None or not ctrl.traffic_lights:
            return
        tl = ctrl.traffic_lights[0]
        if 0 <= phase_id < len(tl.phases):
            tl.phases[phase_id].duration = duration

    def get_current_plan(self) -> Dict:
        """현재 적용 중인 신호 계획 반환."""
        plan = {}
        for intersection_id, ctrl in self.simulator.signal_controllers.items():
            if not ctrl.traffic_lights:
                continue
            tl = ctrl.traffic_lights[0]
            plan[intersection_id] = {
                'cycle_length': tl.get_cycle_length(),
                'phases': [
                    {'phase_id': p.phase_id,
                     'directions': p.green_directions,
                     'duration': p.duration}
                    for p in tl.phases
                ],
            }
        return plan


# 사전 정의 신호 계획
# (기존의 light_traffic_45 / uniform_45 중복 → uniform_45 로 통합)
STANDARD_PLANS: Dict[str, Dict] = {
    'uniform_60': {
        'description': '60초 사이클 (N-S 36s / E-W 24s)',
        'cycle_length': 60,
        'ns_duration': 36,
        'ew_duration': 24,
    },
    'uniform_80': {
        'description': '80초 사이클 (N-S 48s / E-W 32s)',
        'cycle_length': 80,
        'ns_duration': 48,
        'ew_duration': 32,
    },
    'uniform_45': {
        'description': '45초 사이클 (N-S 27s / E-W 18s)',
        'cycle_length': 45,
        'ns_duration': 27,
        'ew_duration': 18,
    },
    'congested_100': {
        'description': '100초 사이클 (N-S 50s / E-W 50s)',
        'cycle_length': 100,
        'ns_duration': 50,
        'ew_duration': 50,
    },
}


def create_fixed_time_controller(simulator: Simulator,
                                 plan_name: str = 'uniform_60') -> FixedTimeController:
    """
    표준 계획으로 Fixed-Time 제어기 생성.

    STANDARD_PLANS 의 ns_duration / ew_duration 을 교차로에 직접 반영한다.
    (기존: _get_default_plan() 의 cycle * 0.6/0.4 비율만 적용되어 plan_name 이 무시되던 버그 수정)

    Args:
        simulator: Simulator 객체
        plan_name: STANDARD_PLANS 키
                   ('uniform_60' | 'uniform_80' | 'uniform_45' | 'congested_100')

    Returns:
        FixedTimeController (계획 적용 완료)
    """
    plan_cfg = STANDARD_PLANS.get(plan_name, STANDARD_PLANS['uniform_60'])
    cycle  = plan_cfg['cycle_length']
    ns_dur = plan_cfg['ns_duration']
    ew_dur = plan_cfg['ew_duration']

    controller = FixedTimeController(simulator, cycle)

    explicit_plan: Dict = {}
    for int_id in simulator.signal_controllers:
        inter = simulator.network.intersections[int_id]
        dirs = inter.get_all_directions()
        ns = [d for d in ('N', 'S') if d in dirs]
        ew = [d for d in ('E', 'W') if d in dirs]

        phases: List[Dict] = []
        if ns:
            phases.append({'directions': ns, 'duration': ns_dur})
        if ew:
            phases.append({'directions': ew, 'duration': ew_dur})
        if not phases:
            phases = [{'directions': dirs,
                       'duration': cycle / max(len(dirs), 1)}]

        explicit_plan[int_id] = {'cycle_length': cycle, 'phases': phases}

    controller.apply_fixed_time_plan(explicit_plan)
    return controller
