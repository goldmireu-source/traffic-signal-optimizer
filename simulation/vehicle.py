"""
차량 모델 및 운동 방정식
Vehicle Model - Intelligent Driver Model (IDM) Implementation
"""

import math
import random
from typing import Optional, List, Tuple, Dict
import heapq
import config


class Vehicle:
    """차량 클래스 - IDM 기반 이동 모델"""

    def __init__(self, vehicle_id: str, x: float, y: float,
                 speed: float = 0.0, vehicle_type: str = 'car',
                 current_lane=None, destination: str = None,
                 time_created: float = 0.0):
        """
        차량 초기화

        Args:
            vehicle_id: 차량 고유 ID
            x: x 좌표 (미터)
            y: y 좌표 (미터)
            speed: 초기 속도 (m/s)
            vehicle_type: 차량 종류 ('car', 'bus', 'truck')
            current_lane: 현재 차선 객체
            destination: 목적지 교차로 ID
            time_created: 생성 시간 (초)
        """
        self.vehicle_id = vehicle_id
        self.x = x
        self.y = y
        self.speed = speed
        self.acceleration = 0.0
        self.vehicle_type = vehicle_type
        self.current_lane = current_lane
        self.destination = destination

        # 경로 정보
        self.path: List[str] = []
        self.path_index: int = 1  # 현재 목표 교차로 인덱스 (path[path_index])

        # 도로 기반 위치 추적
        self.current_road = None       # 현재 주행 중인 Road 객체
        self.road_progress: float = 0.0  # 현재 도로 내 진행도 (0.0 ~ 1.0)

        # 성능 지표
        self.total_distance: float = 0.0
        self.total_time_waiting: float = 0.0
        self.time_created: float = time_created
        self.time_destination_reached: Optional[float] = None

        # 차량 물리 특성
        self.length = 5.0
        self.width = 2.0
        self.max_speed = 20.0
        self.max_acceleration = 2.0

        # IDM 파라미터
        self.desired_speed: float = config.IDM_DESIRED_SPEED
        self.safe_distance: float = config.IDM_SAFE_DISTANCE
        self.time_headway: float = config.IDM_TIME_HEADWAY
        self.max_accel: float = config.IDM_MAX_ACCELERATION
        self.comfortable_decel: float = config.IDM_COMFORTABLE_DECELERATION
        self.acceleration_exponent: int = config.IDM_ACCELERATION_EXP

        # 차량 타입별 특성 적용
        if self.vehicle_type in config.VEHICLE_TYPES:
            vtype = config.VEHICLE_TYPES[self.vehicle_type]
            self.length = vtype['length']
            self.width = vtype['width']
            self.max_speed = vtype['max_speed']
            self.max_acceleration = vtype['max_accel']
            self.desired_speed = min(config.IDM_DESIRED_SPEED, self.max_speed * 0.85)

        # 운전자 개인 특성: ±12% 개인차 (config 기준값에서 분포)
        _spd_var = random.uniform(0.88, 1.12)
        self.desired_speed = min(self.desired_speed * _spd_var, self.max_speed * 0.95)
        self.time_headway = max(0.7, config.IDM_TIME_HEADWAY * random.uniform(0.85, 1.20))
        self.safe_distance = max(1.0, config.IDM_SAFE_DISTANCE * random.uniform(0.85, 1.20))

        # 기본 목표속도 (신호 처리 후 복원용)
        self._base_desired_speed: float = self.desired_speed

        # 차선 위치 추적 (렌더링 및 차선변경 애니메이션용)
        self.lane_index: int = 0           # 현재 차선 인덱스 (0 = 가장 왼쪽/중앙선 근접)
        self.lateral_progress: float = 0.0 # 차선변경 진행도 (0→1)
        self.target_lane_index: int = 0    # 목표 차선
        self.is_lane_changing: bool = False
        self.turn_signal: str = ''         # '', 'L', 'R'

        # 자율 추월 차선변경 쿨다운 (초) — 너무 잦은 차선변경 방지
        self._lane_change_cooldown: float = random.uniform(0.0, 8.0)
        # 차선변경 애니메이션 중 유령차 방지: 구 차선 레퍼런스 (완료 시 제거됨)
        self._prev_lane = None

        # 시각적 진행 방향 (라디안) — 교차로 회전 시 부드럽게 보간됨
        self.heading_rad: float = 0.0

        # 우회전 교차로 텔레포트 은닉 — True이면 이번 렌더 프레임 그리지 않음
        self.render_hidden: bool = False

        # 다음 도로 진입 공간 대기 — True면 inside_box 가속을 억제하고 정지 유지
        self._waiting_for_space: bool = False

        # 교차로 진입 전 사전 확정된 다음 도로 (박스 봉쇄 방지 게이트와 진입 동작 일치용)
        self._committed_next_road = None

        # 전역 교착 탈출용: 연속 정지 시작 시각 (속도>0이면 None)
        self._stopped_since = None
        # 교차로 진입 대기 시작 시각 — _waiting_for_space가 처음 True가 된 시각
        # 속도 진동으로 _stopped_since가 리셋돼도 유지; 다음 도로 진입 성공 시에만 None
        self._wait_since = None
        # 위치 교정 누적 카운터 — 비상 push-back / _resolve_remaining_overlaps / 버스 재통합
        # 샘플 구간 내 교정 발생 여부 추적용 (M5 측정에서 교정 동작 제외)
        self._correction_count: int = 0
        # 버스 정류장 만(bay) 정차 중 — True면 본선 차로를 점유하지 않음(추월 허용)
        self._in_bus_bay: bool = False
        # 최근 방문한 교차로 ID 큐 (A→B→C→A 순환경로 방지용, maxlen=4)
        self._recent_nodes: list = []

        # 확률적 회전 라우팅 (True면 turn_probs 기반 분기, False면 Dijkstra엄수)
        self.use_turn_probs: bool = True

        # 다음 교차로에서의 회전 의도 (도로 진입 시 20/20/60 비율로 배정)
        # 'left' | 'right' | 'straight'
        self.next_turn: str = 'straight'

        # ── 버스 전용 필드 ────────────────────────────
        # route: BusRoute 또는 None (일반차량)
        self.route = None
        # 현재 정차 중인 BusStop (정차 중일 때만 set)
        self.current_stop = None
        # 남은 정차 시간 (초). >0 이면 정류장 정차 중
        self.dwell_remaining: float = 0.0
        # 다음 정류장 road_progress (사전 계산해서 넣어 둠)
        self.next_stop_progress: Optional[float] = None

    def set_path(self, path: List[str]):
        """
        경로 설정

        Args:
            path: 교차로 ID 리스트 [origin, ..., destination]
        """
        self.path = path
        self.path_index = 1 if len(path) > 1 else 0

    def get_next_intersection_id(self) -> Optional[str]:
        """현재 목표 교차로 ID 반환"""
        if self.path and self.path_index < len(self.path):
            return self.path[self.path_index]
        return None

    def calculate_idm_acceleration(self, front_vehicle: Optional['Vehicle'],
                                   front_distance: float) -> float:
        """
        Intelligent Driver Model (IDM) 가속도 계산

        Args:
            front_vehicle: 앞 차량 (없으면 None)
            front_distance: 앞 차량 또는 정지선까지의 거리 (미터)

        Returns:
            가속도 (m/s^2)
        """
        v = self.speed
        v0 = self.desired_speed
        a = self.max_accel
        b = self.comfortable_decel
        delta = self.acceleration_exponent
        s0 = self.safe_distance
        T = self.time_headway

        # 자유 흐름 가속도
        a_free = a * (1 - (v / max(v0, 0.01)) ** delta)

        if front_vehicle is None:
            return max(a_free, -b)

        dv = v - front_vehicle.speed  # 상대 속도 (양수 = 앞 차가 더 느림)
        s_star = s0 + max(0, v * T + (v * dv) / (2 * math.sqrt(a * b)))

        front_distance = max(front_distance, 0.1)
        a_interact = -a * (s_star / front_distance) ** 2

        acc = a_free + a_interact

        return max(acc, -b * 2.0)

    def update(self, dt: float, front_vehicle: Optional['Vehicle'] = None,
               front_distance: float = float('inf')):
        """
        차량 속도 및 통계 업데이트 (위치는 simulator에서 road_progress 기반으로 처리)

        Args:
            dt: 시간 스텝 (초)
            front_vehicle: 앞 차량
            front_distance: 앞 차량까지의 거리 (미터)
        """
        acc = self.calculate_idm_acceleration(front_vehicle, front_distance)
        self.acceleration = acc

        new_speed = max(0.0, min(self.speed + acc * dt, self.max_speed))

        if new_speed < 0.1:
            self.total_time_waiting += dt

        avg_speed = (self.speed + new_speed) / 2.0
        self.total_distance += avg_speed * dt

        self.speed = new_speed

    def get_color_by_speed(self) -> Tuple[int, int, int]:
        """속도에 따라 색상 반환 (녹색=빠름, 빨강=정체)"""
        ratio = min(self.speed / max(self._base_desired_speed, 0.01), 1.0)
        r = int(255 * (1 - ratio))
        g = int(255 * ratio)
        return (r, g, 0)


