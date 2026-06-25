# 🚦 AI 기반 교통신호 최적화 시뮬레이터

> **⚠️ 현재 이 프로젝트는 프로토타입(Prototype) 단계입니다.**  
> 핵심 알고리즘과 시뮬레이션 엔진은 구현되어 있으나, 일부 기능은 개발·테스트 중이며  
> 실제 배포 또는 상용 환경에서의 사용을 목적으로 하지 않습니다.

![Status](https://img.shields.io/badge/Status-Prototype-orange)
![Stage](https://img.shields.io/badge/Stage-Under%20Development-yellow)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)

Python으로 구현한 실시간 교통 시뮬레이션 및 신호 최적화 분석 시스템입니다.  
강남역 실제 도로망을 기반으로 고정 신호 / 감응식 / 유전 알고리즘 / 강화학습 4가지 전략을 비교하고, 멀티에이전트 AI가 교차로를 자율 제어합니다.

---

## 🚧 개발 현황 (Development Status)

이 저장소는 **연구·학습 목적의 프로토타입**으로, 현재 활발하게 개발 중입니다.

| 구성 요소 | 상태 | 비고 |
| --------- | :--: | ---- |
| IDM 차량 모델 | ✅ 완료 | 기본 동작 검증 완료 |
| Fixed-Time 신호 전략 | ✅ 완료 | plan_name 버그 수정 포함 |
| Actuated 감응식 신호 | ✅ 완료 | |
| Genetic Algorithm | 🔄 테스트 중 | 소규모 네트워크 한정 |
| 강화학습 (DQN) | 🔄 테스트 중 | 하이퍼파라미터 미조정 |
| 멀티에이전트 오케스트레이션 | 🔄 테스트 중 | 대규모 네트워크 불안정 가능성 |
| OSM 실제 도로망 임포트 | 🔄 테스트 중 | osmnx 버전 의존성 확인 중 |
| 버스 시스템 | 🔄 테스트 중 | 정류장 정차 로직 검증 중 |
| 분석 차트 / CSV 출력 | ✅ 완료 | |
| 인터랙티브 GUI | 🔄 개발 중 | 일부 UI 미완성 |

### 알려진 제한 사항

- 대규모 네트워크(교차로 20개 이상)에서 성능 저하 발생 가능
- RL 에이전트는 충분한 훈련 없이 실행 시 Fixed-Time 대비 성능이 낮을 수 있음
- 실제 교통 데이터(SCATS, SCOOT 등)와의 연동은 미구현 상태

---

## 주요 기능

| 카테고리 | 내용 |
| --------- | ---- |
| **시뮬레이션** | IDM(지능형 운전자 모델) 차량, 버스·트럭 혼합 교통, 버스전용차로 |
| **신호 제어** | 고정 신호, 감응식, 유전 알고리즘, 강화학습(DQN) |
| **멀티에이전트** | 교차로별 자율 에이전트 + 전체 조율기 + 이상 감지 모니터 |
| **실제 도로망** | OpenStreetMap(osmnx) 강남역 주변 자동 로드 |
| **실시간 시각화** | pygame 2D 탑뷰, 히트맵, 속도 색상, KPI 패널 |
| **분석 리포트** | 4전략 비교표, matplotlib 차트 자동 생성 |

---

## 화면

> GUI 실행 시 실시간 교통 흐름 및 KPI가 표시됩니다.

```text
┌─────────────────────────────────────────────┬────────────────┐
│                                             │  KPI 패널      │
│   [ 강남역 도로망 / 사용자 직접 편집 가능 ]    │  차량수: 312  │
│                                             │  평균속도: 28  │
│   🔴 신호 빨강   🟢 신호 초록               │  지체: 45s    │
│   🚗→  🚌→  🚚→                            │  처리량: 0.8  │
│                                             │  혼잡도: 34%  │
└─────────────────────────────────────────────┴────────────────┘
```

---

## 빠른 시작

### 1. 설치

```bash
git clone https://github.com/goldmireu-source/traffic-signal-optimizer.git
cd traffic-signal-optimizer

pip install -r requirements.txt
```

### 2. 실행

```bash
# 인터랙티브 GUI (기본 – 강남역 도로망 로드 포함)
python main.py --interactive

# 4전략 자동 비교 분석
python main.py --stage3

# Fixed-Time vs Actuated 비교
python main.py --compare

# 빠른 배치 테스트 (그래픽 없음)
python main.py --batch

# 실제 도로망 로드 (osmnx 필요)
python main.py --osm 강남역
```

### 3. GUI 조작키

| 키 | 동작 |
| -- | ---- |
| `SPACE` | 일시정지 / 재개 |
| `1`–`5` | 시뮬레이션 속도 |
| `H` | 혼잡도 히트맵 토글 |
| `I` | 교차로 추가 |
| `R` | 도로 추가 |
| `V` | 차량 10대 스폰 |
| `B` | 차량 대량 스폰 |
| `G` | 5×5 도시 자동 생성 |
| `O` | 실제 도로망 메뉴 |
| `S` | 신호 편집 |
| `D` | 선택 삭제 |
| 스크롤 | 줌 인/아웃 |
| 우클릭 드래그 | 카메라 이동 |

---

## 디렉토리 구조

```text
traffic_optimizer/
│
├── main.py                    # 진입점 (CLI 옵션 처리)
├── config.py                  # 전역 설정 (110+ 파라미터)
├── requirements.txt
│
├── simulation/                # 시뮬레이션 엔진
│   ├── road_network.py        # 도로망·교차로·차선 모델
│   ├── vehicle.py             # IDM 차량 모델 + VehicleGenerator
│   ├── traffic_light.py       # 신호등 페이즈 관리
│   ├── simulator.py           # 메인 시뮬레이션 루프
│   ├── bus_system.py          # 버스 전용 차로·정류장
│   ├── congestion.py          # 혼잡도 감지 및 분류
│   ├── osm_importer.py        # OpenStreetMap 도로망 임포터
│   └── network_editor.py      # 런타임 도로망 편집
│
├── optimization/              # 신호 제어 전략
│   ├── fixed_time.py          # 고정 신호 (4가지 계획)
│   ├── actuated.py            # 감응식 신호 (대기행렬 기반)
│   ├── genetic_algorithm.py   # 유전 알고리즘
│   └── rl_agent.py            # Deep Q-Network (강화학습)
│
├── agents/                    # 멀티에이전트 AI
│   ├── base_agent.py          # 에이전트 추상 기반 클래스
│   ├── intersection_agent.py  # 교차로별 자율 제어 에이전트
│   ├── coordinator.py         # 전체 네트워크 조율기
│   ├── network_orchestrator.py# 고수준 오케스트레이터
│   ├── monitor.py             # 이상 감지·알림
│   └── explainer.py           # 결정 설명 생성
│
├── analysis/                  # 분석·평가
│   └── metrics.py             # KPI 계산 (5종)
│
├── visualization/             # 시각화
│   ├── renderer.py            # pygame 실시간 렌더러
│   └── charts.py              # matplotlib 분석 차트
│
├── gui/
│   └── interactive.py         # 인터랙티브 편집 GUI
│
├── scenarios/                 # 시나리오 JSON
│   ├── simple_4way.json
│   └── grid_3x3.json
│
└── results/                   # 시뮬레이션 결과 저장
```

---

## 시스템 아키텍처

```text
┌───────────────────────────────────────────────────────┐
│                      main.py                          │
│               (CLI / 모드 선택 진입점)                 │
└────────────────────┬──────────────────────────────────┘
                     │
        ┌────────────┼────────────┐
        ▼            ▼            ▼
  ┌──────────┐  ┌─────────┐  ┌────────────┐
  │simulation│  │ agents  │  │optimization│
  │  engine  │  │  (AI)   │  │ strategies │
  └──────────┘  └─────────┘  └────────────┘
        │            │            │
        └────────────┼────────────┘
                     ▼
              ┌─────────────┐
              │visualization│
              │  + analysis │
              └─────────────┘
```

### 멀티에이전트 구조

```text
NetworkOrchestrator (전체 관리)
    ├── Coordinator (교차로 간 조율)
    │       ├── IntersectionAgent × N (교차로별 자율 제어)
    │       └── Monitor (이상 감지)
    └── Explainer (의사결정 해석)
```

---

## 신호 제어 전략 비교

| 전략 | 특징 | 적합 상황 |
| ---- | ---- | --------- |
| **Fixed-Time** | 고정 사이클 (45/60/80/100초) | 교통량 예측 가능한 환경 |
| **Actuated** | 대기행렬 감지 후 신호 연장 | 교통량 변동이 큰 환경 |
| **Genetic Algorithm** | 신호 타이밍 전체 진화 최적화 | 오프라인 튜닝 |
| **DQN (RL)** | 상태-보상 학습 기반 실시간 제어 | 복잡한 네트워크, 장기 최적화 |

---

## 성능 지표 (KPI)

| 지표 | 수식 | 목표 |
| ---- | ---- | ---- |
| 평균 지체 (s) | (실제 이동시간 − 자유류 이동시간) / 차량수 | 최소화 |
| 처리량 (veh/s) | 목적지 도달 차량수 / 시간 | 최대화 |
| 평균 대기행렬 | 신호 대기 차량수 평균 | 최소화 |
| 공간점유율 (%) | 현재 차량수 / 도로 최대 용량 | 균형 유지 |
| 흐름 안정성 | 1 − (속도 표준편차 / 평균속도) | 최대화 (0~1) |

---

## 설정 (config.py 주요 파라미터)

```python
# 시뮬레이션
SIMULATION_TIME_STEP   = 0.1    # s
MAX_SIMULATION_STEPS   = 36000  # 1시간

# IDM 차량 모델
IDM_DESIRED_SPEED      = 15     # m/s (54 km/h)
IDM_SAFE_DISTANCE      = 5      # m
IDM_TIME_HEADWAY       = 1.5    # s
IDM_MAX_ACCELERATION   = 2.0    # m/s²

# 신호등
MINIMUM_GREEN_TIME     = 10     # s
MAXIMUM_GREEN_TIME     = 60     # s
DEFAULT_CYCLE_LENGTH   = 60     # s

# 시각화
WINDOW_WIDTH           = 1400
WINDOW_HEIGHT          = 900
FPS                    = 30
```

---

## 개발 환경

- **Python** 3.10+
- **pygame** 2.1+ — 실시간 시각화
- **numpy / scipy** — 수치 계산
- **networkx** — 도로 그래프 및 경로 탐색
- **osmnx** — OpenStreetMap 도로망 임포트
- **matplotlib** — 분석 차트

```bash
pip install numpy pygame osmnx networkx scipy
```

---

## 라이선스

공모전·연구 목적 프로젝트입니다.
