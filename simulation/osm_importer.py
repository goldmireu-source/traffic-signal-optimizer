"""
OpenStreetMap → RoadNetwork 변환기
실제 도로 데이터를 시뮬레이터에 임포트합니다.

사용:
    from simulation.osm_importer import load_osm_preset, PRESETS
    network = load_osm_preset('강남역')
"""

import math
from typing import Tuple, Dict, Optional
from simulation.road_network import RoadNetwork
from simulation.bus_system import BusStop, lane_type_from_osm_tags

# ── 상습 정체구간 프리셋 (위도, 경도, 반경m) ─────────────────────────────────
PRESETS: Dict[str, Tuple[float, float, int]] = {
    '강남역':       (37.4979, 127.0276, 1000),
    '올림픽대로':   (37.5217, 126.9745, 700),
    '판교분기점':   (37.3948, 127.1112, 650),
    '홍대입구':     (37.5576, 126.9236, 480),
    '여의도환승':   (37.5219, 126.9245, 550),
    '한남대교북단': (37.5347, 126.9978, 600),
    '사당역':       (37.4762, 126.9816, 450),
}

PRESET_KEYS = list(PRESETS.keys())   # 순서 보장

# ── 월드 좌표 스케일 ──────────────────────────────────────────────────────────
METERS_TO_WORLD = 3.0   # 1 미터 = 3 world units  (LANE_WIDTH=20 기준)

# ── OSM highway 태그 → 기본값 ─────────────────────────────────────────────────
_HIGHWAY_LANES: Dict[str, int] = {
    'motorway': 4, 'motorway_link': 2,
    'trunk': 3,    'trunk_link': 2,
    'primary': 3,  'primary_link': 2,
    'secondary': 2,'secondary_link': 1,
    'tertiary': 2, 'tertiary_link': 1,
    'residential': 1, 'living_street': 1,
    'unclassified': 1, 'service': 1,
}

_HIGHWAY_SPEED: Dict[str, float] = {
    'motorway': 100.0, 'motorway_link': 80.0,
    'trunk': 80.0,     'trunk_link': 60.0,
    'primary': 60.0,   'primary_link': 50.0,
    'secondary': 50.0, 'secondary_link': 40.0,
    'tertiary': 40.0,  'tertiary_link': 30.0,
    'residential': 30.0, 'living_street': 20.0,
    'unclassified': 30.0, 'service': 20.0,
}


# ── 내부 헬퍼 ────────────────────────────────────────────────────────────────

def _first(val):
    """리스트면 첫 원소, 아니면 그대로."""
    return val[0] if isinstance(val, list) else val


def _default_lanes(highway: str) -> int:
    return _HIGHWAY_LANES.get(_first(highway) or '', 2)


def _default_speed(highway: str) -> float:
    return _HIGHWAY_SPEED.get(_first(highway) or '', 40.0)


def _parse_lanes(val, highway: str = '') -> int:
    if val is None:
        return _default_lanes(highway)
    try:
        return max(1, min(int(float(str(_first(val)))), 6))
    except (ValueError, TypeError):
        return _default_lanes(highway)


def _parse_speed(val, highway: str = '') -> float:
    if val is None:
        return _default_speed(highway)
    try:
        s = str(_first(val)).lower()
        s = s.replace('km/h', '').replace('mph', '').replace('kph', '').strip()
        spd = float(s)
        if 'mph' in str(_first(val)).lower():
            spd *= 1.609
        return max(10.0, min(spd, 130.0))
    except (ValueError, TypeError):
        return _default_speed(highway)


