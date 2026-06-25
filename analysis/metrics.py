"""
KPI 계산 및 데이터 수집 모듈
Metrics Collector - Performance Indicators for Traffic Simulation
"""

import math
from typing import List, Dict, Optional
import config


def _mean(values: List[float]) -> float:
    """산술 평균. 빈 리스트이면 0.0 반환."""
    return sum(values) / len(values) if values else 0.0


def _std(values: List[float]) -> float:
    """모 표준편차. 원소 1개 이하이면 0.0 반환."""
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    return math.sqrt(sum((x - m) ** 2 for x in values) / len(values))


class MetricsCollector:
    """
    시뮬레이션 KPI 수집기

    수집 항목:
    - 매 스텝: 활성 차량 수, 대기 차량 수, 속도 분포, 도로별 점유율
    - 차량 완료 시: 지체, 실제 이동시간, 자유류 이동시간
    - 최종 요약: 평균 지체, 처리량, 평균 대기행렬, 점유율
    """

    def __init__(self, network, strategy_name: str = 'unknown'):
        """
        Args:
            network: RoadNetwork 객체
            strategy_name: 전략 이름 (비교 차트 라벨용)
        """
        self.network = network
        self.strategy_name = strategy_name

        # 스텝별 스냅샷 (10스텝마다)
        self.step_records: List[Dict] = []

        # 완료 차량별 지표
        self.vehicle_records: List[Dict] = []

        # 처리량 추적용
        self._prev_completed_count: int = 0
        self._throughput_history: List[float] = []  # 차량/분

    # ------------------------------------------------------------------
    # 스텝 기록
    # ------------------------------------------------------------------

    def record_step(self, time: float, active_vehicles: list,
                    completed_vehicles: list):
        """
        매 샘플링 스텝에서 스냅샷 기록

        Args:
            time: 현재 시뮬레이션 시간 (초)
            active_vehicles: 현재 활성 차량 리스트
            completed_vehicles: 누적 완료 차량 리스트
        """
        n = len(active_vehicles)
        waiting = [v for v in active_vehicles if v.speed < 0.5]
        avg_speed = (sum(v.speed for v in active_vehicles) / n
                     if n > 0 else 0.0)

        # 교차로당 평균 대기행렬
        num_int = max(len(self.network.intersections), 1)
        avg_queue = len(waiting) / num_int

        # 도로 점유율
        total_vehicles_on_road = sum(
            len(lane.vehicles)
            for road in self.network.roads.values()
            for lane in road.lanes
        )
        total_capacity = sum(
            lane.capacity
            for road in self.network.roads.values()
            for lane in road.lanes
        )
        occupancy = total_vehicles_on_road / max(total_capacity, 1)

        # 처리량 (차량/분) - 이전 스텝 이후 완료된 차량 수
        new_completed = len(completed_vehicles) - self._prev_completed_count
        sample_interval_sec = (config.METRICS_SAMPLE_INTERVAL
                                * config.SIMULATION_TIME_STEP)
        throughput_per_min = new_completed / max(sample_interval_sec, 0.1) * 60.0
        self._prev_completed_count = len(completed_vehicles)
        self._throughput_history.append(throughput_per_min)

        # 도로별 점유율
        road_occupancy = {}
        for road_id, road in self.network.roads.items():
            lane_veh = sum(len(l.vehicles) for l in road.lanes)
            lane_cap = sum(l.capacity for l in road.lanes)
            road_occupancy[road_id] = lane_veh / max(lane_cap, 1)

        self.step_records.append({
            'time': time,
            'active_vehicles': n,
            'completed_vehicles': len(completed_vehicles),
            'avg_speed': avg_speed,
            'waiting_vehicles': len(waiting),
            'avg_queue_per_intersection': avg_queue,
            'occupancy': occupancy,
            'throughput_per_min': throughput_per_min,
            'road_occupancy': road_occupancy,
        })

    # ------------------------------------------------------------------
    # 차량 완료 기록
    # ------------------------------------------------------------------

    def record_vehicle_completed(self, vehicle, network):
        """
        차량 목적지 도달 시 지체 등 지표 기록

        Args:
            vehicle: 완료된 Vehicle 객체
            network: RoadNetwork 객체
        """
        if vehicle.time_destination_reached is None:
            return

        actual_time = vehicle.time_destination_reached - vehicle.time_created
        free_flow_time = self._calc_free_flow_time(vehicle, network)
        delay = max(0.0, actual_time - free_flow_time)

        self.vehicle_records.append({
            'vehicle_id': vehicle.vehicle_id,
            'vehicle_type': vehicle.vehicle_type,
            'actual_travel_time': actual_time,
            'free_flow_time': free_flow_time,
            'delay': delay,
            'wait_time': vehicle.total_time_waiting,
            'distance': vehicle.total_distance,
            'time_created': vehicle.time_created,
            'time_arrived': vehicle.time_destination_reached,
        })

    def _calc_free_flow_time(self, vehicle, network) -> float:
        """자유류(정지 없음) 이동시간 계산"""
        if not vehicle.path or len(vehicle.path) < 2:
            return 10.0

        total = 0.0
        for i in range(len(vehicle.path) - 1):
            road = network.get_road(vehicle.path[i], vehicle.path[i + 1])
            if road:
                speed_ms = road.speed_limit / 3.6  # km/h → m/s
                total += road.length / max(speed_ms, 0.1)
        return max(total, 1.0)

    # ------------------------------------------------------------------
    # 요약 통계
    # ------------------------------------------------------------------

    def get_summary(self) -> Dict:
        """
        전략 전체 요약 KPI

        Returns:
            dict:
              avg_delay, std_delay, max_delay (초)
              avg_wait_time (초)
              total_completed, total_active (완료/미완료 차량)
              avg_throughput_per_min (차량/분)
              avg_occupancy (0~1)
              avg_queue_per_intersection (대)
        """
        if not self.step_records:
            return {}

        delays = [r['delay'] for r in self.vehicle_records] or [0.0]
        waits = [r['wait_time'] for r in self.vehicle_records] or [0.0]
        throughputs = self._throughput_history or [0.0]
        occupancies = [r['occupancy'] for r in self.step_records] or [0.0]
        queues = [r['avg_queue_per_intersection']
                  for r in self.step_records] or [0.0]

        return {
            'strategy': self.strategy_name,
            'avg_delay': _mean(delays),
            'std_delay': _std(delays),
            'max_delay': max(delays),
            'avg_wait_time': _mean(waits),
            'total_completed': len(self.vehicle_records),
            'total_active': (self.step_records[-1]['active_vehicles']
                             if self.step_records else 0),
            'avg_throughput_per_min': _mean(throughputs),
            'max_throughput_per_min': max(throughputs),
            'avg_occupancy': _mean(occupancies),
            'avg_queue_per_intersection': _mean(queues),
        }

    # ------------------------------------------------------------------
    # 시계열 데이터 접근자
    # ------------------------------------------------------------------

    def get_time_series(self, key: str) -> List:
        """
        특정 지표의 시계열 값 반환

        Args:
            key: step_records의 필드명
                 ('time', 'avg_speed', 'waiting_vehicles',
                  'occupancy', 'throughput_per_min', ...)
        """
        return [r[key] for r in self.step_records if key in r]

    def get_road_heatmap_data(self) -> Dict[str, float]:
        """
        도로별 평균 점유율 (히트맵용)

        Returns:
            {road_id: avg_occupancy(0~1)}
        """
        road_sums: Dict[str, float] = {}
        road_counts: Dict[str, int] = {}

        for record in self.step_records:
            for road_id, occ in record.get('road_occupancy', {}).items():
                road_sums[road_id] = road_sums.get(road_id, 0.0) + occ
                road_counts[road_id] = road_counts.get(road_id, 0) + 1

        return {
            road_id: road_sums[road_id] / road_counts[road_id]
            for road_id in road_sums
            if road_counts[road_id] > 0
        }

    # ------------------------------------------------------------------
    # CSV 저장
    # ------------------------------------------------------------------

    def save_csv(self, filepath: str):
        """
        스텝 기록을 CSV 파일로 저장

        Args:
            filepath: 저장 경로 (.csv)
        """
        try:
            import pandas as pd
            if not self.step_records:
                return
            df = pd.DataFrame(self.step_records)
            # road_occupancy는 dict이므로 제외
            df = df.drop(columns=['road_occupancy'], errors='ignore')
            df.to_csv(filepath, index=False, encoding='utf-8-sig')
            print(f"  CSV 저장: {filepath}")
        except ImportError:
            # pandas 없으면 csv 모듈로 대체
            import csv
            if not self.step_records:
                return
            keys = [k for k in self.step_records[0].keys()
                    if k != 'road_occupancy']
            with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                for row in self.step_records:
                    writer.writerow({k: row.get(k, '') for k in keys})
            print(f"  CSV 저장: {filepath}")

    def save_vehicle_csv(self, filepath: str):
        """
        차량별 지표를 CSV 파일로 저장

        Args:
            filepath: 저장 경로 (.csv)
        """
        try:
            import pandas as pd
            if not self.vehicle_records:
                return
            df = pd.DataFrame(self.vehicle_records)
            df.to_csv(filepath, index=False, encoding='utf-8-sig')
            print(f"  차량 CSV 저장: {filepath}")
        except ImportError:
            import csv
            if not self.vehicle_records:
                return
            keys = list(self.vehicle_records[0].keys())
            with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                writer.writerows(self.vehicle_records)
            print(f"  차량 CSV 저장: {filepath}")
