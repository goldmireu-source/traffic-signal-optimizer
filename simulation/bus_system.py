"""
버스 시스템 — 정류장, 노선, 배차 관리
Seoul-style Bus Rapid Transit: dedicated lanes, timetabled dispatch, dwell time
"""

from __future__ import annotations
import random
import math
from dataclasses import dataclass, field
from typing import List, Optional, Dict, TYPE_CHECKING

import config

if TYPE_CHECKING:
    from simulation.vehicle import Vehicle
    from simulation.road_network import Lane


# ──────────────────────────────────────────────
# BusStop
# ──────────────────────────────────────────────

@dataclass
class BusStop:
    """버스 정류장"""
    stop_id: str
    name: str
    x: float           # world units
    y: float
    road_id: str       # 소속 도로
    lane_id: str       # 소속 차선
    progress: float    # 도로 위 위치 (0.0~1.0)

    # 서비스 중인 노선 ID 목록
    route_ids: List[str] = field(default_factory=list)

    # 현재 정차 중인 버스 (최대 1대 — 단순 모델)
    waiting_bus: Optional["Vehicle"] = field(default=None, repr=False)

    def is_occupied(self) -> bool:
        return self.waiting_bus is not None

    def bus_arrives(self, bus: "Vehicle") -> float:
        """버스 도착 처리. 정차 시간(초) 반환."""
        self.waiting_bus = bus
        dwell = random.gauss(config.BUS_DWELL_TIME_MEAN, config.BUS_DWELL_TIME_STD)
        return max(5.0, dwell)

    def bus_departs(self):
        self.waiting_bus = None


# ──────────────────────────────────────────────
# BusRoute
# ──────────────────────────────────────────────

@dataclass
class BusRoute:
    """버스 노선"""
    route_id: str
    name: str
    route_type: str = 'trunk'   # 'trunk' | 'branch' | 'express' | 'village'

    # 정류장 순서 (BusStop 객체)
    stops: List[BusStop] = field(default_factory=list)

    # 노선이 운행하는 도로 ID 순서
    road_ids: List[str] = field(default_factory=list)

    @property
    def headway(self) -> float:
        """배차 간격 (초)"""
        return config.BUS_HEADWAY.get(self.route_type, 600)

    def get_next_stop(self, stop_id: str) -> Optional[BusStop]:
        """현재 정류장의 다음 정류장 반환"""
        for i, s in enumerate(self.stops):
            if s.stop_id == stop_id and i + 1 < len(self.stops):
                return self.stops[i + 1]
        return None

    def get_stop_at_road(self, road_id: str) -> Optional[BusStop]:
        """해당 도로 위의 정류장 반환 (없으면 None)"""
        for s in self.stops:
            if s.road_id == road_id:
                return s
        return None


# ──────────────────────────────────────────────
# BusDispatcher
# ──────────────────────────────────────────────

class BusDispatcher:
    """
    노선별 배차 간격을 관리하고 버스 차량 생성을 트리거.

    사용법:
        dispatcher = BusDispatcher(network)
        dispatcher.add_route(route)
        ...
        # 매 스텝마다:
        new_vehicles = dispatcher.tick(dt, spawn_callback)
    """

    def __init__(self, network=None):
        self._routes: Dict[str, BusRoute] = {}
        self._next_dispatch: Dict[str, float] = {}  # route_id → 다음 출발 시각(시뮬 초)
        self._elapsed: float = 0.0
        self.network = network  # RoadNetwork (나중에 주입 가능)

    def add_route(self, route: BusRoute):
        self._routes[route.route_id] = route
        # 최초 출발은 0~headway 사이 무작위 오프셋 (일제 출발 방지)
        offset = random.uniform(0, route.headway)
        self._next_dispatch[route.route_id] = offset

    def tick(self, dt: float, spawn_callback) -> List[str]:
        """
        dt: 이번 스텝의 시간(초)
        spawn_callback(route): 버스 차량을 생성·등록하는 외부 함수.
                               Vehicle 객체 또는 None 반환.
        returns: 이번 스텝에 출발한 노선 ID 목록
        """
        self._elapsed += dt
        dispatched = []

        for route_id, route in self._routes.items():
            if self._elapsed >= self._next_dispatch[route_id]:
                vehicle = spawn_callback(route)
                if vehicle is not None:
                    dispatched.append(route_id)
                # 다음 배차 예약 (출발 여부와 무관하게 headway 간격 유지)
                self._next_dispatch[route_id] += route.headway

        return dispatched

    # ── 정류장 감지·정차 처리 ──────────────────

    def check_bus_stop(self, bus: "Vehicle", road_id: str, progress: float) -> Optional[BusStop]:
        """
        버스가 정류장 근처에 도달했는지 확인.
        해당되는 정류장 반환, 없으면 None.
        """
        if not hasattr(bus, 'route') or bus.route is None:
            return None
        stop = bus.route.get_stop_at_road(road_id)
        if stop is None:
            return None
        dist_m = abs(progress - stop.progress) * (bus.current_road.length / config.WORLD_SCALE)
        if dist_m < 5.0 and not stop.is_occupied():
            return stop
        return None


# ──────────────────────────────────────────────
# 헬퍼 — OSM 태그 → 차선 타입 판별
# ──────────────────────────────────────────────

def lane_type_from_osm_tags(tags: dict) -> str:
    """
    OSM 태그 딕셔너리에서 차선 타입 문자열 반환.
    'bus' | 'mixed' | 'general'
    """
    # 중앙 버스전용차로: busway=lane / busway:right / busway:left / bus:lanes 등
    busway = tags.get('busway', '') or tags.get('busway:right', '') or tags.get('busway:left', '')
    if busway in ('lane', 'opposite_lane', 'yes'):
        return 'bus'

    # highway=busway (전용 버스도로)
    if tags.get('highway') == 'busway':
        return 'bus'

    # bus_lane 태그 (비표준이지만 서울 데이터에서 자주 등장)
    if tags.get('bus_lane') in ('yes', 'designated'):
        return 'bus'

    # access=bus 계열
    if tags.get('access') == 'bus':
        return 'bus'

    # 버스 허용 도로 (일반 차량도 가능)
    if tags.get('psv') in ('yes', 'designated'):
        return 'mixed'

    return 'general'