def _parse_level(data: dict, hw: str) -> int:
    """bridge/tunnel/layer 태그로 도로 레벨(고가/지면/지하) 결정.
    highway 타입만으로는 결정하지 않음 — trunk도 지상에 있을 수 있음."""
    bridge = str(_first(data.get('bridge', ''))).lower()
    if bridge in ('yes', '1', 'true', 'viaduct', 'aqueduct'):
        return 1
    tunnel = str(_first(data.get('tunnel', ''))).lower()
    if tunnel in ('yes', '1', 'true', 'building_passage', 'avalanche_protector'):
        return -1
    # OSM layer 태그: layer=1+ 고가, layer=-1 이하 지하
    try:
        layer = int(str(_first(data.get('layer', '0')) or '0'))
        if layer > 0:
            return 1
        if layer < 0:
            return -1
    except (ValueError, TypeError):
        pass
    return 0


def _is_motorway_only(hw: str) -> bool:
    """자동차 전용도로 여부 — 버스·보행자 진입 불가."""
    return hw in ('motorway', 'motorway_link')


def _auto_direction(x1: float, y1: float, x2: float, y2: float) -> str:
    dx, dy = x2 - x1, y2 - y1
    if abs(dx) >= abs(dy):
        return 'E' if dx >= 0 else 'W'
    return 'S' if dy >= 0 else 'N'


def latlon_to_world(lat: float, lon: float,
                    lat0: float, lon0: float) -> Tuple[float, float]:
    """위경도 → 시뮬레이터 월드 좌표 (등장방형 투영)"""
    x_m = (lon - lon0) * 111_320.0 * math.cos(math.radians(lat0))
    y_m = -(lat - lat0) * 111_320.0          # 화면 y축 반전
    return x_m * METERS_TO_WORLD, y_m * METERS_TO_WORLD


# ── 공개 API ─────────────────────────────────────────────────────────────────

_DISPLAY_RADIUS: Dict[str, int] = {
    '강남역': 550,  # 1000m 시뮬레이션 / 550m 카메라 뷰
}

def load_osm_preset(name: str) -> RoadNetwork:
    """프리셋 이름으로 OSM 네트워크 다운로드 후 변환."""
    if name not in PRESETS:
        keys = list(PRESETS.keys())
        raise ValueError(f"알 수 없는 프리셋 '{name}'. 가능: {keys}")
    lat, lon, dist = PRESETS[name]
    network = load_osm_network(lat, lon, dist, label=name)
    display_r = _DISPLAY_RADIUS.get(name, dist)
    network.metadata['display_radius_m'] = display_r
    return network


def load_osm_network(lat: float, lon: float,
                     dist: int = 500,
                     label: str = '') -> RoadNetwork:
    """지정 위치에서 OSM 도로망 다운로드 → RoadNetwork 변환."""
    try:
        import osmnx as ox
    except ImportError:
        raise ImportError("osmnx 미설치: pip install osmnx")

    tag = label or f'({lat:.4f},{lon:.4f})'
    print(f"  [{tag}] OSM 다운로드 중... 반경 {dist}m")

    G = ox.graph_from_point(
        (lat, lon),
        dist=dist,
        network_type='drive',
        simplify=True,
        retain_all=False,
    )

    # 버스 정류장 배치 비활성화 — 마커가 혼란 유발, 정차 위치 오류 원천 제거
    bus_stops_raw = []

    print(f"  노드 {len(G.nodes)}개, 엣지 {len(G.edges)}개")
    network = _graph_to_network(G, lat, lon, label=tag,
                                bus_stops_raw=bus_stops_raw)
    return network


def _fetch_bus_stops(lat: float, lon: float, dist: int) -> list:
    """OSM에서 highway=bus_stop 노드 목록 반환."""
    try:
        import osmnx as ox
        tags = {'highway': 'bus_stop'}
        gdf = ox.features_from_point((lat, lon), tags=tags, dist=dist)
        return gdf.to_dict('records') if len(gdf) else []
    except Exception:
        return []


