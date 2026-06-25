"""
전역 설정값 및 상수 정의
Traffic Signal Optimization System - Global Configuration
"""

# ========== 시뮬레이션 기본 설정 ==========
SIMULATION_TIME_STEP = 0.1  # 초 단위, 각 스텝 간격
MAX_SIMULATION_STEPS = 36000  # 3600초 / 0.1 = 36000 스텝

# ========== 도로망 설정 ==========
ROAD_SPEED_LIMIT = 50  # km/h
ROAD_LENGTH_UNIT = 100  # 픽셀
LANE_WIDTH = 20  # world units per lane (시각 표시용)
WORLD_SCALE = 3.0  # world units per meter (1m = 3wu). 물리 계산 시 wu→m 변환에 사용

# ========== 차량 설정 ==========
# Intelligent Driver Model (IDM) 파라미터 — 실도로 기준
# 균형 간격: s0 + v*T = 1 + 13.9*1.0 = 14.9m (50km/h 주행 시 현실적 헤드웨이)
# 정차 간격: s0 = 1m (실도로 교차로 대기 시 최소 범퍼 간격)
IDM_DESIRED_SPEED = 13.9  # m/s ≈ 50 km/h 도시 제한속도
IDM_SAFE_DISTANCE = 1.0   # m, 정지 시 범퍼-투-범퍼 최소 간격 (현실: ~1m)
IDM_TIME_HEADWAY = 1.0    # s, 주행 시 시간 헤드웨이 (한국 도시 기준)
IDM_MAX_ACCELERATION = 2.0    # m/s^2
IDM_COMFORTABLE_DECELERATION = 3.0  # m/s^2 — 편안한 제동 (비상 아님)
IDM_ACCELERATION_EXP = 4  # IDM 방정식의 지수

# ========== 교차로 회전 비율 ==========
# 교차로와 교차로 사이 도로 위 차량 분포 목표 비율
TURN_LEFT_RATIO  = 0.20  # 좌회전 20%
TURN_RIGHT_RATIO = 0.20  # 우회전 20%
# 직진 비율 = 1 - TURN_LEFT_RATIO - TURN_RIGHT_RATIO = 60%

VEHICLE_LENGTH = 4.5  # 미터 (승용차 기준)
VEHICLE_WIDTH = 2.0   # 미터

# 차량 종류별 특성 (실도로 기준)
VEHICLE_TYPES = {
    'car': {
        'length': 4.5,
        'width': 1.8,
        'max_speed': 16.7,   # 60 km/h 상한
        'max_accel': 2.5,
        'color': (100, 150, 255),
        'allowed_lane_types': ['general', 'mixed'],  # 일반·혼용 차선만
    },
    'bus': {
        'length': 12.0,
        'width': 2.5,
        'max_speed': 13.9,   # 50 km/h 상한
        'max_accel': 1.2,
        'color': (0, 100, 220),   # 서울 간선버스 파란색
        # 버스전용차선 우선. 없는 도로에서는 일반 차선도 이용 (서울 정책)
        'allowed_lane_types': ['bus', 'mixed', 'general'],
    },
    'truck': {
        'length': 9.0,
        'width': 2.5,
        'max_speed': 11.1,   # 40 km/h 상한
        'max_accel': 1.0,
        'color': (150, 150, 150),
        'allowed_lane_types': ['general', 'mixed'],
    }
}

# ── 실제 서울 도시도로 차종 비율 (서울연구원 2023 기준) ──
VEHICLE_TYPE_WEIGHTS = {
    'car':   0.76,  # 승용차 76%
    'bus':   0.08,  # 버스   8%
    'truck': 0.16,  # 화물차 16%
}

# 차량 생성
VEHICLE_SPAWN_INTERVAL = 2  # 스텝 간격
BASE_VEHICLE_COUNT = 100

# ========== 버스 시스템 설정 ==========
# 서울 버스 노선 종류별 배차 간격 (초)
BUS_HEADWAY = {
    'trunk':   360,   # 간선버스 (파랑): 6분
    'branch':  600,   # 지선버스 (초록): 10분
    'express': 900,   # 광역버스 (빨강): 15분
    'village': 1200,  # 마을버스 (노랑): 20분
}

# 정류장 정차 시간 (초)
BUS_DWELL_TIME_MEAN = 20.0   # 평균 20초 (승하차 시간)
BUS_DWELL_TIME_STD  = 6.0    # 표준편차 6초

# 버스 전용차로 색상 (렌더링)
COLOR_BUS_LANE     = (0, 60, 180)    # 진청색 (중앙버스전용차로)
COLOR_BUS_LANE_ALT = (220, 120, 0)   # 주황 (가로변 버스차로)
COLOR_BUS_STOP     = (255, 200, 0)   # 노란색 정류장 마커

# ========== 신호등 설정 ==========
MINIMUM_GREEN_TIME = 10  # 초
MAXIMUM_GREEN_TIME = 60  # 초
YELLOW_TIME = 3  # 초 (황색 신호 시간)
ALL_RED_TIME = 3  # 초 (전방향 적색 — 교차로 박스 13.3m를 최저속 트럭 7m/s로 통과: 1.9s + 여유 1.1s)

# 기본 사이클 길이 — 45s: N-S 24.75s + 6s + E-W 20.25s + 6s = 57s 총사이클
DEFAULT_CYCLE_LENGTH = 45  # 초

# ========== 시각화 설정 ==========
WINDOW_WIDTH = 1400
WINDOW_HEIGHT = 900
FPS = 30

# 색상 정의
COLOR_BACKGROUND = (240, 240, 240)
COLOR_ROAD = (100, 100, 100)
COLOR_LANE_MARK = (255, 255, 255)
COLOR_INTERSECTION = (180, 180, 180)

# 신호등 색상
COLOR_RED = (255, 0, 0)
COLOR_YELLOW = (255, 255, 0)
COLOR_GREEN = (0, 255, 0)

# 차량 속도별 색상 (Heatmap)
def get_vehicle_color_by_speed(speed, max_speed):
    """속도에 따라 색상 반환 (녹색=빠름, 빨강=정체)"""
    ratio = min(speed / max_speed, 1.0)
    r = int(255 * (1 - ratio))
    g = int(255 * ratio)
    return (r, g, 0)

# ========== 분석 메트릭 설정 ==========
METRICS_SAMPLE_INTERVAL = 10  # 10스텝마다 메트릭 기록

# ========== 시나리오 설정 ==========
DEFAULT_SCENARIO = "simple_4way"

# ========== 난수 시드 ==========
RANDOM_SEED = 42  # 재현 가능한 실험을 위해 설정
