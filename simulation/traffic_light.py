"""
신호등 제어 및 페이즈 관리
Traffic Light Control - Phase Management
"""

from typing import List, Dict, Optional
from enum import Enum
import config


class SignalColor(Enum):
    """신호등 색상"""
    RED = "red"
    YELLOW = "yellow"
    GREEN = "green"


class TrafficLightPhase:
    """신호등 페이즈 정의"""
    
    def __init__(self, phase_id: int, green_directions: List[str], 
                 duration: float = config.MINIMUM_GREEN_TIME):
        """
        페이즈 초기화
        
        Args:
            phase_id: 페이즈 ID
            green_directions: 초록색인 방향 리스트 (예: ['N', 'S'])
            duration: 초록색 지속 시간 (초)
        """
        self.phase_id = phase_id
        self.green_directions = green_directions
        self.duration = duration
    
    def __repr__(self):
        return f"Phase({self.phase_id}): {self.green_directions} for {self.duration}s"


class TrafficLight:
    """신호등 클래스"""

    def __init__(self, traffic_light_id: str, intersection_id: str,
                 controlled_directions: List[str],
                 phase_offset: float = 0.0):
        """
        신호등 초기화

        Args:
            traffic_light_id: 신호등 고유 ID
            intersection_id: 소속 교차로 ID
            controlled_directions: 제어하는 방향들 (예: ['N', 'S', 'E', 'W'])
            phase_offset: 위상 오프셋 (초) — 교차로 간 신호 엇갈림용
        """
        self.traffic_light_id = traffic_light_id
        self.intersection_id = intersection_id
        self.controlled_directions = controlled_directions

        # 페이즈 관리
        self.phases: List[TrafficLightPhase] = []
        self.current_phase_index = 0
        self.time_in_current_phase = 0.0

        # 신호 상태
        self.current_signal: Dict[str, SignalColor] = {}
        for direction in controlled_directions:
            self.current_signal[direction] = SignalColor.RED

        # 기본 페이즈 설정
        self._setup_default_phases()

        # 위상 오프셋 적용 (교차로마다 신호를 다른 시점에서 시작)
        if phase_offset > 0.0 and self.phases:
            total_cycle = sum(
                p.duration + config.YELLOW_TIME + config.ALL_RED_TIME
                for p in self.phases
            )
            if total_cycle > 0:
                offset = phase_offset % total_cycle
                for p in self.phases:
                    pt = p.duration + config.YELLOW_TIME + config.ALL_RED_TIME
                    if offset < pt:
                        self.time_in_current_phase = offset
                        break
                    offset -= pt
                    self.current_phase_index = (
                        self.current_phase_index + 1) % len(self.phases)

        # 초기 신호 색상 설정 (RED 상태에서 벗어나도록)
        self._update_signal_color()

    def _setup_default_phases(self):
        """기본 페이즈 — 실제 존재하는 방향만 사용"""
        dirs = set(self.controlled_directions)
        if not dirs:
            return

        ns = [d for d in ('N', 'S') if d in dirs]
        ew = [d for d in ('E', 'W') if d in dirs]
        pairs = [p for p in (ns, ew) if p]

        if not pairs:
            # 비표준 방향: 전부 동시 녹색 1페이즈
            self.add_phase(TrafficLightPhase(0, list(dirs), config.DEFAULT_CYCLE_LENGTH))
        elif len(pairs) == 1:
            # 한 축만 있음 (직선 도로) — 충돌 없으므로 항상 녹색 1페이즈
            self.add_phase(TrafficLightPhase(0, list(dirs), config.DEFAULT_CYCLE_LENGTH))
        else:
            # N-S 먼저, E-W 두 번째
            total = config.DEFAULT_CYCLE_LENGTH
            self.add_phase(TrafficLightPhase(0, ns, total * 0.55))
            self.add_phase(TrafficLightPhase(1, ew, total * 0.45))
    
    def add_phase(self, phase: TrafficLightPhase):
        """페이즈 추가 후 신호 색상 갱신"""
        self.phases.append(phase)
        self._update_signal_color()
    
    def clear_phases(self):
        """모든 페이즈 제거"""
        self.phases.clear()
        self.current_phase_index = 0
        self.time_in_current_phase = 0.0
    
    def set_phases(self, phases: List[TrafficLightPhase]):
        """페이즈 설정 (기존 페이즈 제거)"""
        self.clear_phases()
        for phase in phases:
            self.add_phase(phase)
    
    def get_current_phase(self) -> Optional[TrafficLightPhase]:
        """현재 페이즈 반환"""
        if self.phases and 0 <= self.current_phase_index < len(self.phases):
            return self.phases[self.current_phase_index]
        return None
    
    def update(self, dt: float):
        """
        신호등 상태 업데이트
        
        Args:
            dt: 시간 스텝 (초)
        """
        if not self.phases:
            return
        
        current_phase = self.get_current_phase()
        if not current_phase:
            return
        
        # 현재 페이즈 시간 증가
        self.time_in_current_phase += dt
        
        # 페이즈 전환 시간 도달
        total_phase_time = current_phase.duration + config.YELLOW_TIME + config.ALL_RED_TIME
        
        if self.time_in_current_phase >= total_phase_time:
            # 다음 페이즈로 전환
            self.current_phase_index = (self.current_phase_index + 1) % len(self.phases)
            self.time_in_current_phase = 0.0
        
        # 신호등 색상 업데이트
        self._update_signal_color()
    
    def _update_signal_color(self):
        """신호 색상 업데이트"""
        current_phase = self.get_current_phase()
        if not current_phase:
            return
        
        # 각 방향의 신호 결정
        for direction in self.controlled_directions:
            if self.time_in_current_phase < current_phase.duration:
                # 초록 구간
                if direction in current_phase.green_directions:
                    self.current_signal[direction] = SignalColor.GREEN
                else:
                    self.current_signal[direction] = SignalColor.RED
            elif self.time_in_current_phase < current_phase.duration + config.YELLOW_TIME:
                # 황색 구간
                if direction in current_phase.green_directions:
                    self.current_signal[direction] = SignalColor.YELLOW
                else:
                    self.current_signal[direction] = SignalColor.RED
            else:
                # 모든 빨강 구간 (All-Red)
                self.current_signal[direction] = SignalColor.RED
    
    def get_signal(self, direction: str) -> SignalColor:
        """특정 방향의 신호 반환"""
        return self.current_signal.get(direction, SignalColor.RED)
    
    def get_remaining_green_time(self) -> float:
        """현재 페이즈의 남은 초록 시간"""
        current_phase = self.get_current_phase()
        if not current_phase:
            return 0.0
        
        remaining = current_phase.duration - self.time_in_current_phase
        return max(0, remaining)
    
    def get_cycle_length(self) -> float:
        """사이클 길이 (초) = 총 녹색 시간 + 황색 × 페이즈 수 + 전적색 × 페이즈 수"""
        if not self.phases:
            return 0.0
        n = len(self.phases)
        return (sum(p.duration for p in self.phases)
                + config.YELLOW_TIME * n
                + config.ALL_RED_TIME * n)
    
    def get_time_in_phase(self) -> float:
        """현재 페이즈 진행 시간"""
        return self.time_in_current_phase
    
    def force_phase_change(self):
        """페이즈 강제 전환"""
        self.current_phase_index = (self.current_phase_index + 1) % len(self.phases)
        self.time_in_current_phase = 0.0

    # ── 에이전트용 안전 신호 조작 API ────────────────────────────────────────
    # 아래 메서드들은 TrafficLight 상태머신을 우회하지 않습니다.
    # 절대로 current_signal[direction] = GREEN을 외부에서 직접 설정하지 않습니다.

    def extend_green(self, extra_seconds: float, max_total_extension: float = 30.0):
        """
        현재 녹색 페이즈를 연장. 황색·전적색 구간은 건드리지 않음.
        이미 황색/전적색 구간이면 아무 효과 없음 (안전 보장).

        Args:
            extra_seconds: 연장할 초 수
            max_total_extension: 이 페이즈에서 허용할 최대 누적 연장
        """
        if not self.phases:
            return
        phase = self.get_current_phase()
        if phase is None:
            return
        # 현재 녹색 구간인 경우에만 연장 (황색·전적색 구간이면 무시)
        if self.time_in_current_phase >= phase.duration:
            return
        # 누적 연장 추적
        current_ext = getattr(phase, '_agent_extension', 0.0)
        if current_ext >= max_total_extension:
            return
        actual_ext = min(extra_seconds, max_total_extension - current_ext)
        phase.duration += actual_ext
        phase._agent_extension = current_ext + actual_ext

    def trigger_early_transition(self, min_green_remain: float = 3.0):
        """
        현재 페이즈를 조기에 황색으로 진입시킴.
        최소 잔여 녹색시간(min_green_remain)이 남아있지 않으면 무시.
        황색→전적색→다음녹색 순서는 기존 update()가 자동 처리.
        """
        if not self.phases:
            return
        phase = self.get_current_phase()
        if phase is None:
            return
        remain = phase.duration - self.time_in_current_phase
        if remain < min_green_remain:
            return  # 너무 곧 전환될 예정 → 무시
        # time_in_current_phase를 phase.duration으로 점프 → 다음 update()에서 황색 진입
        self.time_in_current_phase = phase.duration

    def reset_agent_extensions(self):
        """페이즈 전환 시 에이전트 연장 누적치 초기화 (자동 호출)."""
        for phase in self.phases:
            if hasattr(phase, '_agent_extension'):
                phase._agent_extension = 0.0

    def get_green_directions(self) -> list:
        """현재 녹색 페이즈의 방향 목록 반환."""
        phase = self.get_current_phase()
        return list(phase.green_directions) if phase else []

    def is_in_green(self) -> bool:
        """현재 녹색 구간 여부 (황색·전적색이면 False)."""
        phase = self.get_current_phase()
        if phase is None:
            return False
        return self.time_in_current_phase < phase.duration


