# 🚦 교통신호 최적화 시스템 - 로컬 실행 가이드

## ⚡ 빠른 시작 (3분)

### Windows (권장)

**방법 1: 배치 파일 (가장 간단)**
```batch
RUN_GUI.bat
```

**방법 2: PowerShell**
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
.\RUN_GUI.ps1
```

**방법 3: 수동 실행**
```powershell
$env:PYTHONIOENCODING="utf-8"
python main.py --interactive
```

---

## 📋 필수 요구사항

### 1. Python 버전
- **필수**: Python 3.10 또는 3.11
- **주의**: Python 3.14는 pygame 미지원 ❌
- **확인**: `python --version`

### 2. 패키지 설치

#### 자동 설치 (권장)
배치/PowerShell 스크립트 실행 시 자동 설치됨

#### 수동 설치
```bash
pip install -r requirements.txt
```

**포함 패키지:**
- `pygame` - GUI 시각화
- `osmnx` - 실제 도로망 데이터 (강남역 등)
- `networkx` - 그래프 알고리즘
- `scipy`, `numpy` - 수치 계산

---

## 🎮 GUI 조작법

### 단축키
| 키 | 기능 |
|---|---|
| **SPACE** | 일시정지/재개 |
| **H** | 히트맵 토글 (속도 표시) |
| **I** | 교차로 추가 |
| **R** | 도로 추가 |
| **V** | 차량 스폰 (10대) |
| **S** | 신호 편집 |
| **D** | 선택 항목 삭제 |
| **G** | 5×5 격자 도시 생성 |
| **B** | 대량 차량 스폰 |
| **O** | 실제 도로망 로드 메뉴 |
| **1~5** | 시뮬 속도 조절 |
| **우클릭 드래그** | 카메라 이동 |
| **스크롤** | 줌 인/아웃 |
| **Esc** | 일반 모드 |

### 실제 도로망 로드 (O 키)
```
강남역, 명동, 여의도, 광화문, 서울역 등
```

---

## 🔧 CLI 옵션

### 1. 인터랙티브 GUI (기본)
```bash
python main.py --interactive
```

### 2. 배치 테스트
```bash
python main.py --batch
```

### 3. Fixed-Time vs Actuated 비교
```bash
python main.py --compare
```

### 4. 4-way 비교 (Fixed/Actuated/GA/RL)
```bash
python main.py --stage3
```

### 5. 특정 시나리오
```bash
python main.py --scenario grid_3x3 --duration 600 --vehicles 200
```

### 6. 실제 도로망
```bash
python main.py --osm 강남역
```

---

## 📊 현재 설정 (최적화됨)

**파라미터:**
```python
Initial Density:  25%        # 즉시 도로 채우기
Spawn Rate:       1200 /h    # 균등 분산 유입
Pattern:          uniform    # 무작위 리스폰 회피
```

**결과 (강남역 OSM 테스트):**
| 시점 | 차량 수 | 정체% | 평균 속도 |
|------|--------|------|---------|
| t=60s | 400대 | 6% | 6.8 m/s |
| t=180s | 366대 | 5% | 5.5 m/s |
| t=300s | 296대 | 3% | 5.0 m/s |

✅ **평가:** 즉시 정체 형성 + 안정적 도시 교통 속도 (3.8~5.5 m/s)

---

## ⚠️ 문제 해결

### "pygame not installed"
```bash
pip install pygame
# 또는
pip install -r requirements.txt
```

### "ModuleNotFoundError: No module named 'osmnx'"
```bash
pip install osmnx networkx scipy
```

### "UnicodeEncodeError"
```powershell
$env:PYTHONIOENCODING="utf-8"
python main.py --interactive
```

### "pygame crashed on startup"
- Python 3.14 사용 → **Python 3.10/3.11로 변경 필요**
- 해결: Python 3.10 설치 후 `SET PYTHONPATH=` 후 재실행

### GUI가 응답 없음
- `Esc` 키를 눌러 메뉴 닫기
- 또는 창 닫고 재시작

---

## 🚀 권장 테스트 순서

### 1단계: 기본 시나리오 (simple_4way)
```bash
python main.py --interactive
# → SPACE로 시뮬 재생, H로 히트맵 토글
```

### 2단계: 격자 도시 (grid)
```bash
python main.py --interactive --scenario grid_3x3
# 또는 GUI에서 G 키 누르기
```

### 3단계: 실제 도로망 (강남역)
```bash
python main.py --interactive --osm 강남역
# 또는 GUI에서 O 키 → 강남역 선택
```

### 4단계: 커스텀 시나리오
GUI에서:
- **I**: 교차로 추가
- **R**: 도로 추가
- **V**: 차량 스폰
- **S**: 신호 설정

---

## 📝 파일 구조

```
f:\signalsystem\traffic_optimizer\
├── main.py                    # 메인 진입점 ⭐
├── RUN_GUI.bat               # 배치 실행 스크립트 ⭐
├── RUN_GUI.ps1               # PowerShell 스크립트 ⭐
├── requirements.txt          # 패키지 목록
├── config.py                 # 전역 설정
├── simulation/
│   ├── simulator.py          # 시뮬레이션 엔진
│   ├── vehicle.py            # 차량 모델 (IDM)
│   ├── road_network.py       # 도로망
│   └── osm_importer.py       # 실제 도로망 로드
├── gui/
│   └── interactive.py        # GUI (pygame)
├── optimization/
│   └── fixed_time.py         # 신호 제어
└── analysis/
    └── metrics.py            # 성능 지표
```

---

## 💡 팁

1. **첫 실행이 느린 이유**: 강남역 OSM 데이터를 처음 다운로드하므로 시간 소요 (1~2분)
2. **시뮬 속도**: 1~5 키로 조절 가능 (5가 최고속)
3. **히트맵**: H 키로 토글 → 속도별 색상 표시 (녹색=빠름, 빨강=정체)
4. **카메라**: 우클릭 드래그로 이동, 스크롤로 줌

---

## 🎯 다음 단계

1. ✅ GUI로 기본 시나리오 테스트
2. ✅ 강남역 도로망 로드 (O 키)
3. ✅ 신호 최적화 알고리즘 적용 (S 키)
4. ✅ 성능 비교 (Fixed-Time vs Actuated)

---

**질문/버그 보고:** `main.py` 상단 주석 참고
