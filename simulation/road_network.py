"""
도로망 모델 정의
Road Network Model - Intersections, Roads, Lanes
"""

import json
import math
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field
import config


@dataclass
class Lane:
    """차선 클래스"""
    lane_id: str
    road_id: str
    vehicles: List = field(default_factory=list)  # 현재 차선의 차량 목록
    capacity: int = 50  # 차선의 최대 차량 수
    lane_type: str = 'general'   # 'general' | 'bus' | 'mixed'
    bus_stops: List = field(default_factory=list)  # BusStop 객체 목록
    
    def add_vehicle(self, vehicle):
        """차량 추가 (중복 방지)"""
        if vehicle in self.vehicles:
            return False
        if len(self.vehicles) < self.capacity:
            self.vehicles.append(vehicle)
            return True
        return False
    
    def remove_vehicle(self, vehicle):
        """차량 제거"""
        if vehicle in self.vehicles:
            self.vehicles.remove(vehicle)
            return True
        return False
    
    def get_queue_length(self):
        """대기행렬 길이 반환"""
        return len(self.vehicles)
    
    def get_occupancy(self):
        """차선 점유율 반환 (0~1)"""
        return len(self.vehicles) / self.capacity if self.capacity > 0 else 0


@dataclass
class Road:
    """도로 클래스 (교차로 사이의 연결)"""
    road_id: str
    from_intersection_id: str
    to_intersection_id: str
    lanes: List[Lane] = field(default_factory=list)
    length: float = 100.0  # 미터
    speed_limit: float = 50.0  # km/h
    direction: str = "N"  # 방향 (N, S, E, W)
    level: int = 0         # 도로 레벨: 0=지면, 1=고가(overpass), -1=지하(underpass)

    def __post_init__(self):
        """도로 초기화"""
        if not self.lanes:
            # 기본 2차선 도로 생성
            for i in range(2):
                lane = Lane(
                    lane_id=f"{self.road_id}_L{i}",
                    road_id=self.road_id
                )
                self.lanes.append(lane)
    
    def add_lane(self, num_lanes=1):
        """차선 추가"""
        for i in range(len(self.lanes), len(self.lanes) + num_lanes):
            lane = Lane(
                lane_id=f"{self.road_id}_L{i}",
                road_id=self.road_id
            )
            self.lanes.append(lane)
    
    def get_total_vehicles(self):
        """도로 전체 차량 수"""
        return sum(len(lane.vehicles) for lane in self.lanes)
    
    def get_average_occupancy(self):
        """평균 점유율"""
        if not self.lanes:
            return 0.0
        return sum(lane.get_occupancy() for lane in self.lanes) / len(self.lanes)


@dataclass
class IntersectionPhase:
    """교차로 신호 페이즈 정의"""
    phase_id: int
    duration: float  # 초
    green_directions: List[str] = field(default_factory=list)  # ['N', 'S'] 등


@dataclass
class Intersection:
    """교차로 클래스"""
    intersection_id: str
    x: float
    y: float
    incoming_roads: Dict[str, Road] = field(default_factory=dict)  # {방향: Road}
    outgoing_roads: Dict[str, Road] = field(default_factory=dict)  # {방향: Road}
    intersection_type: str = "4way"  # "4way", "3way", "2way"
    uturn_allowed: bool = False      # 유턴 허용 여부 (True = 유턴 가능 구간)
    
    def add_incoming_road(self, direction: str, road: Road):
        """들어오는 도로 추가"""
        self.incoming_roads[direction] = road
    
    def add_outgoing_road(self, direction: str, road: Road):
        """나가는 도로 추가"""
        self.outgoing_roads[direction] = road
    
    def get_all_directions(self) -> List[str]:
        """진입·진출 방향을 합산한 고유 방향 목록 반환."""
        return list(set(self.incoming_roads.keys()) | set(self.outgoing_roads.keys()))