def _apply_lane_types(lanes: list, road_lt: str) -> None:
    """
    도로 차선들에 lane_type 적용.
    busway=lane 태그('bus')가 있을 때 모든 차선을 버스 전용으로 만드는 대신,
    다차선 도로에서는 첫 번째 차선만 버스 전용으로 지정 (서울 중앙버스전용차로 형태).
    단일차선 도로는 그대로 버스 전용.
    """
    if road_lt == 'bus' and len(lanes) > 1:
        for i, lane in enumerate(lanes):
            lane.lane_type = 'bus' if i == 0 else 'general'
    else:
        for lane in lanes:
            lane.lane_type = road_lt


def _graph_to_network(G, lat0: float, lon0: float,
                      label: str = '',
                      bus_stops_raw: list = None) -> RoadNetwork:
    """osmnx DiGraph → RoadNetwork 변환."""
    network = RoadNetwork()

    # ── 노드 → 교차로 ────────────────────────────────────────────────
    for node_id, data in G.nodes(data=True):
        x, y = latlon_to_world(data['y'], data['x'], lat0, lon0)
        network.add_intersection(str(node_id), x, y)

    # ── 엣지 → 도로 ──────────────────────────────────────────────────
    added: set = set()
    for u, v, data in G.edges(data=True):
        fid, tid = str(u), str(v)
        if fid == tid:
            continue
        if fid not in network.intersections or tid not in network.intersections:
            continue

        hw  = _first(data.get('highway', 'residential')) or 'residential'
        lns = _parse_lanes(data.get('lanes'), hw)
        spd = _parse_speed(data.get('maxspeed'), hw)
        lv  = _parse_level(data, hw)
        lt  = lane_type_from_osm_tags(data)   # 'bus' | 'mixed' | 'general'
        is_mw = _is_motorway_only(hw)          # 자동차 전용 여부

        fi = network.intersections[fid]
        ti = network.intersections[tid]
        fwd_dir = _auto_direction(fi.x, fi.y, ti.x, ti.y)
        rev_dir = _auto_direction(ti.x, ti.y, fi.x, fi.y)

        fwd_id = f"{fid}_{tid}"
        if fwd_id not in added:
            try:
                r = network.add_road(fid, tid, num_lanes=lns,
                                     speed_limit=spd, direction=fwd_dir)
                r.level = lv
                r.is_motorway = is_mw  # 자동차 전용도로 플래그
                _apply_lane_types(r.lanes, lt)
                added.add(fwd_id)
            except Exception:
                pass

        oneway = data.get('oneway', False)
        if not oneway:
            rev_id = f"{tid}_{fid}"
            if rev_id not in added:
                try:
                    r = network.add_road(tid, fid, num_lanes=lns,
                                         speed_limit=spd, direction=rev_dir)
                    r.level = lv
                    r.is_motorway = is_mw
                    _apply_lane_types(r.lanes, lt)
                    added.add(rev_id)
                except Exception:
                    pass

    # ── 고립 교차로 제거 ─────────────────────────────────────────────
    connected = set()
    for road in network.roads.values():
        connected.add(road.from_intersection_id)
        connected.add(road.to_intersection_id)
    for iid in [k for k in network.intersections if k not in connected]:
        del network.intersections[iid]

    # ── 버스 정류장 → 가장 가까운 도로 차선에 연결 ──────────────────
    if bus_stops_raw:
        _attach_bus_stops(network, bus_stops_raw, lat0, lon0)

    name_str = label or f'{lat0:.4f},{lon0:.4f}'
    n_bus_stops = sum(len(l.bus_stops)
                      for r in network.roads.values() for l in r.lanes)
    n_bus_lanes = sum(1 for r in network.roads.values()
                      for l in r.lanes if l.lane_type == 'bus')
    network.metadata = {
        'name': f'osm_{name_str}',
        'description': (f'실제 도로망 — {name_str}  '
                        f'({len(network.intersections)}교차로 '
                        f'{len(network.roads)}도로)'),
        'bus_stops': n_bus_stops,
        'bus_lanes': n_bus_lanes,
    }
    print(f"  변환 완료 → {len(network.intersections)}교차로 "
          f"{len(network.roads)}도로  "
          f"버스전용차선 {n_bus_lanes}개  정류장 {n_bus_stops}개")
    return network