class SignalController:
    """교차로의 신호등 제어기"""
    
    def __init__(self, intersection_id: str, traffic_lights: List[TrafficLight] = None):
        """
        신호 제어기 초기화
        
        Args:
            intersection_id: 교차로 ID
            traffic_lights: 신호등 리스트
        """
        self.intersection_id = intersection_id
        self.traffic_lights = traffic_lights if traffic_lights else []
        self.coordination_enabled = False
    
    def add_traffic_light(self, traffic_light: TrafficLight):
        """신호등 추가"""
        self.traffic_lights.append(traffic_light)
    
    def update(self, dt: float):
        """
        모든 신호등 업데이트
        
        Args:
            dt: 시간 스텝 (초)
        """
        for traffic_light in self.traffic_lights:
            traffic_light.update(dt)
    
    def get_controller_stats(self) -> Dict:
        """제어기 통계"""
        stats = {
            'intersection_id': self.intersection_id,
            'num_lights': len(self.traffic_lights),
            'lights_status': []
        }
        
        for tl in self.traffic_lights:
            phase = tl.get_current_phase()
            stats['lights_status'].append({
                'light_id': tl.traffic_light_id,
                'current_phase': phase.phase_id if phase else -1,
                'time_in_phase': tl.get_time_in_phase(),
                'cycle_length': tl.get_cycle_length()
            })
        
        return stats