class _StopLine:
    """신호 정지선을 표현하는 가상 정지 객체 (IDM 계산용)"""
    speed: float = 0.0
    length: float = 0.0


class VehicleGenerator:
    """차량 생성 관리자"""

    def __init__(self, network, base_volume: int = 100,
                 seed: Optional[int] = None):
        """
        차량 생성기 초기화

        Args:
            network: RoadNetwork 객체
            base_volume: 기본 시간당 차량 수
            seed: 난수 시드
        """
        self.network = network
        self.base_volume = base_volume
        self.vehicle_counter = 0
        self.generated_vehicles: List[Vehicle] = []
        self._spawn_accumulator: float = 0.0

        if seed is not None:
            random.seed(seed)

    def get_spawn_rate(self, current_time: float,
                       traffic_pattern: str = 'uniform') -> int:
        """
        현재 시간에 따른 차량 생성 수 계산 (fractional accumulator 방식)

        Args:
            current_time: 현재 시뮬레이션 시간 (초)
            traffic_pattern: 'uniform' | 'rush_hour' | 'random'

        Returns:
            이번 스텝에 생성할 차량 수
        """
        base_rate = self.base_volume * config.SIMULATION_TIME_STEP / 3600.0

        if traffic_pattern == 'rush_hour':
            hour = (current_time / 3600) % 24
            if 8.0 <= hour < 9.0 or 17.0 <= hour < 18.0:
                multiplier = 2.5
            elif 7.5 <= hour < 9.5 or 16.5 <= hour < 18.5:
                multiplier = 1.5
            else:
                multiplier = 0.5
            base_rate *= multiplier
        elif traffic_pattern == 'random':
            base_rate *= random.uniform(0.2, 2.0)

        self._spawn_accumulator += base_rate
        count = int(self._spawn_accumulator)
        self._spawn_accumulator -= count
        return count

    def find_boundary_intersections(self) -> List[str]:
        """
        경계 교차로 탐색: 연결도가 낮은 네트워크 외곽 교차로.
        이 교차로들이 차량의 신규 진입 지점이 된다.

        알고리즘: 진출+진입 도로 수(총 연결도)가 최솟값+2 이하인 교차로를 경계로 정의.
          - 허브 네트워크 (C,N,S,E,W): N,S,E,W 는 연결도=2, C=8 → N,S,E,W 가 경계 ✓
          - 3×3 격자: 모서리=4, 변=6, 중앙=8 → 모서리·변이 경계 ✓
        """
        if not self.network.intersections:
            return []

        total_degrees: Dict[str, int] = {}
        for inter_id in self.network.intersections:
            out = len(self.network.intersections[inter_id].outgoing_roads)
            in_c = sum(1 for r in self.network.roads.values()
                       if r.to_intersection_id == inter_id)
            total_degrees[inter_id] = out + in_c

        min_deg = min(total_degrees.values())
        threshold = min_deg + 2
        boundary = [iid for iid, deg in total_degrees.items() if deg <= threshold]
        return boundary if boundary else list(self.network.intersections.keys())

    def fill_roads(self, density: float = 0.25,
                   current_time: float = 0.0,
                   center_xy: tuple = None,
                   radius_w: float = None) -> List['Vehicle']:
        """
        도로 위 빈 구간에만 차량 추가 배치 (기존 차량 간섭 없음).

        Args:
            density: 각 빈 구간 대비 채울 비율 (0.0~1.0). 0.3 = 빈 공간의 30%.
            current_time: 시뮬레이션 현재 시각 (초)
            center_xy: (x, y) 월드 좌표 중심. 지정 시 반경 내 도로만 배치.
            radius_w: center_xy 기준 최대 반경 (월드 단위). center_xy와 함께 사용.

        Returns:
            추가된 Vehicle 리스트
        """
        new_vehicles: List['Vehicle'] = []
        intersection_ids = list(self.network.intersections.keys())
        if len(intersection_ids) < 2:
            return []

        s0 = config.IDM_SAFE_DISTANCE
        avg_slot_m = config.VEHICLE_LENGTH + s0 * 2.5
        max_veh_len = max(vt['length'] for vt in config.VEHICLE_TYPES.values())

        for road in self.network.roads.values():
            if not road.lanes:
                continue
            road_len_m = road.length / config.WORLD_SCALE
            if road_len_m < 15.0:
                continue

            from_int = self.network.intersections.get(road.from_intersection_id)
            to_int   = self.network.intersections.get(road.to_intersection_id)
            if not from_int or not to_int:
                continue

            # 반경 필터: 지정 시 도로 중심이 반경 밖이면 건너뜀
            if center_xy is not None and radius_w is not None:
                mid_x = (from_int.x + to_int.x) / 2
                mid_y = (from_int.y + to_int.y) / 2
                dx = mid_x - center_xy[0]
                dy = mid_y - center_xy[1]
                if dx * dx + dy * dy > radius_w * radius_w:
                    continue

            road_heading = math.atan2(to_int.y - from_int.y,
                                      to_int.x - from_int.x)
            avail_dest = [iid for iid in intersection_ids
                          if iid not in (road.from_intersection_id,
                                         road.to_intersection_id)]
            if not avail_dest:
                avail_dest = [road.to_intersection_id]

            # 실제 교차로 박스 크기 계산 (from/to 양쪽)
            def _box_edge_m(int_id: int) -> float:
                max_ln = max(
                    (len(r.lanes) for r in self.network.roads.values()
                     if r.from_intersection_id == int_id
                     or r.to_intersection_id == int_id),
                    default=2,
                )
                # 박스 크기: 교차로 폭의 절반 (너무 크면 단거리 도로 전체 건너뜀 방지)
                raw = max_ln * config.LANE_WIDTH / config.WORLD_SCALE * 0.5
                return min(raw, road_len_m * 0.25)

            use_start_m = _box_edge_m(road.from_intersection_id)
            use_end_m   = road_len_m - _box_edge_m(road.to_intersection_id)

            if use_end_m <= use_start_m + max_veh_len:
                continue  # 도로가 너무 짧아 배치 불가

            for lane_idx, lane in enumerate(road.lanes):
                # 이 차선의 이 도로 위 차량들을 progress 오름차순 정렬
                on_road = sorted(
                    [ev for ev in lane.vehicles if ev.current_road is road],
                    key=lambda ev: ev.road_progress
                )

                # 장애물 목록: (rear_m, front_m, speed)
                # 시작 경계: rear=None, front=use_start_m
                # 끝 경계:   rear=use_end_m, front=None
                obstacles: List[Tuple] = [(None, use_start_m, config.IDM_DESIRED_SPEED)]
                for ev in on_road:
                    c_m = ev.road_progress * road_len_m
                    obstacles.append((c_m - ev.length / 2.0,
                                      c_m + ev.length / 2.0,
                                      ev.speed))
                obstacles.append((use_end_m, None, config.IDM_DESIRED_SPEED))

                # 연속 장애물 쌍 사이 빈 구간 탐색
                for i in range(len(obstacles) - 1):
                    _,         prev_front, _            = obstacles[i]
                    curr_rear, _,           ahead_speed = obstacles[i + 1]

                    if prev_front is None or curr_rear is None:
                        continue

                    # safety margin 적용 후 실제 배치 가능 구간
                    gap_start = max(use_start_m, prev_front + s0)
                    gap_end   = min(use_end_m,   curr_rear  - s0)
                    gap_m     = gap_end - gap_start

                    if gap_m < max_veh_len:
                        continue  # 가장 큰 차량(버스)도 배치 불가

                    # density 비율만큼 채울 차량 수
                    n_veh = max(0, int(gap_m * density / avg_slot_m))
                    if n_veh == 0:
                        continue

                    spacing_m = gap_m / (n_veh + 1)
                    # 버스·트럭 배치 시 간격 부족으로 겹침 방지: 최대 차체 길이 기준으로 재조정
                    while n_veh >= 2 and spacing_m < max_veh_len + s0:
                        n_veh -= 1
                        spacing_m = gap_m / (n_veh + 1)
                    if n_veh == 0:
                        continue

                    # 이 차선에 배치 가능한 차종 필터링
                    allowed_vtypes = _vtypes_for_lane(lane.lane_type)
                    # 자동차 전용도로(motorway)에는 버스 배치 금지
                    if getattr(road, 'is_motorway', False):
                        allowed_vtypes = [vt for vt in allowed_vtypes if vt != 'bus'] or ['car']

                    for j in range(n_veh):
                        pos_m = gap_start + (j + 1) * spacing_m
                        prog  = min(0.90, max(0.05, pos_m / road_len_m))

                        spawn_x = from_int.x + (to_int.x - from_int.x) * prog
                        spawn_y = from_int.y + (to_int.y - from_int.y) * prog

                        # 앞 차 속도 이하로 초기화 (IDM이 곧 안정화)
                        max_v  = min(ahead_speed, config.IDM_DESIRED_SPEED)
                        init_v = max(0.0, max_v * random.uniform(0.65, 0.90))

                        vtype = _weighted_vtype(allowed_vtypes)
                        dest  = random.choice(avail_dest)

                        # Dijkstra로 현재 도로 끝 → 목적지 경로 계산
                        # (2-노드 짧은 경로 + use_turn_probs=True 조합은 소규모
                        #  네트워크에서 도로 재방문 → 즉시 제거 폭발을 유발)
                        tail = find_shortest_path(
                            self.network, road.to_intersection_id, dest)
                        if tail and len(tail) >= 2:
                            full_path = [road.from_intersection_id] + tail
                        else:
                            full_path = [road.from_intersection_id,
                                         road.to_intersection_id]

                        v = Vehicle(
                            vehicle_id=f"V_{self.vehicle_counter:05d}",
                            x=spawn_x,
                            y=spawn_y,
                            speed=init_v,
                            vehicle_type=vtype,
                            current_lane=lane,
                            destination=dest,
                            time_created=current_time,
                        )
                        v.set_path(full_path)
                        v.destination    = dest
                        v.path_index     = 1
                        v.use_turn_probs = False  # Dijkstra 경로 엄격히 추종
                        v.current_road   = road
                        v.current_lane   = lane
                        v.road_progress  = prog
                        v.lane_index     = lane_idx
                        v.heading_rad    = road_heading

                        lane.add_vehicle(v)
                        self.vehicle_counter += 1
                        new_vehicles.append(v)
                        self.generated_vehicles.append(v)

        return new_vehicles

    def generate_vehicles(self, count: int,
                          current_time: float,
                          allowed_origins: Optional[List[str]] = None) -> List['Vehicle']:
        """
        차량 생성 (경로 계획 포함).

        Args:
            count: 생성할 차량 수
            current_time: 현재 시뮬레이션 시간 (초)
            allowed_origins: 스폰 가능 교차로 ID 목록. None = 전체.
                             경계 교차로만 지정하면 외부 진입 흐름 재현.

        Returns:
            생성된 Vehicle 객체 리스트
        """
        new_vehicles = []
        intersection_ids = list(self.network.intersections.keys())
        if len(intersection_ids) < 2:
            return []

        origin_pool = allowed_origins if allowed_origins else intersection_ids

        for _ in range(count):
            origin = random.choice(origin_pool)
            destination = random.choice([i for i in intersection_ids if i != origin])

            # Dijkstra로 최단경로 탐색
            path = find_shortest_path(self.network, origin, destination)
            if len(path) < 2:
                continue

            # 첫 번째 도로 확인
            first_road = self.network.get_road(path[0], path[1])
            if not first_road or not first_road.lanes:
                continue

            # 차종 먼저 결정 (비율 기반) → 해당 차종이 들어갈 수 있는 차선 선택
            _vtype_pool = list(config.VEHICLE_TYPES.keys())
            # 자동차 전용도로(motorway) 진입구엔 버스 스폰 금지
            if getattr(first_road, 'is_motorway', False):
                _vtype_pool = [vt for vt in _vtype_pool if vt != 'bus'] or ['car']
            spawn_vtype = _weighted_vtype(_vtype_pool)
            allowed_lane_types = config.VEHICLE_TYPES[spawn_vtype].get(
                'allowed_lane_types', ['general', 'mixed'])

            # 허용 차선 목록 수집 후 차량 수 적은 순으로 배정 (차선 편중 방지)
            _cand_lanes = [lane for lane in first_road.lanes
                           if len(lane.vehicles) < lane.capacity
                           and lane.lane_type in allowed_lane_types]
            if not _cand_lanes:
                # 차종에 맞는 차선 없음 → 버스 전용차선 제외하고 일반차 폴백
                spawn_vtype = 'car'
                _cand_lanes = [lane for lane in first_road.lanes
                               if len(lane.vehicles) < lane.capacity
                               and lane.lane_type != 'bus']
            if not _cand_lanes:
                continue  # 차선이 가득 참
            target_lane = min(_cand_lanes, key=lambda l: len(l.vehicles))

            # 스폰 위치: 교차로 박스 밖 보장 (교차로 위 스폰 방지)
            _road_len_m = first_road.length / config.WORLD_SCALE
            _veh_len = config.VEHICLE_TYPES[spawn_vtype]['length']
            _max_veh_len = max(vt['length'] for vt in config.VEHICLE_TYPES.values())
            # 해당 교차로에 연결된 최대 차선 수 → 실제 박스 크기 계산
            _from_int_id = first_road.from_intersection_id
            _max_int_lanes = max(
                (len(r.lanes) for r in self.network.roads.values()
                 if r.from_intersection_id == _from_int_id
                 or r.to_intersection_id == _from_int_id),
                default=2
            )
            _raw_box_m = _max_int_lanes * config.LANE_WIDTH / config.WORLD_SCALE
            _box_edge_m = min(_raw_box_m, _road_len_m * 0.5)
            # 차체 전단이 박스 밖에 위치하도록 최소 progress 계산
            _min_spawn_prog = (_box_edge_m + _veh_len * 0.5) / max(_road_len_m, 1.0)
            if _min_spawn_prog >= 0.85:
                continue  # 도로가 너무 짧아 박스 밖 스폰 불가
            spawn_progress = _min_spawn_prog
            # 간격 기준: 이 차량 길이 + 안전거리
            _spawn_min_gap = config.IDM_SAFE_DISTANCE + _veh_len
            if any(
                abs(ev.road_progress - spawn_progress) * _road_len_m
                < _spawn_min_gap
                for ev in target_lane.vehicles
                if ev.current_road is first_road
            ):
                continue  # 스폰 지점 인접 차량 있음

            _fi = self.network.intersections.get(first_road.from_intersection_id)
            _ti = self.network.intersections.get(first_road.to_intersection_id)
            spawn_x = _fi.x + (_ti.x - _fi.x) * spawn_progress if (_fi and _ti) else self.network.intersections[origin].x
            spawn_y = _fi.y + (_ti.y - _fi.y) * spawn_progress if (_fi and _ti) else self.network.intersections[origin].y

            vehicle = Vehicle(
                vehicle_id=f"V_{self.vehicle_counter:05d}",
                x=spawn_x,
                y=spawn_y,
                speed=0.0,
                vehicle_type=spawn_vtype,
                current_lane=target_lane,
                destination=destination,
                time_created=current_time
            )
            vehicle.set_path(path)
            vehicle.current_road = first_road
            vehicle.road_progress = spawn_progress
            vehicle.lane_index = first_road.lanes.index(target_lane)

            if _fi and _ti:
                vehicle.heading_rad = math.atan2(_ti.y - _fi.y, _ti.x - _fi.x)

            target_lane.add_vehicle(vehicle)

            self.vehicle_counter += 1
            new_vehicles.append(vehicle)
            self.generated_vehicles.append(vehicle)

        return new_vehicles


