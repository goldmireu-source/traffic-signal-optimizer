# 🚀 빠른 시작 가이드 (Quick Start)

## 5분 안에 시작하기

### 1단계: 의존성 설치 (30초)

```bash
cd f:\signalsystem\traffic_optimizer
pip install -r requirements.txt
```

> **주의**: pygame 설치에 시간이 걸릴 수 있습니다 (1-2분)

### 2단계: 프로젝트 검증 (1분)

```bash
python test_phase1.py
```

**예상 결과:**
```
✅ PASS: 모듈 임포트
✅ PASS: 기본 네트워크
✅ PASS: 시뮬레이터
✅ PASS: Fixed-Time 제어

✅ Phase 1 모든 테스트 통과!
```

### 3단계: 대화형 시뮬레이션 실행 (2-3분)

```bash
python main.py
```

**메뉴 선택:**
1. 시나리오: `1` (기본 4거리)
2. 시뮬레이션 시간: `60` (초, 기본값 300)
3. 차량 수: `100` (기본값)
4. 신호 전략: `1` (Fixed-Time 60초)

**실행 화면:**
- 도로와 차량이 나타남
- 우측에 실시간 통계
- 키보드 컨트롤 활성화

**키보드 컨트롤:**
- `SPACE`: 일시정지/재개
- `UP/DOWN`: 속도 조절
- `S`: 통계 토글
- `Q`: 종료

### 4단계 (선택): 배치 모드 실행

```bash
python main.py --batch --scenario simple_4way --duration 300 --vehicles 100
```

---

## 📋 파일 구조 한눈에

```
traffic_optimizer/
│
├── 🎯 시작하기
│   ├── main.py                 ← 여기서 실행
│   ├── test_phase1.py          ← 검증하기
│   └── requirements.txt        ← 설치하기
│
├── 📖 문서
│   ├── README.md               ← 전체 문서
│   ├── PHASE1_COMPLETION.md    ← 완료 보고서
│   └── QUICKSTART.md           ← 이 파일
│
├── 🔧 코드
│   ├── config.py               (설정)
│   ├── simulation/             (4개 모듈)
│   ├── optimization/           (신호 제어)
│   ├── visualization/          (렌더러)
│   └── analysis/               (분석, 향후)
│
├── 🌍 시나리오
│   └── scenarios/              (JSON 파일들)
│
└── 💾 결과
    └── results/                (저장 폴더)
```

---

## 🎮 시뮬레이션 예시

### 예시 1: 가벼운 교통 테스트

```bash
python main.py --batch --scenario simple_4way --duration 60 --vehicles 30
```

결과: 빠른 처리, 대기행렬 없음

### 예시 2: 혼잡한 교통 시뮬레이션

```bash
python main.py --batch --scenario grid_3x3 --duration 300 --vehicles 200
```

결과: 신호 최적화 효과 명확

### 예시 3: 대화형 모드 (추천)

```bash
python main.py
```

그 후:
1. 시나리오 선택: `2` (3x3 격자)
2. 시간: `180` (3분)
3. 차량: `100`
4. 신호: `1`

→ SPACE로 일시정지 가능
→ UP로 속도 증가 (빨리보기)

---

## 🐛 문제 해결

### 문제: pygame 설치 실패

```bash
# 방법 1
pip install pygame --upgrade

# 방법 2: 프리빌드 바이너리 사용
pip install pygame --only-binary :all:

# 방법 3: 수동 설치
# https://www.pygame.org/wiki/GettingStarted
```

### 문제: 시뮬레이션이 너무 느림

**해결책:**
1. 배치 모드 사용 (그래픽스 제외)
   ```bash
   python main.py --batch --duration 300
   ```

2. 또는 시간 감소
   ```bash
   python main.py --batch --duration 60
   ```

3. 또는 차량 감소
   ```bash
   python main.py --batch --vehicles 50
   ```

### 문제: "ModuleNotFoundError" 에러

```bash
# 프로젝트 디렉토리에서 실행 확인
cd f:\signalsystem\traffic_optimizer
python main.py
```

### 문제: 그래픽 창이 안 보임

배치 모드로 실행:
```bash
python main.py --batch
```

또는 검증 스크립트로 테스트:
```bash
python test_phase1.py
```

---

## 📊 주요 수치

| 항목 | 값 |
|-----|-----|
| 총 코드 | 2,500+ 줄 |
| 클래스 | 15개+ |
| 메서드 | 100개+ |
| 설정값 | 110+ |
| 테스트 | ✅ 모두 통과 |

---

## 💡 팁

### 1. 결과 저장
결과는 자동으로 `results/` 폴더에 저장됩니다 (향후 Phase 2)

### 2. 시뮬레이션 속도 조절
- 배치 모드: 가장 빠름
- 대화형 모드: SPACE로 일시정지 가능, UP/DOWN으로 속도 조절

### 3. 재현 가능한 테스트
config.py의 RANDOM_SEED를 고정하면 동일 결과 보장

### 4. 다양한 시나리오
- simple_4way: 기본, 빠른 테스트용
- grid_3x3: 중간 규모
- grid_5x5: 대규모 (직접 생성)

---

## 🚀 다음 단계

### Phase 2 예정
- 감응식 신호 제어
- KPI 상세 분석
- Matplotlib 차트
- PDF 보고서 생성

### Phase 3 예정
- 유전 알고리즘 최적화
- Deep Q-Network (DQN)
- 4가지 전략 비교 분석

---

## 📖 추가 문서

| 문서 | 내용 |
|-----|-----|
| README.md | 전체 시스템 설명 |
| PHASE1_COMPLETION.md | Phase 1 완료 보고서 |
| config.py | 설정값 주석 |
| main.py | 코드 실행 방법 |

---

## ✅ 체크리스트

- [ ] Python 3.10+ 설치
- [ ] `pip install -r requirements.txt` 실행
- [ ] `python test_phase1.py` 로 검증
- [ ] `python main.py` 로 시뮬레이션 실행
- [ ] README.md 읽기

---

**이제 준비 완료! 🎉**

시뮬레이션을 실행해보세요:
```bash
python main.py
```

