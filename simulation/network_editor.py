import math
import random
from typing import Optional, List, Tuple, Dict
import config
from simulation.road_network import RoadNetwork, Road, Lane, Intersection
from simulation.traffic_light import TrafficLight, SignalController, TrafficLightPhase, SignalColor

class NetworkEditor:
    """Handles runtime modifications to the road network and simulator."""

    _next_intersection_idx = 0

    def __init__(self, network: RoadNetwork, simulator):
        self.network = network
        self.simulator = simulator

    # ── Intersection ──────────────────────────────────────────────────────────
    def add_intersection(self, x: float, y: float,
                         intersection_type: str = '4way') -> str:
        """Add intersection at world coords, wire up a signal controller. Returns new ID."""
        NetworkEditor._next_intersection_idx += 1
        int_id = f"I_new_{NetworkEditor._next_intersection_idx}"
        self.network.add_intersection(int_id, x, y, intersection_type)

        # Create signal controller for the new intersection
        tl = TrafficLight(f"TL_{int_id}", int_id, [])
        ctrl = SignalController(int_id, [tl])
        self.simulator.signal_controllers[int_id] = ctrl
        return int_id

    def remove_intersection(self, int_id: str) -> bool:
        """Remove intersection and all connected roads."""
        if int_id not in self.network.intersections:
            return False
        # Remove connected roads first
        to_remove = [rid for rid, road in self.network.roads.items()
                     if road.from_intersection_id == int_id
                     or road.to_intersection_id == int_id]
        for rid in to_remove:
            self.remove_road(rid)
        del self.network.intersections[int_id]
        self.simulator.signal_controllers.pop(int_id, None)
        return True

    # ── Road ──────────────────────────────────────────────────────────────────
    def add_road_between(self, from_id: str, to_id: str,
                          num_lanes: int = 2, speed_limit: float = 50.0,
                          bidirectional: bool = True) -> List[str]:
        """Add road(s) between two existing intersections. Returns list of created road IDs."""
        if from_id not in self.network.intersections or to_id not in self.network.intersections:
            return []
        created = []
        fwd_dir = self._auto_direction(from_id, to_id)
        rev_dir = self._auto_direction(to_id, from_id)
        fwd_id = f"{from_id}_{to_id}"
        if fwd_id not in self.network.roads:
            self.network.add_road(from_id, to_id, num_lanes, speed_limit, fwd_dir)
            created.append(fwd_id)
        if bidirectional:
            rev_id = f"{to_id}_{from_id}"
            if rev_id not in self.network.roads:
                self.network.add_road(to_id, from_id, num_lanes, speed_limit, rev_dir)
                created.append(rev_id)
        # Re-init signal controllers to include new directions
        for int_id in [from_id, to_id]:
            self._refresh_signal_controller(int_id)
        return created

    def add_lane_to_road(self, road_id: str) -> bool:
        """도로에 차선 1개 추가. 양방향 도로이면 역방향도 동일하게 추가."""
        road = self.network.roads.get(road_id)
        if road is None:
            return False
        idx = len(road.lanes)
        road.lanes.append(Lane(lane_id=f"{road_id}_L{idx}", road_id=road_id))

        # 역방향 도로에도 동일하게 적용 (양방향 일관성)
        rev_id = f"{road.to_intersection_id}_{road.from_intersection_id}"
        rev = self.network.roads.get(rev_id)
        if rev and len(rev.lanes) < len(road.lanes):
            ridx = len(rev.lanes)
            rev.lanes.append(Lane(lane_id=f"{rev_id}_L{ridx}", road_id=rev_id))
        return True

    def remove_road(self, road_id: str) -> bool:
        """Remove road from network and clear vehicles on it."""
        road = self.network.roads.get(road_id)
        if road is None:
            return False
        # Clear vehicles on this road
        for lane in road.lanes:
            for v in list(lane.vehicles):
                if v in self.simulator.all_vehicles:
                    self.simulator.all_vehicles.remove(v)
            lane.vehicles.clear()
        # Unregister from intersections
        fi = self.network.intersections.get(road.from_intersection_id)
        ti = self.network.intersections.get(road.to_intersection_id)
        if fi:
            fi.outgoing_roads.pop(road.direction, None)
        if ti:
            ti.incoming_roads.pop(road.direction, None)
        del self.network.roads[road_id]
        return True

    # ── Vehicle ───────────────────────────────────────────────────────────────
    def spawn_vehicle(self, origin_id: str, destination_id: str):
        """Spawn a single vehicle: 교차로 직후 도로 위에 배치 (겹침 방지 포함)."""
        from simulation.vehicle import Vehicle, find_shortest_path
        if origin_id == destination_id:
            return None
        path = find_shortest_path(self.network, origin_id, destination_id)
        if not path or len(path) < 2:
            return None
        first_road = self.network.get_road(path[0], path[1])
        if first_road is None or not first_road.lanes:
            return None

        # 스폰 위치: 교차로 박스 직후 (box_r × 1.5)
        box_r_wu = 2 * config.LANE_WIDTH
        spawn_progress = min(0.15, (box_r_wu * 1.5) / max(first_road.length, 1.0))

        # 여유 있는 차선 선택 + 스폰 지점 간격 체크
        spawn_min_gap = config.IDM_SAFE_DISTANCE + config.VEHICLE_LENGTH
        lane = None
        for candidate in first_road.lanes:
            blocked = any(
                abs(ev.road_progress - spawn_progress) * first_road.length / config.WORLD_SCALE
                < spawn_min_gap
                for ev in candidate.vehicles
                if ev.current_road is first_road
            )
            if not blocked:
                lane = candidate
                break
        if lane is None:
            return None  # 모든 차선 스폰 지점 막힘

        _fi = self.network.intersections.get(first_road.from_intersection_id)
        _ti = self.network.intersections.get(first_road.to_intersection_id)
        spawn_x = (_fi.x + (_ti.x - _fi.x) * spawn_progress
                   if (_fi and _ti) else self.network.intersections[origin_id].x)
        spawn_y = (_fi.y + (_ti.y - _fi.y) * spawn_progress
                   if (_fi and _ti) else self.network.intersections[origin_id].y)

        vtype = random.choice(list(config.VEHICLE_TYPES.keys()))
        v = Vehicle(
            vehicle_id=f"manual_{id(lane)}_{self.simulator.current_step}",
            x=spawn_x,
            y=spawn_y,
            speed=0.0,
            vehicle_type=vtype,
            current_lane=lane,
            destination=destination_id,
            time_created=self.simulator.current_time,
        )
        v.set_path(path)
        v.current_road    = first_road
        v.current_lane    = lane
        v.road_progress   = spawn_progress
        v.lane_index      = first_road.lanes.index(lane)
        if _fi and _ti:
            v.heading_rad = math.atan2(_ti.y - _fi.y, _ti.x - _fi.x)
        lane.add_vehicle(v)
        self.simulator.all_vehicles.append(v)
        return v

    def spawn_burst(self, origin_id: str, count: int = 10):
        """origin 교차로에서 count대 차량 스폰 (무작위 목적지)."""
        destinations = [iid for iid in self.network.intersections if iid != origin_id]
        if not destinations:
            return 0
        spawned = 0
        for _ in range(count):
            dest = random.choice(destinations)
            if self.spawn_vehicle(origin_id, dest):
                spawned += 1
        return spawned

    def fill_roads(self, density: float = 0.30) -> int:
        """도로 위 빈 구간에만 차량 추가 배치. 반환값: 생성된 차량 수."""
        gen = self.simulator.vehicle_generator
        if gen is None:
            return 0
        vehicles = gen.fill_roads(density=density,
                                  current_time=self.simulator.current_time)
        self.simulator.all_vehicles.extend(vehicles)
        return len(vehicles)

    def set_road_level(self, road_id: str, level: int) -> bool:
        """도로 레벨 변경: 0=지면, 1=고가, -1=지하차도. 양방향 동시 적용."""
        road = self.network.roads.get(road_id)
        if road is None:
            return False
        new_level = max(-1, min(1, level))
        road.level = new_level
        # 역방향 도로도 같은 레벨로
        rev_id = f"{road.to_intersection_id}_{road.from_intersection_id}"
        rev = self.network.roads.get(rev_id)
        if rev:
            rev.level = new_level
        return True

    # ── Signal timing ─────────────────────────────────────────────────────────
    def set_signal_timing(self, int_id: str, phase_idx: int,
                           duration: float) -> bool:
        """Set duration of a signal phase. duration must be between MIN and MAX green."""
        duration = max(config.MINIMUM_GREEN_TIME,
                       min(duration, config.MAXIMUM_GREEN_TIME))
        ctrl = self.simulator.signal_controllers.get(int_id)
        if ctrl is None or not ctrl.traffic_lights:
            return False
        tl = ctrl.traffic_lights[0]
        if phase_idx >= len(tl.phases):
            return False
        tl.phases[phase_idx].duration = duration
        return True

    def get_signal_state(self, int_id: str) -> Optional[Dict]:
        """Return current signal timing info for UI display."""
        ctrl = self.simulator.signal_controllers.get(int_id)
        if ctrl is None or not ctrl.traffic_lights:
            return None
        tl = ctrl.traffic_lights[0]
        return {
            'current_phase': tl.current_phase_index,
            'time_in_phase': round(tl.time_in_current_phase, 1),
            'phases': [
                {
                    'idx': i,
                    'green_dirs': p.green_directions,
                    'duration': round(p.duration, 1),
                }
                for i, p in enumerate(tl.phases)
            ]
        }

    # ── Spatial queries ───────────────────────────────────────────────────────
    def find_nearest_intersection(self, x: float, y: float,
                                   max_dist: float = 60.0) -> Optional[str]:
        """Return ID of intersection nearest to (x, y), within max_dist pixels."""
        best_id = None
        best_d = max_dist
        for int_id, inter in self.network.intersections.items():
            d = math.hypot(inter.x - x, inter.y - y)
            if d < best_d:
                best_d = d
                best_id = int_id
        return best_id

    def find_nearest_road(self, x: float, y: float,
                           max_dist: float = 20.0) -> Optional[str]:
        """Return road_id whose midpoint is nearest to (x, y)."""
        best_id = None
        best_d = max_dist
        for road_id, road in self.network.roads.items():
            fi = self.network.intersections[road.from_intersection_id]
            ti = self.network.intersections[road.to_intersection_id]
            mx, my = (fi.x + ti.x) / 2, (fi.y + ti.y) / 2
            d = math.hypot(mx - x, my - y)
            if d < best_d:
                best_d = d
                best_id = road_id
        return best_id

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _auto_direction(self, from_id: str, to_id: str) -> str:
        """Infer compass direction from from_id to to_id based on coordinates."""
        fi = self.network.intersections[from_id]
        ti = self.network.intersections[to_id]
        dx = ti.x - fi.x
        dy = ti.y - fi.y
        if abs(dx) > abs(dy):
            return 'E' if dx > 0 else 'W'
        return 'S' if dy > 0 else 'N'

    def _refresh_signal_controller(self, int_id: str):
        """Rebuild signal controller directions based on current incoming/outgoing roads."""
        intersection = self.network.intersections.get(int_id)
        if intersection is None:
            return
        directions = intersection.get_all_directions()
        ctrl = self.simulator.signal_controllers.get(int_id)
        if ctrl is None:
            tl = TrafficLight(f"TL_{int_id}", int_id, directions)
            self.simulator.signal_controllers[int_id] = SignalController(int_id, [tl])
        else:
            if ctrl.traffic_lights:
                tl = ctrl.traffic_lights[0]
                old_dirs = set(tl.controlled_directions)
                new_dirs = set(directions)
                if new_dirs != old_dirs:
                    tl.controlled_directions = directions
                    for d in new_dirs - old_dirs:
                        tl.current_signal[d] = SignalColor.RED
