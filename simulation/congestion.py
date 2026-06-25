from dataclasses import dataclass, field
from typing import List, Dict, Optional
import config

@dataclass
class CongestionEvent:
    intersection_id: str
    severity: float          # 0.0 (mild) to 1.0 (severe)
    affected_directions: List[str]  # directions with long queues
    queue_lengths: Dict[str, int]   # {direction: vehicle_count}
    avg_speed: float         # m/s of approaching vehicles
    timestamp: float
    road_ids: List[str]      # affected road IDs

class CongestionDetector:
    # Thresholds
    QUEUE_THRESHOLD = 4      # vehicles per approach lane → congested
    SPEED_THRESHOLD = 1.5    # m/s below this → stopped
    OCCUPANCY_HIGH = 0.55    # road occupancy high
    CHECK_RADIUS = 80.0      # only detect vehicles within this dist of intersection (road_progress > 0.5)

    def __init__(self, network):
        self.network = network
        self._history: Dict[str, List[float]] = {}  # int_id -> severity history (last 10)

    def detect(self, simulator) -> List[CongestionEvent]:
        """Scan all intersections. Return list of CongestionEvent for congested ones."""
        events = []
        for int_id, intersection in simulator.network.intersections.items():
            event = self._check_intersection(int_id, intersection, simulator)
            if event is not None:
                events.append(event)
                hist = self._history.setdefault(int_id, [])
                hist.append(event.severity)
                if len(hist) > 10:
                    hist.pop(0)
        return events

    def _check_intersection(self, int_id, intersection, simulator) -> Optional[CongestionEvent]:
        """Check one intersection. Returns CongestionEvent if congested, else None."""
        queue_lengths = {}
        road_ids = []
        total_vehicles = 0
        speeds = []
        congested_dirs = []

        for direction, road in intersection.incoming_roads.items():
            q = sum(len(lane.vehicles) for lane in road.lanes)
            queue_lengths[direction] = q
            road_ids.append(road.road_id)
            total_vehicles += q

            # speed of vehicles near intersection (road_progress > 0.5)
            for lane in road.lanes:
                for v in lane.vehicles:
                    if v.road_progress > 0.5:
                        speeds.append(v.speed)

            lanes_count = max(len(road.lanes), 1)
            if q / lanes_count >= self.QUEUE_THRESHOLD:
                congested_dirs.append(direction)

        if not congested_dirs:
            return None

        avg_speed = sum(speeds) / len(speeds) if speeds else 0.0
        # severity: combine queue ratio and speed
        max_q = max(queue_lengths.values()) if queue_lengths else 0
        queue_severity = min(max_q / (self.QUEUE_THRESHOLD * 3), 1.0)
        speed_severity = max(0.0, 1.0 - avg_speed / (self.SPEED_THRESHOLD * 4))
        severity = min(0.5 * queue_severity + 0.5 * speed_severity, 1.0)

        return CongestionEvent(
            intersection_id=int_id,
            severity=severity,
            affected_directions=congested_dirs,
            queue_lengths=queue_lengths,
            avg_speed=avg_speed,
            timestamp=simulator.current_time,
            road_ids=road_ids,
        )

    def get_road_severity(self, simulator) -> Dict[str, float]:
        """Return dict road_id -> severity (0-1) for all roads. Used for heatmap."""
        result = {}
        for road_id, road in simulator.network.roads.items():
            total = sum(len(lane.vehicles) for lane in road.lanes)
            cap = sum(lane.capacity for lane in road.lanes)
            occ = total / cap if cap > 0 else 0.0
            result[road_id] = min(occ / self.OCCUPANCY_HIGH, 1.0)
        return result

    def is_globally_congested(self, simulator) -> bool:
        """True if more than 1 intersection is congested."""
        return len(self.detect(simulator)) > 1

    def get_persistent_congestion(self, int_id: str) -> float:
        """Return average severity over recent history for an intersection."""
        hist = self._history.get(int_id, [])
        return sum(hist) / len(hist) if hist else 0.0