class RoadNetwork:
    """도로망 클래스"""
    
    def __init__(self):
        """도로망 초기화"""
        self.intersections: Dict[str, Intersection] = {}
        self.roads: Dict[str, Road] = {}
        self.metadata: Dict = {}
    
    def add_intersection(self, intersection_id: str, x: float, y: float, 
                        intersection_type: str = "4way") -> Intersection:
        """
        교차로 추가
        
        Args:
            intersection_id: 교차로 고유 ID
            x: x 좌표 (픽셀)
            y: y 좌표 (픽셀)
            intersection_type: 교차로 타입 ("4way", "3way", "2way")
        
        Returns:
            생성된 Intersection 객체
        """
        intersection = Intersection(
            intersection_id=intersection_id,
            x=x,
            y=y,
            intersection_type=intersection_type
        )
        self.intersections[intersection_id] = intersection
        return intersection
    
    def add_road(self, from_id: str, to_id: str, num_lanes: int = 2,
                speed_limit: float = 50.0, direction: str = "N") -> Road:
        """
        도로 추가
        
        Args:
            from_id: 출발 교차로 ID
            to_id: 도착 교차로 ID
            num_lanes: 차선 수
            speed_limit: 제한속도 (km/h)
            direction: 방향
        
        Returns:
            생성된 Road 객체
        """
        if from_id not in self.intersections or to_id not in self.intersections:
            raise ValueError(f"교차로 {from_id} 또는 {to_id}가 존재하지 않음")
        
        # 거리 계산
        from_int = self.intersections[from_id]
        to_int = self.intersections[to_id]
        distance = math.sqrt((to_int.x - from_int.x)**2 + (to_int.y - from_int.y)**2)
        
        road_id = f"{from_id}_{to_id}"
        road = Road(
            road_id=road_id,
            from_intersection_id=from_id,
            to_intersection_id=to_id,
            length=distance,
            speed_limit=speed_limit,
            direction=direction
        )
        
        # __post_init__ 기본 차선 교체: 요청된 num_lanes로 재설정
        road.lanes.clear()
        for i in range(num_lanes):
            lane = Lane(
                lane_id=f"{road_id}_L{i}",
                road_id=road_id
            )
            road.lanes.append(lane)
        
        self.roads[road_id] = road
        
        # 교차로에 도로 등록
        from_int.add_outgoing_road(direction, road)
        to_int.add_incoming_road(direction, road)
        
        return road
    
    def get_intersection(self, intersection_id: str) -> Optional[Intersection]:
        """교차로 조회"""
        return self.intersections.get(intersection_id)
    
    def get_road(self, from_id: str, to_id: str) -> Optional[Road]:
        """도로 조회"""
        road_id = f"{from_id}_{to_id}"
        return self.roads.get(road_id)
    
    def generate_grid(self, rows: int, cols: int, spacing: float = 200.0):
        """
        격자형 도로망 자동 생성
        
        Args:
            rows: 행 수
            cols: 열 수
            spacing: 교차로 간 거리 (픽셀)
        """
        # 교차로 생성
        intersection_map = {}
        for i in range(rows):
            for j in range(cols):
                intersection_id = f"I_{i}_{j}"
                x = j * spacing
                y = i * spacing
                self.add_intersection(intersection_id, x, y)
                intersection_map[(i, j)] = intersection_id
        
        # 수평 도로 (동-서)
        for i in range(rows):
            for j in range(cols - 1):
                from_id = intersection_map[(i, j)]
                to_id = intersection_map[(i, j + 1)]
                self.add_road(from_id, to_id, num_lanes=2, direction="E")
                self.add_road(to_id, from_id, num_lanes=2, direction="W")
        
        # 수직 도로 (남-북)
        for i in range(rows - 1):
            for j in range(cols):
                from_id = intersection_map[(i, j)]
                to_id = intersection_map[(i + 1, j)]
                self.add_road(from_id, to_id, num_lanes=2, direction="S")
                self.add_road(to_id, from_id, num_lanes=2, direction="N")
    
    def load_from_json(self, json_path: str):
        """
        JSON 파일에서 도로망 로드
        
        Args:
            json_path: 시나리오 JSON 파일 경로
        """
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        self.metadata = {
            'name': data.get('name', 'Unknown'),
            'description': data.get('description', ''),
            'simulation_duration': data.get('simulation_duration', 3600)
        }
        
        # 교차로 생성
        for intersection_data in data.get('intersections', []):
            self.add_intersection(
                intersection_id=intersection_data['id'],
                x=intersection_data['x'],
                y=intersection_data['y'],
                intersection_type=intersection_data.get('type', '4way')
            )
        
        # 도로 생성
        for road_data in data.get('roads', []):
            self.add_road(
                from_id=road_data['from'],
                to_id=road_data['to'],
                num_lanes=road_data.get('lanes', 2),
                speed_limit=road_data.get('speed_limit', 50),
                direction=road_data.get('direction', 'N')
            )
    
    def save_to_json(self, json_path: str):
        """
        JSON 파일로 도로망 저장
        
        Args:
            json_path: 저장할 JSON 파일 경로
        """
        data = {
            'name': self.metadata.get('name', 'road_network'),
            'description': self.metadata.get('description', ''),
            'intersections': [
                {
                    'id': int_id,
                    'x': intersection.x,
                    'y': intersection.y,
                    'type': intersection.intersection_type
                }
                for int_id, intersection in self.intersections.items()
            ],
            'roads': [
                {
                    'from': road.from_intersection_id,
                    'to': road.to_intersection_id,
                    'lanes': len(road.lanes),
                    'speed_limit': road.speed_limit,
                    'direction': road.direction
                }
                for road_id, road in self.roads.items()
            ]
        }
        
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    
    def get_network_stats(self) -> Dict:
        """네트워크 통계 반환"""
        total_vehicles = sum(road.get_total_vehicles() for road in self.roads.values())
        avg_occupancy = (
            sum(road.get_average_occupancy() for road in self.roads.values())
            / len(self.roads)
            if self.roads else 0
        )
        return {
            'num_intersections': len(self.intersections),
            'num_roads': len(self.roads),
            'total_lanes': sum(len(road.lanes) for road in self.roads.values()),
            'total_vehicles': total_vehicles,
            'average_occupancy': avg_occupancy
        }