def _attach_bus_stops(network: RoadNetwork, stops_raw: list,
                      lat0: float, lon0: float):
    """버스 정류장 POI를 가장 가까운 도로 차선에 등록."""
    road_list = list(network.roads.values())
    stop_counter = 0

    # 고가/지하 도로 중점 목록 사전 계산 (근접 필터용)
    elevated_midpoints: list = []
    for road in road_list:
        if getattr(road, 'level', 0) == 0:
            continue
        fi = network.intersections.get(road.from_intersection_id)
        ti = network.intersections.get(road.to_intersection_id)
        if fi and ti:
            elevated_midpoints.append(((fi.x + ti.x) / 2, (fi.y + ti.y) / 2))

    # 고가/지하 근접 판정 기준 (150 world units ≈ 50m)
    ELEV_EXCLUSION_R2 = 150 ** 2

    for raw in stops_raw:
        try:
            geom = raw.get('geometry')
            if geom is None:
                continue
            s_lat = geom.y if hasattr(geom, 'y') else raw.get('lat')
            s_lon = geom.x if hasattr(geom, 'x') else raw.get('lon')
            if s_lat is None or s_lon is None:
                continue
            sx, sy = latlon_to_world(s_lat, s_lon, lat0, lon0)
        except Exception:
            continue

        # 고가/지하 도로 50m 이내 버스 정류장 제외 — 2D 겹침 혼란 방지
        too_close_to_elevated = any(
            (sx - ex) ** 2 + (sy - ey) ** 2 < ELEV_EXCLUSION_R2
            for ex, ey in elevated_midpoints
        )
        if too_close_to_elevated:
            continue

        # 가장 가까운 지상 도로 탐색 (level=0만 허용)
        best_road = None
        best_dist = float('inf')
        for road in road_list:
            if getattr(road, 'level', 0) != 0:
                continue
            fi = network.intersections.get(road.from_intersection_id)
            ti = network.intersections.get(road.to_intersection_id)
            if fi is None or ti is None:
                continue
            mx, my = (fi.x + ti.x) / 2, (fi.y + ti.y) / 2
            d = math.hypot(sx - mx, sy - my)
            if d < best_dist:
                best_dist = d
                best_road = road

        # 200m 이내 도로만 연결 (600 world units)
        if best_road is None or best_dist > 600:
            continue

        fi = network.intersections[best_road.from_intersection_id]
        ti = network.intersections[best_road.to_intersection_id]
        road_len = math.hypot(ti.x - fi.x, ti.y - fi.y)
        road_len_m = road_len / METERS_TO_WORLD
        if road_len < 1:
            continue
        # 30m 미만 짧은 도로엔 정류장 배치 금지 (교차로 박스가 도로 대부분 차지)
        if road_len_m < 30.0:
            continue

        # 정류장 progress 계산 (도로 위 투영)
        dx, dy = ti.x - fi.x, ti.y - fi.y
        t = ((sx - fi.x) * dx + (sy - fi.y) * dy) / (road_len ** 2)
        # 교차로 박스(양끝 20%) 제외 — 교차로 위 정차 방지
        progress = max(0.20, min(0.80, t))

        stop_id = f"BS_{stop_counter:04d}"
        name = raw.get('name') or raw.get('ref') or stop_id
        stop_counter += 1

        # 버스 전용 차선이 있으면 우선 배정, 없으면 첫 차선
        target_lane = best_road.lanes[0]
        for lane in best_road.lanes:
            if lane.lane_type in ('bus', 'mixed'):
                target_lane = lane
                break

        bus_stop = BusStop(
            stop_id=stop_id,
            name=str(name),
            x=sx, y=sy,
            road_id=best_road.road_id,
            lane_id=target_lane.lane_id,
            progress=progress,
        )
        target_lane.bus_stops.append(bus_stop)
