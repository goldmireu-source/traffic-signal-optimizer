"""
고정 신호 제어 전략 (베이스라인)
Fixed-Time Signal Control Strategy - Baseline
"""

from typing import List, Dict, Optional
import config
from simulation.traffic_light import TrafficLight, TrafficLightPhase
from simulation.simulator import Simulator


class FixedTimeController:
    """고정 신호 제어 전략"""
    
    def __init__(self, simulator: Simulator, cycle_length: float = config.DEFAULT_CYCLE_LENGTH):
        """
        고정 신호 제어 초기화
        
        Args:
            simulator: Simulator 객체
            cycle_length: 신호 사이클 길이 (초)
        """
        self.simulator = simulator
        self.cycle_length = cycle_length
        self.config_applied = False
    
    def apply_fixed_time_plan(self, plan: Optional[Dict] = None):
        """
        고정 신호 계획 적용
        
        Args:
            plan: 신호 계획 딕셔너리
                {
                    'intersection_id': {
                        'cycle_length': 60,
                        'phases': [
                            {'directions': ['N', 'S'], 'duration': 30},
                            {'directions': ['E', 'W'], 'duration': 25}
                        ]
                    }
                }
        """
        if plan is None:
            # 기본 계획 사용
            plan = self._get_default_plan()
        
        # 각 교차로에 계획 적용
        for intersection_id, intersection_plan in plan.items():
            if intersection_id not in self.simulator.signal_controllers:
                continue
            
            controller = self.simulator.signal_controllers[intersection_id]
            
            if not controller.traffic_lights:
                continue
            
            traffic_light = controller.traffic_lights[0]
            
            # 기존 페이즈 제거
            traffic_light.clear_phases()
            
            # 새 페이즈 추가
            for i, phase_info in enumerate(intersection_plan.get('phases', [])):
                phase = TrafficLightPhase(
                    phase_id=i,
                    green_directions=phase_info.get('directions', []),
                    duration=phase_info.get('duration', self.cycle_length / 2)
                )
                traffic_light.add_phase(phase)
        
        self.config_applied = True
    
    def _get_default_plan(self) -> Dict:
        """기본 신호 계획 생성"""
        plan = {}
        
        for intersection_id in self.simulator.signal_controllers.keys():
            intersection = self.simulator.network.intersections[intersection_id]
            directions = intersection.get_all_directions()
            
            phases = []
            
            if len(directions) >= 4:
                # 4거리: N-S, E-W
                phases = [
                    {'directions': ['N', 'S'], 'duration': self.cycle_length * 0.6},
                    {'directions': ['E', 'W'], 'duration': self.cycle_length * 0.4}
                ]
            elif len(directions) == 3:
                # 3거리: 각 방향 순차
                for direction in directions:
                    phases.append({'directions': [direction], 'duration': self.cycle_length / 3})
            else:
                # 2거리: 두 방향 교대
                for i, direction in enumerate(directions):
                    phases.append({'directions': [direction], 'duration': self.cycle_length / 2})
            
            plan[intersection_id] = {
                'cycle_length': self.cycle_length,
                'phases': phases
            }
        
        return plan
    
    def set_cycle_length(self, cycle_length: float):
        """사이클 길이 설정"""
        self.cycle_length = cycle_length
    
    def set_phase_duration(self, intersection_id: str, phase_id: int, duration: float):
        """특정 페이즈의 지속 시간 설정"""
        if intersection_id not in self.simulator.signal_controllers:
            return
        
        controller = self.simulator.signal_controllers[intersection_id]
        if not controller.traffic_lights:
            return
        
        traffic_light = controller.traffic_lights[0]
        if 0 <= phase_id < len(traffic_light.phases):
            traffic_light.phases[phase_id].duration = duration
    
    def get_current_plan(self) -> Dict:
        """현재 신호 계획 반환"""
        plan = {}
        
        for intersection_id, controller in self.simulator.signal_controllers.items():
            if not controller.traffic_lights:
                continue
            
            traffic_light = controller.traffic_lights[0]
            phases = []
            
            for phase in traffic_light.phases:
                phases.append({
                    'phase_id': phase.phase_id,
                    'directions': phase.green_directions,
                    'duration': phase.duration
                })
            
            plan[intersection_id] = {
                'cycle_length': traffic_light.get_cycle_length(),
                'phases': phases
            }
        
        return plan


# 사전 정의된 표준 신호 계획들
STANDARD_PLANS = {
    'uniform_60': {
        # 모든 교차로에 60초 균등 분배
        'description': '60초 균등 분배 (N-S 36초, E-W 24초)',
        'cycle_length': 60,
        'phase_config': {
            'ns_duration': 36,
            'ew_duration': 24
        }
    },
    'uniform_80': {
        # 모든 교차로에 80초 균등 분배
        'description': '80초 균등 분배 (N-S 48초, E-W 32초)',
        'cycle_length': 80,
        'phase_config': {
            'ns_duration': 48,
            'ew_duration': 32
        }
    },
    'congested_100': {
        # 혼잡한 상황용 100초
        'description': '100초 긴 사이클 (N-S 50초, E-W 50초)',
        'cycle_length': 100,
        'phase_config': {
            'ns_duration': 50,
            'ew_duration': 50
        }
    },
    'light_traffic_45': {
        'description': '45초 짧은 사이클 (N-S 27초, E-W 18초)',
        'cycle_length': 45,
        'phase_config': {
            'ns_duration': 27,
            'ew_duration': 18
        }
    },
    'uniform_45': {
        'description': '45초 균등 분배 (N-S 27초, E-W 18초)',
        'cycle_length': 45,
        'phase_config': {
            'ns_duration': 27,
            'ew_duration': 18
        }
    }
}


def create_fixed_time_controller(simulator: Simulator, 
                                plan_name: str = 'uniform_60') -> FixedTimeController:
    """
    표준 계획으로 Fixed-Time 제어기 생성
    
    Args:
        simulator: Simulator 객체
        plan_name: 계획 이름
    
    Returns:
        FixedTimeController 객체
    """
    plan_config = STANDARD_PLANS.get(plan_name, STANDARD_PLANS['uniform_60'])
    cycle_length = plan_config['cycle_length']
    
    controller = FixedTimeController(simulator, cycle_length)
    controller.apply_fixed_time_plan()
    
    return controller