def _weighted_vtype(allowed: list) -> str:
    """config.VEHICLE_TYPE_WEIGHTS 기준으로 가중 랜덤 차종 선택."""
    weights = config.VEHICLE_TYPE_WEIGHTS
    pool = [(vt, weights.get(vt, 1.0)) for vt in allowed if vt in weights]
    if not pool:
        return allowed[0] if allowed else 'car'
    total = sum(w for _, w in pool)
    r = random.random() * total
    cum = 0.0
    for vt, w in pool:
        cum += w
        if r <= cum:
            return vt
    return pool[-1][0]


def _vtypes_for_lane(lane_type: str) -> list:
    """차선 타입에 따라 배치 가능한 차종 목록 반환."""
    result = []
    for vt, info in config.VEHICLE_TYPES.items():
        if lane_type in info.get('allowed_lane_types', ['general', 'mixed']):
            result.append(vt)
    return result if result else list(config.VEHICLE_TYPES.keys())


def find_shortest_path(network, origin: str, destination: str) -> List[str]:
    """
    Dijkstra 알고리즘으로 최단경로 탐색

    Args:
        network: RoadNetwork 객체
        origin: 출발지 교차로 ID
        destination: 목적지 교차로 ID

    Returns:
        교차로 ID 리스트 (경로 없으면 빈 리스트)
    """
    if (origin not in network.intersections or
            destination not in network.intersections):
        return []

    distances = {int_id: float('inf') for int_id in network.intersections}
    distances[origin] = 0
    previous = {int_id: None for int_id in network.intersections}
    pq = [(0.0, origin)]
    visited = set()

    while pq:
        current_dist, current_id = heapq.heappop(pq)
        if current_id in visited:
            continue
        visited.add(current_id)

        if current_id == destination:
            break

        for road in network.intersections[current_id].outgoing_roads.values():
            neighbor = road.to_intersection_id
            if neighbor in visited:
                continue
            new_dist = current_dist + road.length
            if new_dist < distances[neighbor]:
                distances[neighbor] = new_dist
                previous[neighbor] = current_id
                heapq.heappush(pq, (new_dist, neighbor))

    # 경로 복원
    if distances[destination] == float('inf'):
        return []

    path = []
    node = destination
    while node is not None:
        path.append(node)
        node = previous[node]
    return path[::-1]
