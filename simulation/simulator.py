"""
시뮬레이션 엔진 - 메인 루프, 차량 이동, 신호 반응
Simulation Engine - Main Loop, Road-Based Vehicle Movement
"""

import math
import random
from typing import List, Dict, Optional, Tuple
import config
from simulation.road_network import RoadNetwork, Road, Lane
from simulation.vehicle import Vehicle, VehicleGenerator, _StopLine, find_shortest_path
from simulation.traffic_light import TrafficLight, SignalController, SignalColor


class Simulator:
    """교통 시뮬레이션 엔진"""

    # 전역 교착 탈출: 이 시간(초) 이상 연속 정지한 차량은 네트워크에서 제거.
    # 신호 주기 60s, RED 최대 44s 기준 → 50s면 정상 신호 대기 차량은 보존됨.
    # 신호 사이클 45s → 최대 RED 대기 ≈ 33s. 35s 이상이면 교착 탈출.
    STUCK_TIMEOUT = 35.0

    def __init__(self, network: RoadNetwork, seed: Optional[int] = None):
        """
        시뮬레이션 초기화

        Args:
            network: RoadNetwork 객체
            seed: 난수 시드 (None이면 config.RANDOM_SEED 사용)
        """
        self.network = network
        self.seed = seed if seed is not None else config.RANDOM_SEED

        # 시뮬레이션 상태
        self.current_time: float = 0.0
        self.current_step: int = 0
        self.all_vehicles: List[Vehicle] = []
        self.completed_vehicles: List[Vehicle] = []

        # 신호 제어
        self.signal_controllers: Dict[str, SignalController] = {}
        self._initialize_traffic_lights()

        # 차량 생성기
        self.vehicle_generator: Optional[VehicleGenerator] = None
        self.traffic_pattern: str = 'uniform'

        # 외부 최적화 컨트롤러 (감응식, GA, RL 등)
        self.optimizer = None

        # 메트릭 컬렉터 (Stage 2)
        self.metrics_collector = None

        # 멀티에이전트 신호 오케스트레이션 (선택적)
        self.intersection_agents: Dict[str, object] = {}  # int_id → IntersectionAgent
        self.network_orchestrator = None                   # NetworkOrchestrator

        # 경계 교차로 (신규 차량 진입 허용 지점)
        self._boundary_intersections: List[str] = []

        # 교착 탈출로 제거된 차량 수 (진단/모니터링용)
        self._stuck_removed: int = 0

        # 버스 배차 관리자
        self.bus_dispatcher = None

        # LOD (Level of Detail): 뷰포트 밖 차량 연산 절감
        self._lod_cx: float = 0.0
        self._lod_cy: float = 0.0
        self._lod_r2: float = float('inf')  # 제곱 반경; inf = LOD 비활성

        # 기본 메트릭 히스토리 (내장)
        self.metrics_history: Dict[str, List] = {
            'time': [],
            'avg_delay': [],
            'throughput': [],
            'avg_queue_length': [],
            'occupancy': []
        }

        random.seed(self.seed)
        self._clear_network_vehicles()

    # ------------------------------------------------------------------
    # 초기화
    # ------------------------------------------------------------------

    def _clear_network_vehicles(self):
        """네트워크 차선의 차량 참조를 모두 제거 (이전 시뮬레이션 잔류 방지)"""
        for road in self.network.roads.values():
            for lane in road.lanes:
                lane.vehicles.clear()

    def _initialize_traffic_lights(self):
        """모든 교차로에 신호등 초기화 (위상 엇갈림 적용)"""
        items = list(self.network.intersections.items())
        n = max(len(items), 1)
        for i, (int_id, intersection) in enumerate(items):
            directions = intersection.get_all_directions()
            # 교차로마다 사이클을 균등 분할한 오프셋 → 녹색파 연동
            offset = i * (config.DEFAULT_CYCLE_LENGTH / n)
            tl = TrafficLight(
                traffic_light_id=f"TL_{int_id}",
                intersection_id=int_id,
                controlled_directions=directions,
                phase_offset=offset,
            )
            self.signal_controllers[int_id] = SignalController(int_id, [tl])

    def setup_vehicle_generation(self, base_volume: int = 100,
                                 traffic_pattern: str = 'uniform',
                                 initial_density: float = 0.0):
        """
        차량 생성 설정 + 도로 위 초기 차량 배치.

        Args:
            base_volume: 시간당 경계 교차로 신규 진입 차량 수
            traffic_pattern: 'uniform' | 'rush_hour' | 'random'
            initial_density: 도로 초기 채우기 밀도 (0=비워둠, 0.25=25% 채움).
                             모든 도로 위에 균등 분산하여 현실적 초기 교통 상태 생성.
        """
        self.vehicle_generator = VehicleGenerator(
            self.network, base_volume, self.seed
        )
        self.traffic_pattern = traffic_pattern

        # 경계 교차로 탐색 (신규 진입 지점)
        self._boundary_intersections = \
            self.vehicle_generator.find_boundary_intersections()

        # 도로 위 초기 차량 배치
        if initial_density > 0 and self.network.roads:
            init_vehicles = self.vehicle_generator.fill_roads(
                initial_density, self.current_time)
            self._correct_signal_speeds(init_vehicles)  # 빨간 신호 앞 즉시 정차
            self.all_vehicles.extend(init_vehicles)
            bids = self._boundary_intersections
            print(f"  [초기배치] {len(init_vehicles)}대 도로 위 배치 "
                  f"(밀도 {initial_density:.0%})")
            bstr = ', '.join(bids[:4])
            if len(bids) > 4:
                bstr += f' 외 {len(bids)-4}개'
            print(f"  [진입점]   경계 교차로 {len(bids)}개: {bstr}")

        # 버스 노선이 있으면 디스패처 초기화
        self._setup_bus_dispatcher()

    def set_metrics_collector(self, collector):
        """외부 MetricsCollector 연결"""
        self.metrics_collector = collector

    def set_optimizer(self, optimizer):
        """외부 신호 최적화 컨트롤러 연결 (감응식, GA, RL)"""
        self.optimizer = optimizer

    def enable_multi_agent_orchestration(self):
        """
        교차로별 IntersectionAgent + NetworkOrchestrator 활성화.
        GUI에서 토글하거나 시뮬레이터 초기화 후 호출.
        """
        from agents.intersection_agent import IntersectionAgent
        from agents.network_orchestrator import NetworkOrchestrator

        self.intersection_agents = {
            int_id: IntersectionAgent(int_id, self)
            for int_id in self.network.intersections
        }
        self.network_orchestrator = NetworkOrchestrator(
            self.intersection_agents, self
        )
        print(f"  [오케스트레이터] {len(self.intersection_agents)}개 교차로 에이전트 활성화")

    def set_lod(self, cx: float, cy: float, radius_w: float):
        """LOD 중심/반경 설정. radius_w 밖 차량은 3스텝마다 1회만 업데이트."""
        self._lod_cx = cx
        self._lod_cy = cy
        self._lod_r2 = radius_w * radius_w

    def _correct_signal_speeds(self, vehicles: list) -> int:
        """
        fill_roads 직후 호출 전용.
        교차로 50% 이상 진행된 차량 중 빨간/황색 신호 앞 차량의 초기 속도를 0으로 교정.
        사전배치 차량이 첫 스텝에 신호 무시하고 교차로 진입하는 오류 방지.
        """
        from simulation.traffic_light import SignalColor
        corrected = 0
        for v in vehicles:
            if v.current_road is None or v.road_progress < 0.50:
                continue
            ctrl = self.signal_controllers.get(v.current_road.to_intersection_id)
            if not ctrl or not ctrl.traffic_lights:
                continue
            d = v.current_road.direction
            if d is None:
                continue
            try:
                sig = ctrl.traffic_lights[0].get_signal(d)
            except Exception:
                continue
            if sig in (SignalColor.RED, SignalColor.YELLOW):
                v.speed = 0.0
                corrected += 1
        return corrected

    def disable_multi_agent_orchestration(self):
        """멀티에이전트 오케스트레이션 비활성화 (에이전트 구독 해제)."""
        from agents.base_agent import AgentBus
        bus = AgentBus()
        for agent in self.intersection_agents.values():
            bus.unsubscribe(agent.name)
        if self.network_orchestrator:
            bus.unsubscribe('network_orchestrator')
        self.intersection_agents = {}
        self.network_orchestrator = None

    # ------------------------------------------------------------------
    # 메인 루프
    # ------------------------------------------------------------------

    def step(self):
        """시뮬레이션 한 스텝 진행"""
        dt = config.SIMULATION_TIME_STEP

        # 1. 신호등 업데이트
        if self.optimizer:
            self.optimizer.step(dt)
        else:
            for ctrl in self.signal_controllers.values():
                ctrl.update(dt)

        # 1b. 멀티에이전트 오케스트레이션 tick
        if self.network_orchestrator is not None:
            for agent in self.intersection_agents.values():
                agent.tick()
            self.network_orchestrator.tick()

        # 2. 차량 생성 (경계 교차로에서만 소량 진입)
        if self.vehicle_generator:
            count = self.vehicle_generator.get_spawn_rate(
                self.current_time, self.traffic_pattern
            )
            if count > 0:
                new_vehicles = self.vehicle_generator.generate_vehicles(
                    count, self.current_time,
                    allowed_origins=self._boundary_intersections or None
                )
                self.all_vehicles.extend(new_vehicles)

        # 2b. 버스 배차 tick
        if self.bus_dispatcher is not None:
            dispatched = self.bus_dispatcher.tick(dt, self._spawn_bus)
            # dispatched: 이번 스텝에 출발한 노선 ID 목록 (로깅용)

        # 3. 차량 이동 업데이트
        vehicles_to_remove = []
        lod_r2 = self._lod_r2
        lod_cx = self._lod_cx
        lod_cy = self._lod_cy
        for vehicle in self.all_vehicles:
            # LOD: 뷰포트 밖 차량은 3스텝마다 1회만 업데이트
            if lod_r2 < float('inf'):
                dx = getattr(vehicle, 'x', 0.0) - lod_cx
                dy = getattr(vehicle, 'y', 0.0) - lod_cy
                if dx * dx + dy * dy > lod_r2:
                    cnt = getattr(vehicle, '_lod_counter', 0) + 1
                    vehicle._lod_counter = cnt
                    if cnt < 3:
                        continue
                    vehicle._lod_counter = 0
            self._update_vehicle(vehicle, dt)
            if vehicle.time_destination_reached is not None:
                if self.metrics_collector:
                    self.metrics_collector.record_vehicle_completed(
                        vehicle, self.network
                    )
                self.completed_vehicles.append(vehicle)
                vehicles_to_remove.append(vehicle)

        # 4. 완료 차량 제거
        for vehicle in vehicles_to_remove:
            if vehicle.current_lane:
                vehicle.current_lane.remove_vehicle(vehicle)
                vehicle.current_lane = None
            # 차선변경 중 제거 시 구 차선(_prev_lane)에서도 정리
            prev_lane = getattr(vehicle, '_prev_lane', None)
            if prev_lane is not None:
                prev_lane.remove_vehicle(vehicle)
                vehicle._prev_lane = None
            vehicle.current_road = None
            if vehicle in self.all_vehicles:
                self.all_vehicles.remove(vehicle)

        # 4.5 사후 겹침 일괄 교정: 스텝 내 순서 불일치로 남은 겹침 해소
        self._resolve_remaining_overlaps()

        # 5. 메트릭 기록
        if self.current_step % config.METRICS_SAMPLE_INTERVAL == 0:
            self._record_metrics()
            if self.metrics_collector:
                self.metrics_collector.record_step(
                    self.current_time, self.all_vehicles, self.completed_vehicles
                )

        self.current_time += dt
        self.current_step += 1

    def run(self, duration: float = 3600.0,
            base_vehicle_volume: int = 100,
            traffic_pattern: str = 'uniform',
            verbose: bool = True):
        """
        시뮬레이션 실행

        Args:
            duration: 시뮬레이션 시간 (초)
            base_vehicle_volume: 시간당 기본 차량 수
            traffic_pattern: 교통 패턴
            verbose: 진행 상황 출력 여부
        """
        self.setup_vehicle_generation(base_vehicle_volume, traffic_pattern)
        total_steps = int(duration / config.SIMULATION_TIME_STEP)

        while self.current_step < total_steps:
            self.step()
            if verbose and self.current_step % 1000 == 0:
                pct = self.current_step / total_steps * 100
                print(f"  [{pct:5.1f}%] t={self.current_time:.0f}s  "
                      f"active={len(self.all_vehicles)}  "
                      f"done={len(self.completed_vehicles)}")

        if verbose:
            print(f"  완료: {self.current_time:.1f}s, "
                  f"처리 {len(self.completed_vehicles)}대")

    # ------------------------------------------------------------------
    # 차량 업데이트 (road-based movement)
    # ------------------------------------------------------------------

    def _update_vehicle(self, vehicle: Vehicle, dt: float):
        """
        차량 한 스텝 업데이트

        도로 기반 이동:
          1. 앞 차량 탐색 (같은 차선, 같은 도로)
          2. 신호 확인 → 정지선 가상 차량 삽입
          3. IDM 속도 계산
          4. road_progress 갱신 및 실제 좌표 동기화
          5. 교차로 도달 시 다음 도로로 전환
        """
        if vehicle.current_road is None:
            return

        # ── 전역 교착 탈출 ───────────────────────────────────────────────
        # 신호 2~3주기를 넘겨 연속 정지한 차량은 순환 교착으로 간주, 네트워크에서 제거.
        # (버스 정류장 정차는 dwell이 짧아 대상 아님 / 정상 적색대기도 1주기 이내)
        if vehicle.speed < 0.3:
            ss = vehicle._stopped_since
            if ss is None:
                vehicle._stopped_since = self.current_time
            elif self.current_time - ss > self.STUCK_TIMEOUT:
                vehicle.time_destination_reached = self.current_time
                self._stuck_removed += 1
                return
        else:
            vehicle._stopped_since = None

        # 회전 은닉 상태 처리 (좌/우회전: 교차로 박스 통과까지 숨김 유지)
        _hide_until = getattr(vehicle, '_hide_until_prog', 0.0)
        if _hide_until > 0.0:
            if vehicle.road_progress < _hide_until:
                vehicle.render_hidden = True   # 박스 안 → 계속 숨김
            else:
                vehicle._hide_until_prog = 0.0
                vehicle.render_hidden = False  # 박스 통과 → 등장
        elif getattr(vehicle, 'render_hidden', False):
            vehicle.render_hidden = False      # 직진 등: 1스텝 은닉 해제

        # 버스 정류장 정차: dwell_remaining > 0 이면 정류장 만(bay)으로 빠져 정지
        if vehicle.vehicle_type == 'bus':
            if vehicle.dwell_remaining > 0:
                vehicle.dwell_remaining = max(0.0, vehicle.dwell_remaining - dt)
                vehicle.speed = 0.0
                vehicle._in_bus_bay = True   # 본선 차로 비움 → 뒤 차량 추월 가능
                vehicle._stopped_since = None  # 정류장 정차는 교착 아님 (탈출 타이머 제외)
                if vehicle.dwell_remaining <= 0 and vehicle.current_stop is not None:
                    vehicle.current_stop.bus_departs()
                    vehicle.current_stop = None
                    vehicle._in_bus_bay = False   # 본선 복귀
                    # 재통합: bay 중 추월한 차량과 겹침 방지 (M5 억제)
                    if vehicle.current_road and vehicle.current_lane:
                        _rl_m = max(vehicle.current_road.length, 1.0) / config.WORLD_SCALE
                        _bh = vehicle.length * 0.5 / _rl_m
                        for _ov in vehicle.current_lane.vehicles:
                            if (_ov is vehicle
                                    or _ov.current_road is not vehicle.current_road
                                    or getattr(_ov, '_in_bus_bay', False)):
                                continue
                            _oh = _ov.length * 0.5 / _rl_m
                            _half_sum = _bh + _oh
                            if abs(_ov.road_progress - vehicle.road_progress) < _half_sum:
                                # 겹침 → 버스를 해당 차량 뒤 경계로 이동 (safe_distance 미포함)
                                vehicle.road_progress = min(
                                    vehicle.road_progress,
                                    _ov.road_progress - _half_sum
                                )
                                vehicle._correction_count = getattr(vehicle, '_correction_count', 0) + 1
                return
            # 정류장 접근 체크
            if (vehicle.current_road is not None
                    and vehicle.current_lane is not None):
                stop = self._check_bus_stop_approach(vehicle)
                if stop is not None and vehicle.current_stop is None:
                    dwell = stop.bus_arrives(vehicle)
                    vehicle.current_stop = stop
                    vehicle.dwell_remaining = dwell
                    vehicle.speed = 0.0
                    vehicle._in_bus_bay = True
                    vehicle._stopped_since = None
                    return

        # 다음 도로 공간 대기: 진입 가능해질 때까지 정지 유지 (inside_box 가속 억제)
        if getattr(vehicle, '_waiting_for_space', False):
            # WFS 중 차선변경 애니메이션이 남아 있으면 즉시 완료 — 정지 상태에서
            # lateral_progress가 갱신되지 않아 두 차선에 좀비로 잔류하는 현상 방지.
            if vehicle.is_lane_changing:
                vehicle.lane_index = vehicle.target_lane_index
                vehicle.is_lane_changing = False
                vehicle.lateral_progress = 0.0
                vehicle.turn_signal = ''
                prev_lane = getattr(vehicle, '_prev_lane', None)
                if prev_lane is not None and prev_lane is not vehicle.current_lane:
                    prev_lane.remove_vehicle(vehicle)
                vehicle._prev_lane = None
            # 8s 교착 탈출: 공간 유무와 무관하게 항상 먼저 실행
            ws = getattr(vehicle, '_wait_since', None)
            if ws is None:
                vehicle._wait_since = self.current_time
            elif self.current_time - ws > 8.0:
                vehicle.time_destination_reached = self.current_time
                return
            if self._approach_has_exit_space(vehicle):
                vehicle._waiting_for_space = False
                # 공간 확보 즉시 교차로 진입 시도 (transient M2 제거)
                # progress≥0.99면 이미 교차로 직전 — 다음 스텝 기다리지 않고 바로 전환
                if vehicle.road_progress >= 0.99:
                    self._advance_to_next_road(vehicle)
                return
            else:
                vehicle.speed = 0.0
                return   # 이 스텝에서 더 이상 처리하지 않음

        # committed=None + progress≥0.999: 경계 교차로 도달 또는 경로 없음 → 즉시 완료
        # — _pick_next_road_probabilistic이 None 반환하는 차량이 0.9999에 고착되는 현상 방지
        if (getattr(vehicle, 'use_turn_probs', False)
                and vehicle.road_progress >= 0.999
                and not getattr(vehicle, '_waiting_for_space', False)):
            _nxt = getattr(vehicle, '_committed_next_road', None)
            if _nxt is None:
                _nxt = self._get_committed_next_road(vehicle)
            if _nxt is None:
                if vehicle.current_lane:
                    vehicle.current_lane.remove_vehicle(vehicle)
                    vehicle.current_lane = None
                vehicle.time_destination_reached = self.current_time
                vehicle.current_road = None
                return

        road = vehicle.current_road
        # 모든 물리 계산은 미터 단위로 통일 (wu / WORLD_SCALE = meters)
        road_length_m = max(road.length, 1.0) / config.WORLD_SCALE

        # --- 앞 차량 탐색 (반환값도 meters) ---
        front_vehicle, front_distance = self._find_front_vehicle(vehicle)

        # --- 신호 확인 ---
        remaining_dist = (1.0 - vehicle.road_progress) * road_length_m  # meters
        target_int_id = road.to_intersection_id
        signal = self._get_approach_signal(vehicle, target_int_id)

        # 교차로 박스 반경 (meters): 연결된 도로 중 최대 차선 수 × lane_width
        # 단, 도로 길이의 50%를 초과하지 않음 — 짧은 도로에서도 게이트 구간 확보
        n_lanes_here = len(road.lanes)
        dest_max_lanes = n_lanes_here
        for _r in self.network.roads.values():
            if (_r.from_intersection_id == target_int_id
                    or _r.to_intersection_id == target_int_id):
                dest_max_lanes = max(dest_max_lanes, len(_r.lanes))
        _raw_box = dest_max_lanes * config.LANE_WIDTH / config.WORLD_SCALE
        box_edge = min(_raw_box, road_length_m * 0.5)  # 도로 길이 50% 상한

        # 앞범퍼~박스 가장자리 거리 (meters): 양수=박스 밖, 음수=이미 진입
        front_clearance = remaining_dist - box_edge - vehicle.length * 0.5

        inside_box = front_clearance <= 0.0

        if inside_box:
            # ── 이미 교차로 박스 안 → 신호 무시, 속도 회복, 무조건 통과 ──────────
            vehicle.desired_speed = vehicle._base_desired_speed
            vehicle._gate_wait_since = None

        elif signal == SignalColor.YELLOW:
            # ── 황색: 교차로 진입 전 정차 가능하면 반드시 정차 ─────────────────
            # 규칙: 황색→적색 전에 교차로 앞 도로 위에서 완전 정차.
            # 정지 불가(이미 너무 가까움) → 예외적으로 통과 허용.
            vehicle._gate_wait_since = None
            # 현재 속도에서 최대 감속으로 멈추는 최소 거리 (v²/2b)
            needed_m = vehicle.speed * vehicle.speed / (
                2.0 * max(vehicle.comfortable_decel, 0.1))
            if needed_m <= front_clearance:
                # 정지 가능 → 정지선 삽입, 목표속도 0 (완전 정지 의도)
                stop_dist = front_clearance + vehicle.safe_distance
                if front_vehicle is None or front_distance > stop_dist:
                    front_vehicle = _StopLine()
                    front_distance = stop_dist
                vehicle.desired_speed = 0.0
            else:
                # 이미 정지 불가 → 교차로 통과 (inside_box에서 신호 무시됨)
                vehicle.desired_speed = vehicle._base_desired_speed

        elif signal == SignalColor.RED:
            # ── 적색 → 정지선 삽입, 목표속도 base 유지 (IDM이 감속 처리) ─────────
            vehicle._gate_wait_since = None
            stop_dist = front_clearance + vehicle.safe_distance
            if front_vehicle is None or front_distance > stop_dist:
                front_vehicle = _StopLine()
                front_distance = stop_dist
            vehicle.desired_speed = vehicle._base_desired_speed

        else:
            # ── 녹색, 박스 밖 → 다음 도로 만차 체크(교차로 봉쇄 방지) ──────────
            vehicle.desired_speed = vehicle._base_desired_speed
            if not self._approach_has_exit_space(vehicle):
                # 교차로 진입 게이트 대기 타임아웃:
                # 다음 도로가 10s 이상 꽉 찬 경우 WFS=True로 전환해 8s 후 제거
                gws = getattr(vehicle, '_gate_wait_since', None)
                if gws is None:
                    vehicle._gate_wait_since = self.current_time
                elif self.current_time - gws > 10.0:
                    vehicle._waiting_for_space = True
                    vehicle._wait_since = self.current_time  # WFS 전환 시점부터 8s
                    vehicle._gate_wait_since = None
                    vehicle.speed = 0.0
                    return
                stop_dist = front_clearance + vehicle.safe_distance
                if front_vehicle is None or front_distance > stop_dist:
                    front_vehicle = _StopLine()
                    front_distance = stop_dist
            else:
                vehicle._gate_wait_since = None

        # --- IDM 속도 갱신 (모두 SI 단위: m, m/s, m/s²) ---
        vehicle.update(dt, front_vehicle, front_distance)

        # 비상 안전: 겹침 감지 시 위치 교정(push-back) + 즉시 정지
        if (front_vehicle is not None
                and hasattr(front_vehicle, 'road_progress')
                and front_vehicle.current_road is vehicle.current_road):
            _em_gap = ((front_vehicle.road_progress - vehicle.road_progress)
                       * road_length_m
                       - front_vehicle.length * 0.5 - vehicle.length * 0.5)
            if _em_gap < 0:
                # 즉시 정지
                vehicle.speed = 0.0
                # 위치 교정: 앞차 뒤 차체 반길이 경계로만 이동 (safe_distance 미포함)
                # — IDM이 다음 스텝에서 safe_distance를 자연스럽게 유지함
                _corrected = (front_vehicle.road_progress
                              - (front_vehicle.length * 0.5
                                 + vehicle.length * 0.5)
                              / road_length_m)
                _min_prog = vehicle.length * 0.5 / road_length_m
                vehicle.road_progress = max(_corrected, _min_prog)
                vehicle._correction_count = getattr(vehicle, '_correction_count', 0) + 1
            elif _em_gap < vehicle.length * 0.3:
                # 충돌 임박 경보: 추가 감속 (IDM 위에 extra 3×comfortable_decel)
                vehicle.speed = max(0.0,
                    vehicle.speed - vehicle.comfortable_decel * 3.0 * dt)

        # --- 도로 진행도 갱신 (speed[m/s] / road_length_m[m] = 무차원/s) ---
        vehicle.road_progress += vehicle.speed * dt / road_length_m
        self._update_lane_change(vehicle, dt)

        # 실제 좌표 동기화 (도로 위 선형 보간)
        from_int = self.network.intersections.get(road.from_intersection_id)
        to_int   = self.network.intersections.get(road.to_intersection_id)
        if from_int is None or to_int is None:
            # 교차로가 삭제됐거나 stale road — 차량을 제거
            vehicle.time_destination_reached = self.current_time
            vehicle.current_road = None
            return
        t = min(max(vehicle.road_progress, 0.0), 1.0)
        vehicle.x = from_int.x + (to_int.x - from_int.x) * t
        vehicle.y = from_int.y + (to_int.y - from_int.y) * t

        # --- 진행 방향 부드럽게 보간 (교차로 회전 시 깜빡임 방지) ---
        # from_int, to_int은 위에서 이미 계산 (None 이면 이미 return됨)
        target_h = math.atan2(to_int.y - from_int.y, to_int.x - from_int.x)
        diff_h = (target_h - vehicle.heading_rad + math.pi) % (2 * math.pi) - math.pi
        # 회전 속도: ~90°/1.2s (교차로 반경 12m 통과 시간에 맞춤)
        max_dh = math.pi * 0.75 * dt
        vehicle.heading_rad += max(-max_dh, min(max_dh, diff_h))

        # --- 교차로 도달 처리 ---
        # 박스 진입 전 '다음 도로 만차' 체크(위 else 블록)가 정상 작동하면
        # 여기까지 왔다면 진입 가능 상태 → 항상 전환
        if vehicle.road_progress >= 1.0:
            self._advance_to_next_road(vehicle)

    def _find_front_vehicle(self, vehicle: Vehicle
                            ) -> Tuple[Optional[Vehicle], float]:
        """
        같은 도로에서 바로 앞 차량 탐색.
        차선변경 중에는 구 차선(_prev_lane)과 신 차선(current_lane) 모두 검색.
        (구 차선에만 있는 앞차를 못 보는 유령 충돌 방지)

        Returns:
            (앞 차량, 차간 거리(미터))  — 없으면 (None, inf)
        """
        if vehicle.current_lane is None or vehicle.current_road is None:
            return None, float('inf')

        best_vehicle = None
        best_gap = float('inf')

        # 차선변경 중이면 구 차선까지 포함해 앞차 탐색
        lanes_to_search = [vehicle.current_lane]
        if vehicle.is_lane_changing:
            prev_lane = getattr(vehicle, '_prev_lane', None)
            if prev_lane is not None and prev_lane is not vehicle.current_lane:
                lanes_to_search.append(prev_lane)

        seen = set()  # 같은 차량을 두 차선에서 중복 검색하지 않음
        for lane in lanes_to_search:
            for other in lane.vehicles:
                if other is vehicle or id(other) in seen:
                    continue
                seen.add(id(other))
                if other.current_road is not vehicle.current_road:
                    continue
                # 버스 정류장 정차(bay) 버스는 앞차로 정상 인식 — 실제 물리적 bay가
                # 없으므로 투명 처리하면 동일 차선 후방 차량이 그대로 돌진함.
                # 뒤차는 IDM이 자연스럽게 브레이크를 밟고, 여유 시 자율 차선변경으로 추월.

                progress_diff = other.road_progress - vehicle.road_progress
                if progress_diff <= 0:
                    continue  # 뒤에 있거나 동일 위치 (겹침 상태에서 상호 잠금 방지)

                # progress 차이 × 도로 길이(m) → 범퍼 간 거리(m)
                raw_gap = (progress_diff * vehicle.current_road.length / config.WORLD_SCALE
                           - other.length / 2.0
                           - vehicle.length / 2.0)
                # push-back이 있으므로 floor 제거 — IDM이 실제 gap으로 더 강하게 반응
                if raw_gap < best_gap:
                    best_gap = raw_gap
                    best_vehicle = other

        # 앞 차 급감속 예측: 제동 중이면 유효 간격 축소 → 선제 반응 (양수 gap에만 적용)
        # 최대 60% 축소 — 차간 연쇄 반응 지연 보상
        if best_vehicle is not None and best_vehicle.acceleration < -0.5 and best_gap > 0:
            ratio = min(0.60, abs(best_vehicle.acceleration) / (1.5 * config.IDM_COMFORTABLE_DECELERATION))
            best_gap = max(0.1, best_gap * (1.0 - ratio))

        # IDM 계산에서 0 나눗셈 방지용 최소값만 유지 (push-back이 실제 겹침 해소)
        return best_vehicle, max(best_gap, 0.1)

    def _get_approach_signal(self, vehicle: Vehicle,
                             intersection_id: str) -> SignalColor:
        """
        차량이 접근 중인 교차로의 해당 방향 신호 반환

        차량이 주행 중인 도로의 direction(예: 'E')에 대한 신호를 조회.
        고가/지하차도는 신호 적용 안 함 (연속 흐름).
        """
        if vehicle.current_road and getattr(vehicle.current_road, 'level', 0) != 0:
            return SignalColor.GREEN

        ctrl = self.signal_controllers.get(intersection_id)
        if ctrl is None or not ctrl.traffic_lights:
            return SignalColor.GREEN

        tl = ctrl.traffic_lights[0]
        direction = vehicle.current_road.direction if vehicle.current_road else None
        if direction is None:
            return SignalColor.GREEN

        return tl.get_signal(direction)

    def _assign_next_turn(self, vehicle: Vehicle, road) -> str:
        """도로 진입 시 20/20/60 비율 기반 회전 의도 배정.

        현재 도로 위 다른 차량들의 next_turn 분포를 확인해
        left·right 비율이 목표치(각 20%)에 미달하면 해당 방향으로 배정.
        목표 비율 달성 시 straight 배정. 버스는 항상 straight (노선 따름).
        """
        if vehicle.vehicle_type == 'bus':
            return 'straight'

        all_v = [v for lane in road.lanes for v in lane.vehicles if v is not vehicle]
        total = len(all_v)

        if total == 0:
            # 도로 위 차량 없음 → 20/20/60 기본 확률로 배정
            r = random.random()
            if r < config.TURN_LEFT_RATIO:
                return 'left'
            elif r < config.TURN_LEFT_RATIO + config.TURN_RIGHT_RATIO:
                return 'right'
            return 'straight'

        left_n  = sum(1 for v in all_v if getattr(v, 'next_turn', 'straight') == 'left')
        right_n = sum(1 for v in all_v if getattr(v, 'next_turn', 'straight') == 'right')
        left_ratio  = left_n  / total
        right_ratio = right_n / total

        # 두 방향 모두 목표 미달 → 랜덤으로 하나 채움
        if left_ratio < config.TURN_LEFT_RATIO and right_ratio < config.TURN_RIGHT_RATIO:
            return 'left' if random.random() < 0.5 else 'right'
        if left_ratio < config.TURN_LEFT_RATIO:
            return 'left'
        if right_ratio < config.TURN_RIGHT_RATIO:
            return 'right'
        return 'straight'

    def _pick_next_road_probabilistic(self, intersection_id: str,
                                      current_road, vehicle=None) -> Optional[Road]:
        """다음 도로를 확률적으로 선택.

        vehicle.next_turn (left/right/straight) 기반 가중치:
        - 해당 방향 도로: 0.80  /  나머지: 0.08
        - 우회전: 가장 우측 물리 차선 차량에 한해 허용 (비우측이면 0 → 직진·좌회전 선택)
        - 좌회전: 가장 좌측 물리 차선 차량에 허용 (비좌측이면 패널티)
        - U턴 도로(came_from으로 돌아가는 도로)는 항상 제외
        """
        inter = self.network.intersections.get(intersection_id)
        if inter is None:
            return None

        came_from = (current_road.from_intersection_id
                     if current_road else None)

        # 후보 수집: 자기루프·U턴 제외
        all_roads = [r for r in inter.outgoing_roads.values()
                     if r.from_intersection_id != r.to_intersection_id]
        candidates = [r for r in all_roads if r.to_intersection_id != came_from]
        if not candidates:
            candidates = all_roads  # 막다른 곳: 예외적으로 U턴만 있으면 허용
        if not candidates:
            return None

        # 최근 방문 교차로 제외 (단거리 순환 방지)
        if vehicle is not None:
            _recent_set = set(getattr(vehicle, '_recent_nodes', []))
            if _recent_set:
                _no_recent = [r for r in candidates
                              if r.to_intersection_id not in _recent_set]
                if _no_recent:
                    vehicle._cycle_count = 0  # type: ignore[attr-defined]
                    candidates = _no_recent
                else:
                    _cyc = getattr(vehicle, '_cycle_count', 0) + 1
                    vehicle._cycle_count = _cyc  # type: ignore[attr-defined]
                    if _cyc > 3:
                        return None  # 탈출 불가 소규모 부분그래프 → 차량 종료

        if len(candidates) == 1:
            return candidates[0]

        DIRS = ['N', 'E', 'S', 'W']
        cur_dir = current_road.direction if current_road else None

        # 차선 위치 확인
        _is_rightmost = (
            vehicle is None
            or current_road is None
            or not current_road.lanes
            or vehicle.current_lane is current_road.lanes[-1]
        )
        _is_leftmost = (
            vehicle is None
            or current_road is None
            or not current_road.lanes
            or vehicle.current_lane is current_road.lanes[0]
        )

        # 차량의 회전 의도
        next_turn = getattr(vehicle, 'next_turn', 'straight') if vehicle else 'straight'

        options: List = []
        weights: List[float] = []
        for road in candidates:
            if cur_dir in DIRS and road.direction in DIRS:
                diff = (DIRS.index(road.direction) - DIRS.index(cur_dir)) % 4
                if diff == 1:
                    # 우회전: 가장 우측 차선만 허용 (비우측이면 가중치 0)
                    if not _is_rightmost:
                        w = 0.0
                    elif next_turn == 'right':
                        w = 0.80   # 의도한 방향
                    else:
                        w = 0.05   # 의도 불일치지만 우측 차선이면 소량 허용
                elif diff == 3:
                    # 좌회전: 가장 좌측 차선 우선 (비좌측이면 패널티)
                    if next_turn == 'left':
                        w = 0.80 if _is_leftmost else 0.40
                    else:
                        w = 0.05 if _is_leftmost else 0.02
                elif diff == 0:
                    # 직진
                    w = 0.80 if next_turn == 'straight' else 0.10
                else:
                    w = 0.01  # U턴 방향 도로(예외적 상황)
            else:
                w = 1.0 / len(candidates)

            # 버스는 자동차 전용도로(motorway/motorway_link) 진입 금지
            if (w > 0
                    and vehicle is not None
                    and getattr(vehicle, 'vehicle_type', '') == 'bus'
                    and getattr(road, 'is_motorway', False)):
                w = 0.0
            # 혼잡 회피: 도로 점유율 60% 초과 시 가중치 패널티
            if w > 0 and road.lanes:
                occ = sum(l.get_occupancy() for l in road.lanes) / len(road.lanes)
                if occ > 0.6:
                    w *= max(0.05, 1.0 - (occ - 0.6) * 2.5)
            options.append(road)
            weights.append(w)

        total = sum(weights)
        if total <= 0:
            return random.choice(options)
        r = random.random() * total
        cum = 0.0
        for road, w in zip(options, weights):
            cum += w
            if r <= cum:
                return road
        return options[-1]

    def _advance_to_next_road(self, vehicle: Vehicle):
        """
        교차로 도달 후 다음 도로로 이동 또는 목적지 도달 처리.

        use_turn_probs=True 차량은 확률적 회전으로 다음 도로를 선택하고
        Dijkstra 경로를 재계산한다. False면 기존 경로를 엄격히 따른다.

        진입 전 공간 검사: 새 도로에 차체 겹침 없이 진입할 위치가 없으면
        현재 도로 끝(0.9999)에서 대기 후 다음 스텝 재시도.
        """
        if not vehicle.path or vehicle.path_index >= len(vehicle.path):
            vehicle.time_destination_reached = self.current_time
            return

        arrived_at = vehicle.path[vehicle.path_index]
        prev_road = vehicle.current_road  # 이전 도로 저장 (헤딩·overshoot용)

        # 최근 방문 교차로 누적 (A→B→…→A 단거리 순환 방지용; maxlen=8)
        _recent = getattr(vehicle, '_recent_nodes', [])
        if not _recent or _recent[-1] != arrived_at:
            _recent = (_recent + [arrived_at])[-8:]
            vehicle._recent_nodes = _recent

        # ── ① 목적지 도달 확인 ────────────────────────────────────────────
        if arrived_at == vehicle.destination:
            if vehicle.current_lane:
                vehicle.current_lane.remove_vehicle(vehicle)
                vehicle.current_lane = None
            vehicle.time_destination_reached = self.current_time
            vehicle.current_road = None
            return

        # ── ② 다음 도로 선택 (아직 이전 차선에서 제거하지 않음) ──────────
        _orig_path = vehicle.path[:]
        _orig_path_index = vehicle.path_index

        if getattr(vehicle, 'use_turn_probs', False):
            # 접근 구간에서 확정해 둔 도로 우선 사용 (게이트와 일치)
            next_road = getattr(vehicle, '_committed_next_road', None)
            # 캐시된 도로가 최근 방문 노드로 이어지면 무효화 (순환 방지)
            if next_road is not None:
                _committed_to = next_road.to_intersection_id
                if _committed_to in set(getattr(vehicle, '_recent_nodes', [])):
                    next_road = None
                    vehicle._committed_next_road = None
            if (next_road is None
                    or next_road.from_intersection_id != arrived_at
                    or not next_road.lanes):
                next_road = self._pick_next_road_probabilistic(
                    arrived_at, prev_road, vehicle)
            if next_road is None or not next_road.lanes:
                if vehicle.current_lane:
                    vehicle.current_lane.remove_vehicle(vehicle)
                    vehicle.current_lane = None
                vehicle.time_destination_reached = self.current_time
                vehicle.current_road = None
                return
            next_int_id = next_road.to_intersection_id
            new_tail = find_shortest_path(
                self.network, next_int_id, vehicle.destination)
            if new_tail and len(new_tail) >= 1:
                vehicle.path = (vehicle.path[:vehicle.path_index + 1]
                                + new_tail[1:])
            else:
                vehicle.path = vehicle.path[:vehicle.path_index + 1] + [next_int_id]
            vehicle.path_index += 1
        else:
            vehicle.path_index += 1
            if vehicle.path_index >= len(vehicle.path):
                if vehicle.current_lane:
                    vehicle.current_lane.remove_vehicle(vehicle)
                    vehicle.current_lane = None
                vehicle.time_destination_reached = self.current_time
                vehicle.current_road = None
                return
            next_int_id = vehicle.path[vehicle.path_index]
            next_road = self.network.get_road(arrived_at, next_int_id)
            if next_road is None or not next_road.lanes:
                if vehicle.current_lane:
                    vehicle.current_lane.remove_vehicle(vehicle)
                    vehicle.current_lane = None
                vehicle.time_destination_reached = self.current_time
                vehicle.current_road = None
                return

        # ── ③ 회전 유형 결정 + 차선 배정 ─────────────────────────────────
        _turn_type = self._get_turn_type(
            getattr(prev_road, 'direction', 'N') if prev_road else 'N',
            getattr(next_road, 'direction', 'N')
        )

        # 이 차량이 진입 가능한 차선 타입 목록
        _allowed_lt = config.VEHICLE_TYPES.get(
            vehicle.vehicle_type, {}).get('allowed_lane_types', ['general', 'mixed'])

        def _pick_lane(lanes, preferred_idx=None):
            """차선 타입 제한을 지키며 적절한 차선 선택."""
            _bus_ok = 'bus' in _allowed_lt  # 이 차량은 버스 전용차선 진입 가능?

            if preferred_idx is not None:
                pl = lanes[preferred_idx]
                if pl.lane_type in _allowed_lt:
                    return pl
            # 1순위: 허용 타입 중 여유 있는 차선
            for lane in lanes:
                if lane.lane_type in _allowed_lt and len(lane.vehicles) < lane.capacity:
                    return lane
            # 2순위: 폴백 — 일반차/트럭은 버스 전용차선(bus) 절대 불가
            for lane in lanes:
                if lane.lane_type == 'bus' and not _bus_ok:
                    continue
                if len(lane.vehicles) < lane.capacity:
                    return lane
            # 3순위: 만차여도 버스 전용차선 제외한 첫 차선
            for lane in lanes:
                if lane.lane_type != 'bus' or _bus_ok:
                    return lane
            return lanes[0]

        if _turn_type == 'right':
            target_lane = _pick_lane(next_road.lanes, preferred_idx=-1 % len(next_road.lanes))
        elif _turn_type == 'left':
            target_lane = _pick_lane(next_road.lanes, preferred_idx=0)
        else:
            # 직진: 현재 차선 인덱스를 유지 (없으면 중간 차선)
            _same_idx = min(vehicle.lane_index, len(next_road.lanes) - 1)
            target_lane = _pick_lane(next_road.lanes, preferred_idx=_same_idx)

        # ── ④ overshoot 기반 진입 위치 계산 ──────────────────────────────
        _prev_road_len_m = (prev_road.length / config.WORLD_SCALE
                            if prev_road is not None else 33.0)
        _road_len_m = next_road.length / config.WORLD_SCALE
        _overshoot_m = max(0.0, vehicle.road_progress - 1.0) * _prev_road_len_m
        _min_entry_m = vehicle.length * 0.5
        _min_start_prog = _min_entry_m / max(_road_len_m, 1.0)
        _new_start_prog = max(_min_entry_m, _overshoot_m) / max(_road_len_m, 1.0)
        # 상한: 대형차(버스·트럭)가 짧은 도로에서 차체 길이 이상 들어가지 않도록
        # min_start_prog 보다 작으면 안 됨 (버스 12m on 30m road → 최소 20%)
        _new_start_prog = min(_new_start_prog, max(0.10, _min_start_prog))

        # ── ⑤ 진입 가능 여부 검사 (이전 차선에 있는 상태에서) ─────────────
        _new_speed = vehicle.speed
        _can_enter = True

        _existing = sorted(
            [(v.road_progress, v) for v in target_lane.vehicles
             if v is not vehicle and v.current_road is next_road],
            key=lambda x: x[0]
        )

        for _fp, _fv in _existing:
            _half_sum = _fv.length * 0.5 + vehicle.length * 0.5
            _dist_m = (_fp - _new_start_prog) * _road_len_m
            if _dist_m < -(_half_sum + vehicle.safe_distance):
                continue
            _gap = _dist_m - _half_sum

            if _dist_m >= 0:
                # ── 앞에 있는 차량 ──
                if _gap >= vehicle.safe_distance:
                    continue
                if _gap < 0:
                    # 겹침: 뒤로 후퇴 가능한지 확인
                    _safe_pos = _fp - (_half_sum + vehicle.safe_distance) / _road_len_m
                    if _safe_pos >= _min_start_prog:
                        _new_start_prog = _safe_pos
                        _new_speed = min(_new_speed, max(_fv.speed, 0.0))
                    else:
                        _can_enter = False
                        break
                else:
                    # 안전거리 미달: 속도 제한 (gap ≥ 0 이므로 겹침 아님)
                    _max_v = math.sqrt(max(0.0, 2.0 * vehicle.comfortable_decel
                                           * (_gap - vehicle.safe_distance)))
                    _new_speed = min(_new_speed, _max_v)
            else:
                # ── 뒤에 있는 차량과 겹침 → 앞으로 이동 ──
                if _gap >= 0:
                    continue
                _safe_pos_fwd = _fp + (_half_sum + vehicle.safe_distance) / _road_len_m
                if _safe_pos_fwd <= 0.10:
                    _new_start_prog = max(_new_start_prog, _safe_pos_fwd)
                else:
                    _can_enter = False
                    break

        if not _can_enter:
            # 경로 상태 복원 후 현재 도로 끝에서 대기
            vehicle.path = _orig_path
            vehicle.path_index = _orig_path_index
            vehicle.road_progress = min(vehicle.road_progress, 0.9999)
            vehicle.speed = 0.0
            vehicle._waiting_for_space = True   # ← inside_box 가속 억제
            # 최초 진입 대기 시각 기록 — 속도 진동이 있어도 리셋하지 않음
            if getattr(vehicle, '_wait_since', None) is None:
                vehicle._wait_since = self.current_time
            return

        # ── ⑥ 진입 확정: 이전 차선 제거 → 새 차선 등록 ───────────────────
        # 같은 도로 반복 방문 감지: 3회 이상 → 순환 루프 → 차량 종료
        # (use_turn_probs=True/False 모두 적용, 긴 순환경로도 포착)
        _rv = getattr(vehicle, '_road_visit_counts', {})
        _rv_count = _rv.get(next_road.road_id, 0) + 1
        _rv[next_road.road_id] = _rv_count
        vehicle._road_visit_counts = _rv  # type: ignore[attr-defined]
        if _rv_count > 1:
            if vehicle.current_lane:
                vehicle.current_lane.remove_vehicle(vehicle)
                vehicle.current_lane = None
            vehicle.time_destination_reached = self.current_time
            vehicle.current_road = None
            return

        if vehicle.current_lane:
            vehicle.current_lane.remove_vehicle(vehicle)
            vehicle.current_lane = None

        target_lane.add_vehicle(vehicle)
        vehicle.current_road = next_road
        vehicle.current_lane = target_lane
        vehicle.road_progress = _new_start_prog
        vehicle.speed = _new_speed
        vehicle._waiting_for_space = False  # 진입 완료 → 대기 해제
        vehicle._wait_since = None          # 다음 교차로에서 새 타이머 사용
        vehicle._committed_next_road = None  # 확정 도로 캐시 초기화 (다음 교차로에서 재확정)
        vehicle.lane_index = next_road.lanes.index(target_lane)

        # 새 도로 진입 시 다음 교차로 회전 의도 배정 (20/20/60 비율 유지)
        vehicle.next_turn = self._assign_next_turn(vehicle, next_road)

        # 교차로 통과 시 은닉: 직진=1스텝, 좌/우회전=박스 통과까지
        vehicle.render_hidden = True
        if _turn_type in ('left', 'right'):
            _max_ln_new = max(
                (len(r.lanes) for r in self.network.roads.values()
                 if r.from_intersection_id == next_road.from_intersection_id
                 or r.to_intersection_id == next_road.from_intersection_id),
                default=2,
            )
            _raw_box_new = _max_ln_new * config.LANE_WIDTH / config.WORLD_SCALE
            _box_edge_new_m = min(_raw_box_new, _road_len_m * 0.45)
            vehicle._hide_until_prog = _box_edge_new_m / max(_road_len_m, 1.0)
        else:
            vehicle._hide_until_prog = 0.0

        # 헤딩 초기화: 새 도로 방향으로 스냅 (우회전이면 즉시 새 방향)
        _target_fi = self.network.intersections.get(next_road.from_intersection_id)
        _target_ti = self.network.intersections.get(next_road.to_intersection_id)
        if _target_fi and _target_ti:
            vehicle.heading_rad = math.atan2(
                _target_ti.y - _target_fi.y,
                _target_ti.x - _target_fi.x
            )
        elif prev_road is not None:
            _pfi = self.network.intersections.get(prev_road.from_intersection_id)
            _pti = self.network.intersections.get(prev_road.to_intersection_id)
            if _pfi and _pti:
                vehicle.heading_rad = math.atan2(_pti.y - _pfi.y,
                                                 _pti.x - _pfi.x)
        vehicle.target_lane_index = vehicle.lane_index
        vehicle.is_lane_changing = False
        vehicle.lateral_progress = 0.0
        vehicle.turn_signal = ''

    def _get_committed_next_road(self, vehicle: Vehicle):
        """교차로 진입 전 다음 도로를 1회 확정하고 캐시.

        게이트(_approach_has_exit_space)와 실제 진입(_advance_to_next_road)이
        동일한 도로를 보도록 보장 → '후보 중 하나는 공간 있음'으로 박스에 진입했다가
        실제로는 만차 도로를 골라 박스 위에 멈추는 gridlock을 차단.
        """
        road = vehicle.current_road
        if road is None:
            return None
        arrived_at = road.to_intersection_id
        if arrived_at == vehicle.destination:
            return None  # 목적지 — 출구 없음

        cached = getattr(vehicle, '_committed_next_road', None)
        if (cached is not None
                and cached.from_intersection_id == arrived_at
                and cached.lanes):
            return cached

        if getattr(vehicle, 'use_turn_probs', False):
            nr = self._pick_next_road_probabilistic(arrived_at, road, vehicle)
        elif vehicle.path and vehicle.path_index + 1 < len(vehicle.path):
            nr = self.network.get_road(
                arrived_at, vehicle.path[vehicle.path_index + 1])
        else:
            nr = None

        vehicle._committed_next_road = nr
        return nr

    def _approach_has_exit_space(self, vehicle: Vehicle) -> bool:
        """박스 진입 게이트.
        use_turn_probs 차량: 항상 committed road(1회 확정)의 실제 공간만 검사.
        Dijkstra 경로 차량: progress>0.4부터 확정 도로, 이전에는 후보 중 하나라도."""
        road = vehicle.current_road
        if road is None:
            return True
        if road.to_intersection_id == vehicle.destination:
            return True
        if getattr(vehicle, 'use_turn_probs', False):
            # 확률 경로 차량: 처음부터 committed road 1개만 검사 (게이트-진입 일치)
            nxt = self._get_committed_next_road(vehicle)
            if nxt is None:
                return True
            return self._lane_has_entry_space(nxt, vehicle)
        if vehicle.road_progress > 0.4:
            nxt = self._get_committed_next_road(vehicle)
            if nxt is None:
                return True
            return self._lane_has_entry_space(nxt, vehicle)
        return self._next_road_has_space(vehicle)

    def _next_road_has_space(self, vehicle: Vehicle) -> bool:
        """다음 도로 진입 가능 여부 사전 확인 (side-effect 없음).
        공간 없으면 False → 교차로 봉쇄 방지(don't block the box)."""
        road = vehicle.current_road
        if road is None:
            return True
        arrived_at = road.to_intersection_id
        if arrived_at == vehicle.destination:
            return True  # 목적지 도착 → 완료 처리 허용
        inter = self.network.intersections.get(arrived_at)
        if inter is None:
            return True

        if not getattr(vehicle, 'use_turn_probs', False):
            # Dijkstra 경로: 정확한 다음 도로 확인
            if (not vehicle.path
                    or vehicle.path_index + 1 >= len(vehicle.path)):
                return True
            next_int_id = vehicle.path[vehicle.path_index + 1]
            next_road = self.network.get_road(arrived_at, next_int_id)
            if next_road is None or not next_road.lanes:
                return True
            return self._lane_has_entry_space(next_road, vehicle)
        else:
            # 확률 경로: 유턴 제외 후보 중 하나라도 공간 있으면 진입 허용
            came_from = road.from_intersection_id
            candidates = [r for r in inter.outgoing_roads.values()
                          if r.to_intersection_id != came_from and r.lanes]
            if not candidates:
                candidates = [r for r in inter.outgoing_roads.values()
                              if r.lanes]
            if not candidates:
                return True
            return any(self._lane_has_entry_space(r, vehicle)
                       for r in candidates)

    def _lane_has_entry_space(self, road, vehicle: Vehicle) -> bool:
        """해당 도로의 어느 차선이라도 차량 진입 공간 있으면 True.
        bay 정차 버스는 본선 외이므로 공간 계산에서 제외.
        안전 마진을 safe_distance*1.5로 높여 겹침 방지."""
        margin = vehicle.safe_distance * 1.5  # 게이트 판단은 실제 진입보다 여유 있게
        for lane in road.lanes:
            on_road = [v for v in lane.vehicles
                       if v.current_road is road
                       and not getattr(v, '_in_bus_bay', False)]
            if not on_road:
                return True
            first = min(on_road, key=lambda v: v.road_progress)
            gap = (first.road_progress * road.length / config.WORLD_SCALE
                   - first.length / 2.0 - vehicle.length / 2.0)  # meters
            if gap >= margin:
                return True
        return False

    def _intersection_is_clear(self, intersection_id: str) -> bool:
        """교차로 박스 안에 '진입 후 통과 중인' 차량이 없으면 True.

        핵심 구분:
          - from_intersection_id == 이 교차로인 도로 위 차량 → 교차로를 막 빠져나가는 중
            → 아직 박스 안이면 '점유 중'으로 판단 (신호 전환 보류)
          - to_intersection_id == 이 교차로인 도로 위 차량 → 정지선에 대기 중
            → 정지선 위치에 있으므로 교차로를 점유한 것으로 보지 않음

        이 구분 없이 전체를 검사하면, 정지선 대기 차량이 항상 반경 안에 잡혀
        신호가 영원히 전환되지 않는 Deadlock이 발생함.
        """
        inter = self.network.intersections.get(intersection_id)
        if inter is None:
            return True

        # 박스 반경 (world units): 출발 도로 기준 최대 폭
        box_r = config.LANE_WIDTH
        for road in self.network.roads.values():
            if road.from_intersection_id == intersection_id:
                box_r = max(box_r, len(road.lanes) * config.LANE_WIDTH)
        box_r_sq = box_r * box_r

        ix, iy = inter.x, inter.y
        for v in self.all_vehicles:
            if v.current_road is None:
                continue
            # 교차로를 '출발점'으로 하는 도로 위의 차량만 검사
            if v.current_road.from_intersection_id != intersection_id:
                continue
            dx = v.x - ix
            dy = v.y - iy
            if dx * dx + dy * dy < box_r_sq:
                return False
        return True

    # ------------------------------------------------------------------
    # 차선 변경
    # ------------------------------------------------------------------

    def _update_lane_change(self, vehicle: Vehicle, dt: float):
        """차선변경 애니메이션 진행, 자율 추월, 회전 의도 차선변경 트리거."""
        # 쿨다운 감소
        if vehicle._lane_change_cooldown > 0:
            vehicle._lane_change_cooldown -= dt

        if vehicle.is_lane_changing:
            vehicle.lateral_progress += dt / 3.5  # 3.5초에 부드럽게 완료
            if vehicle.lateral_progress >= 1.0:
                vehicle.lane_index = vehicle.target_lane_index
                vehicle.is_lane_changing = False
                vehicle.lateral_progress = 0.0
                vehicle.turn_signal = ''
                # 애니메이션 완료: 구 차선에서 제거 (신 차선에는 이미 등록됨)
                prev_lane = getattr(vehicle, '_prev_lane', None)
                if prev_lane is not None and prev_lane is not vehicle.current_lane:
                    prev_lane.remove_vehicle(vehicle)
                vehicle._prev_lane = None
            return

        road = vehicle.current_road
        if road is None:
            return
        n_lanes = len(road.lanes)

        # ── 자율 차선변경 (도로 20~80% 구간) ─────────────────────────────────────
        if (n_lanes > 1
                and vehicle._lane_change_cooldown <= 0
                and 0.20 <= vehicle.road_progress <= 0.80):
            fv, fgap = self._find_front_vehicle(vehicle)
            # 조건 A: 앞차가 느리고 간격이 좁음 → 추월
            cond_slow = (fv is not None
                         and fv.speed < vehicle._base_desired_speed * 0.70
                         and fgap < vehicle._base_desired_speed * vehicle.time_headway * 2.5)
            # 조건 B: 내 속도가 목표의 40% 미만(정체) → 빈 차선 탐색
            cond_jammed = vehicle.speed < vehicle._base_desired_speed * 0.40
            if cond_slow or cond_jammed:
                self._try_lane_change(vehicle, road)

        # ── 교차로 진입 차선변경 (도로 55~85% 구간) ─────────────────────────────
        # vehicle.next_turn 기반: left→최좌측, right→최우측, straight→중간
        if vehicle.road_progress < 0.55 or vehicle.road_progress > 0.85:
            return
        if n_lanes <= 1:
            return

        cur = vehicle.lane_index
        next_turn = getattr(vehicle, 'next_turn', 'straight')

        if vehicle._lane_change_cooldown <= 0:
            if next_turn == 'left' and cur > 0:
                # 좌회전: 가장 좌측 차선(0)으로 이동
                self._try_lane_change(vehicle, road, force_delta=-1)
            elif next_turn == 'right' and cur < n_lanes - 1:
                # 우회전: 가장 우측 차선(n-1)으로 이동
                self._try_lane_change(vehicle, road, force_delta=1)
            elif next_turn == 'straight' and n_lanes >= 3:
                # 직진: 맨 끝 차선이면 중간으로 이동 (중간 차선 선호)
                if cur == 0:
                    self._try_lane_change(vehicle, road, force_delta=1)
                elif cur == n_lanes - 1:
                    self._try_lane_change(vehicle, road, force_delta=-1)

    def _get_turn_type(self, current_dir: str, next_dir: str) -> str:
        """나침반 방향으로 회전 유형 판단: 'left' | 'right' | 'straight'
        U턴(diff=2)은 라우팅에서 배제되므로 straight로 분류 (도달 불가)."""
        dirs = ['N', 'E', 'S', 'W']
        if current_dir not in dirs or next_dir not in dirs:
            return 'straight'
        diff = (dirs.index(next_dir) - dirs.index(current_dir)) % 4
        if diff == 1: return 'right'
        if diff == 3: return 'left'
        return 'straight'  # diff==0(직진) 및 diff==2(U턴 불허) 모두 straight

    def _try_lane_change(self, vehicle: Vehicle, road, force_delta: int = None) -> bool:
        """안전 확인 후 차선변경. force_delta=None이면 자율 추월, 지정 시 해당 방향만 시도. 성공 시 True."""
        cur_idx = vehicle.lane_index
        n_lanes = len(road.lanes)
        # ※ road.length는 world units → 미터 변환 필수 (vehicle.length는 미터 단위)
        road_len_m = max(road.length, 1.0) / config.WORLD_SCALE

        best_adj = None
        best_front_gap = 0.0

        deltas = [force_delta] if force_delta is not None else ([-1, 1] if random.random() < 0.5 else [1, -1])

        for delta in deltas:
            adj_idx = cur_idx + delta
            if not (0 <= adj_idx < n_lanes):
                continue
            adj_lane = road.lanes[adj_idx]

            # 버스 전용차선 진입 불가: 일반차/트럭은 bus 전용 차선으로 변경 금지
            adj_lt = getattr(adj_lane, 'lane_type', 'general')
            vt_allowed = config.VEHICLE_TYPES.get(
                vehicle.vehicle_type, {}).get('allowed_lane_types', ['general', 'mixed'])
            if adj_lt not in vt_allowed:
                continue

            min_front = float('inf')
            min_rear = float('inf')
            for other in adj_lane.vehicles:
                if other.current_road is not road:
                    continue
                d = (other.road_progress - vehicle.road_progress) * road_len_m  # 미터
                clearance = abs(d) - other.length / 2.0 - vehicle.length / 2.0   # 미터
                if d > 0:
                    min_front = min(min_front, clearance)
                else:
                    min_rear = min(min_rear, clearance)

            # 교차로 진입(force): 앞 10m + 뒤 6m. 자율 추월: 앞 15m + 뒤 8m
            req_front = 10.0 if force_delta is not None else 15.0
            req_rear  = 6.0  if force_delta is not None else 8.0

            if min_front > req_front and min_rear > req_rear:
                if min_front > best_front_gap:
                    best_front_gap = min_front
                    best_adj = adj_idx

        if best_adj is None:
            return False

        # ── 차선변경 물리 이동 (애니메이션 중 양쪽 차선 visibility 유지) ──────
        # 구 차선에서 즉시 제거하지 않고 신 차선에만 추가한 뒤,
        # 구 차선 레퍼런스를 _prev_lane에 보관.
        # 이렇게 하면 구 차선 뒤 차량들이 IDM 탐색 시 이 차량을 여전히
        # '앞차'로 인식해 브레이크를 밟는다 (유령차 충돌 방지).
        new_lane = road.lanes[best_adj]
        vehicle._prev_lane = vehicle.current_lane  # 애니메이션 완료 시 제거할 구 차선
        new_lane.add_vehicle(vehicle)
        vehicle.current_lane = new_lane             # IDM·신호 탐색은 신 차선 기준

        # 애니메이션: lane_index는 시각적 시작점(현재 위치), target은 목표 차선
        vehicle.lane_index = cur_idx
        vehicle.target_lane_index = best_adj
        vehicle.is_lane_changing = True
        vehicle.lateral_progress = 0.0
        vehicle.turn_signal = 'R' if best_adj > cur_idx else 'L'
        vehicle._lane_change_cooldown = 4.0 if force_delta is not None else random.uniform(5.0, 9.0)
        return True

    # ------------------------------------------------------------------
    def _resolve_remaining_overlaps(self) -> None:
        """
        스텝 종료 후 잔여 겹침 일괄 교정.
        오름차순 + 패스 간 재정렬. 뒤차를 먼저 뒤로 밀고,
        도로 시작부 적체로 뒤로 못 보낼 때는 앞차를 앞으로 민다.
        이전 차량 간격을 반영한 min_floor 계산으로 연쇄 겹침을 완전 해소.
        """
        for road in self.network.roads.values():
            road_len_m = max(road.length, 1.0) / config.WORLD_SCALE
            for lane in road.lanes:
                # 정류장 만에 정차한 버스는 본선 밖 → 겹침 교정 대상에서 제외
                # bay 버스도 물리적으로 도로 위에 있으므로 겹침 교정 대상 포함
                on_road = [v for v in lane.vehicles if v.current_road is road]
                if len(on_road) < 2:
                    continue

                for _pass in range(max(1, len(on_road))):
                    _any_fixed = False
                    on_road.sort(key=lambda v: v.road_progress)

                    for i in range(len(on_road) - 1):
                        rear, front = on_road[i], on_road[i + 1]
                        min_sep = (rear.length * 0.5 + front.length * 0.5) / road_len_m
                        gap = ((front.road_progress - rear.road_progress) * road_len_m
                               - front.length * 0.5 - rear.length * 0.5)

                        if gap < 0:
                            rear.speed = 0.0
                            _eps = 1e-9  # 부동소수점 경계 노이즈 방지용 미소 마진
                            # 뒤차를 앞차 바로 뒤로 (safe_distance 없이 — 진동 방지)
                            corrected_rear = front.road_progress - min_sep - _eps
                            # min_floor: 이전 차량 간격 또는 도로 시작부 중 더 큰 값
                            if i > 0:
                                prev = on_road[i - 1]
                                prev_sep = (prev.length * 0.5 + rear.length * 0.5) / road_len_m
                                min_rear_prog = prev.road_progress + prev_sep + _eps
                            else:
                                min_rear_prog = rear.length * 0.5 / road_len_m

                            if corrected_rear >= min_rear_prog:
                                rear.road_progress = corrected_rear
                                rear._correction_count = getattr(rear, '_correction_count', 0) + 1
                                _any_fixed = True
                            else:
                                # 뒤로 못 보냄 → 앞차를 앞으로 밀기 (교차로 진입 방지)
                                new_front_prog = rear.road_progress + min_sep + _eps
                                # 90% 이상이면 앞차를 밀지 않음:
                                # 신호 정차 차량이 교차로 안으로 밀리는 현상 방지
                                if new_front_prog < 0.90:
                                    front.road_progress = new_front_prog
                                    front.speed = 0.0
                                    front._correction_count = getattr(front, '_correction_count', 0) + 1
                                    _any_fixed = True
                                # 교차로 직전이면 앞차는 밀지 않음 → 다음 스텝 IDM이 자연 해소

                    if not _any_fixed:
                        break

    # 메트릭
    # ------------------------------------------------------------------

    def _record_metrics(self):
        """내장 메트릭 히스토리 기록"""
        # 평균 대기 지체 (정지 차량 기준)
        waiting = [v for v in self.all_vehicles if v.speed < 0.1]
        avg_delay = (sum(v.total_time_waiting for v in waiting) / len(waiting)
                     if waiting else 0.0)

        throughput = len(self.completed_vehicles)

        # 교차로당 평균 대기행렬
        num_int = max(len(self.network.intersections), 1)
        total_waiting = sum(1 for v in self.all_vehicles if v.speed < 0.5)
        avg_queue = total_waiting / num_int

        # 도로 점유율
        total_cap = sum(
            lane.capacity
            for road in self.network.roads.values()
            for lane in road.lanes
        )
        occupancy = (len(self.all_vehicles) / total_cap
                     if total_cap > 0 else 0.0)

        self.metrics_history['time'].append(self.current_time)
        self.metrics_history['avg_delay'].append(avg_delay)
        self.metrics_history['throughput'].append(throughput)
        self.metrics_history['avg_queue_length'].append(avg_queue)
        self.metrics_history['occupancy'].append(occupancy)

    # ------------------------------------------------------------------
    # 버스 시스템
    # ------------------------------------------------------------------

    def _setup_bus_dispatcher(self):
        """네트워크에 버스 노선이 있으면 BusDispatcher 초기화."""
        from simulation.bus_system import BusDispatcher, BusRoute
        # 네트워크의 차선에서 버스 전용차로 발견 시 샘플 노선 자동 생성
        bus_lanes = [
            (road, lane)
            for road in self.network.roads.values()
            for lane in road.lanes
            if lane.lane_type == 'bus' and lane.bus_stops
        ]
        if not bus_lanes:
            return  # 버스 전용차로 없음 → 디스패처 불필요

        dispatcher = BusDispatcher(self.network)

        # 버스 정류장이 있는 도로를 경유하는 샘플 노선 생성
        # (실제로는 GTFS 등으로 주입해야 하지만, 시연을 위해 자동 구성)
        stops_all = [stop for _, lane in bus_lanes for stop in lane.bus_stops]
        if stops_all:
            route = BusRoute(
                route_id='AUTO_01',
                name='자동생성 간선노선',
                route_type='trunk',
                stops=stops_all[:10],  # 최대 10개 정류장
            )
            dispatcher.add_route(route)
            self.bus_dispatcher = dispatcher

    def _spawn_bus(self, route) -> Optional[Vehicle]:
        """
        배차 간격이 됐을 때 BusDispatcher가 호출하는 버스 생성 콜백.
        노선의 첫 번째 정류장 도로에 버스 1대 생성.
        """
        if not route.stops:
            return None
        first_stop = route.stops[0]
        road = self.network.roads.get(first_stop.road_id)
        if road is None or not road.lanes:
            return None

        # 버스 전용 또는 혼용 차선 우선 배정
        target_lane = None
        for lane in road.lanes:
            if lane.lane_type in ('bus', 'mixed') and len(lane.vehicles) < lane.capacity:
                target_lane = lane
                break
        if target_lane is None:
            for lane in road.lanes:
                if len(lane.vehicles) < lane.capacity:
                    target_lane = lane
                    break
        if target_lane is None:
            return None

        fi = self.network.intersections.get(road.from_intersection_id)
        ti = self.network.intersections.get(road.to_intersection_id)
        if fi is None or ti is None:
            return None

        spawn_prog = min(0.05, first_stop.progress * 0.5)

        # 스폰 위치 간격 검사: 기존 차량과 겹침 방지
        _road_len_m = max(road.length, 1.0) / config.WORLD_SCALE
        _bus_len = config.VEHICLE_TYPES.get('bus', {}).get('length', 12.0)
        _spawn_min_gap = config.IDM_SAFE_DISTANCE + _bus_len
        if any(
            abs(ev.road_progress - spawn_prog) * _road_len_m < _spawn_min_gap
            for ev in target_lane.vehicles
            if ev.current_road is road
        ):
            return None  # 스폰 위치 점유 — 다음 배차 주기에 재시도

        sx = fi.x + (ti.x - fi.x) * spawn_prog
        sy = fi.y + (ti.y - fi.y) * spawn_prog

        from simulation.vehicle import Vehicle
        bus = Vehicle(
            vehicle_id=f"BUS_{self.vehicle_generator.vehicle_counter:05d}",
            x=sx, y=sy,
            speed=0.0,
            vehicle_type='bus',
            current_lane=target_lane,
            destination=route.stops[-1].road_id if route.stops else None,
            time_created=self.current_time,
        )
        bus.route = route
        bus.current_road = road
        bus.road_progress = spawn_prog
        bus.lane_index = road.lanes.index(target_lane)
        bus.use_turn_probs = True
        bus.heading_rad = math.atan2(ti.y - fi.y, ti.x - fi.x)

        target_lane.add_vehicle(bus)
        self.all_vehicles.append(bus)
        if self.vehicle_generator:
            self.vehicle_generator.vehicle_counter += 1
            self.vehicle_generator.generated_vehicles.append(bus)
        return bus

    def _check_bus_stop_approach(self, vehicle: Vehicle) -> Optional[object]:
        """버스가 정류장 5m 이내에 접근했으면 해당 BusStop 반환."""
        road = vehicle.current_road
        lane = vehicle.current_lane
        if road is None or lane is None:
            return None
        road_len_m = road.length / config.WORLD_SCALE
        for stop in lane.bus_stops:
            if stop.road_id != road.road_id:
                continue
            if stop.is_occupied():
                continue
            dist_m = abs(vehicle.road_progress - stop.progress) * road_len_m
            # 정류장 5m 이내이고 아직 통과하지 않은 경우
            if dist_m < 5.0 and vehicle.road_progress < stop.progress + 0.02:
                return stop
        return None

    def get_simulation_stats(self) -> Dict:
        """시뮬레이션 통계 요약"""
        mh = self.metrics_history
        return {
            'current_time': self.current_time,
            'current_step': self.current_step,
            'total_vehicles_created': (len(self.completed_vehicles)
                                       + len(self.all_vehicles)),
            'active_vehicles': len(self.all_vehicles),
            'completed_vehicles': len(self.completed_vehicles),
            'network_stats': self.network.get_network_stats(),
            'metrics': mh,
            'summary': {
                'avg_delay': mh['avg_delay'][-1] if mh['avg_delay'] else 0.0,
                'throughput': mh['throughput'][-1] if mh['throughput'] else 0,
                'avg_queue': (mh['avg_queue_length'][-1]
                              if mh['avg_queue_length'] else 0.0),
                'occupancy': mh['occupancy'][-1] if mh['occupancy'] else 0.0,
            }
        }
