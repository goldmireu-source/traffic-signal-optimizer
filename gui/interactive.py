"""
인터랙티브 교통신호 최적화 시뮬레이터 GUI
Interactive Traffic Signal Optimization Simulator

실행: python main.py --interactive

조작법:
  SPACE        시뮬레이션 시작 / 일시정지
  H            히트맵 토글 (정체 시각화: 녹색=원활, 빨강=정체)
  O            강남역 등 실제 도로망 로드
  V            차량 스폰 (교차로 클릭 → 10대 추가)
  1~5          시뮬 속도 (1x, 2x, 5x, 10x, 20x)
  우클릭 드래그   카메라 이동
  스크롤 휠      줌 인/아웃
"""

import math
import queue
import threading
import time
from enum import Enum
from typing import Dict, List, Optional, Tuple

try:
    import pygame
    PYGAME_OK = True
except ImportError:
    PYGAME_OK = False

import config
from simulation.traffic_light import SignalColor


# ── 색상 팔레트 ─────────────────────────────────────────────────────────────
C_BG          = (235, 237, 240)
C_ROAD        = ( 80,  82,  88)
C_ROAD_HOVER  = (120, 120, 140)
C_INTER       = (220, 220, 225)
C_INTER_SEL   = (255, 220,  60)
C_INTER_HOVER = (180, 230, 255)
C_VEH_FAST    = ( 30, 200,  80)
C_VEH_SLOW    = (240,  60,  40)
C_VEH_MID     = (255, 190,  30)
C_SIG_G       = (  0, 210,  50)
C_SIG_Y       = (255, 200,   0)
C_SIG_R       = (220,  30,  30)
C_PANEL       = ( 25,  30,  45)
C_PANEL_BDR   = ( 50,  60,  80)
C_TEXT        = (220, 225, 235)
C_TEXT_DIM    = (140, 145, 160)
C_ACCENT      = ( 66, 165, 245)
C_WARN        = (255, 140,   0)
C_DANGER      = (230,  50,  50)
C_OK          = ( 60, 200,  90)
C_BTN         = ( 45,  55,  75)
C_BTN_ACT     = ( 66, 165, 245)
C_BTN_HOV     = ( 55,  70,  95)

# 히트맵 그라디언트 (green → yellow → red)
def _heat_color(t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    if t < 0.5:
        r = int(255 * t * 2)
        g = 200
    else:
        r = 255
        g = int(200 * (1 - (t - 0.5) * 2))
    return (r, g, 30)


class EditMode(Enum):
    NORMAL        = "일반"
    ADD_INTER     = "교차로 추가"
    ADD_ROAD_A    = "도로 추가 (시작)"
    ADD_ROAD_B    = "도로 추가 (끝)"
    ADD_LANE      = "차선 추가"
    SPAWN         = "차량 스폰"
    EDIT_SIGNAL   = "신호 편집"
    EDIT_LEVEL    = "레벨 편집"
    EDIT_UTURN    = "유턴 편집"
    DELETE        = "삭제"


# ── 간단 버튼 헬퍼 ────────────────────────────────────────────────────────────
class _Button:
    def __init__(self, rect: Tuple, label: str, key_hint: str = ""):
        self.rect = pygame.Rect(rect)
        self.label = label
        self.key_hint = key_hint
        self.active = False
        self.hover = False

    def draw(self, surface, font, font_small):
        color = C_BTN_ACT if self.active else (C_BTN_HOV if self.hover else C_BTN)
        pygame.draw.rect(surface, color, self.rect, border_radius=5)
        pygame.draw.rect(surface, C_PANEL_BDR, self.rect, 1, border_radius=5)
        txt = font.render(self.label, True, C_TEXT)
        surface.blit(txt, txt.get_rect(center=self.rect.center))
        if self.key_hint:
            hint = font_small.render(self.key_hint, True, C_TEXT_DIM)
            surface.blit(hint, (self.rect.right - hint.get_width() - 4,
                                self.rect.top + 2))

    def handle(self, pos) -> bool:
        self.hover = self.rect.collidepoint(pos)
        return self.hover

    def clicked(self, pos) -> bool:
        return self.rect.collidepoint(pos)


# ── 신호 편집 팝업 ────────────────────────────────────────────────────────────
class _SignalPopup:
    """Click on intersection in EDIT_SIGNAL mode → opens this popup."""
    W, H = 360, 280

    def __init__(self, int_id: str, editor, screen_w: int, screen_h: int):
        self.int_id = int_id
        self.editor = editor
        self.x = (screen_w - self.W) // 2
        self.y = (screen_h - self.H) // 2
        self.rect = pygame.Rect(self.x, self.y, self.W, self.H)
        self._state = editor.get_signal_state(int_id) or {'phases': [], 'current_phase': 0, 'time_in_phase': 0}
        self.close_rect = pygame.Rect(self.x + self.W - 30, self.y + 6, 24, 24)

    def draw(self, surface, font, font_small, font_title):
        # Background
        s = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        s.fill((30, 35, 55, 240))
        surface.blit(s, (self.x, self.y))
        pygame.draw.rect(surface, C_ACCENT, self.rect, 2, border_radius=8)

        # Title
        t = font_title.render(f"신호 편집: {self.int_id}", True, C_TEXT)
        surface.blit(t, (self.x + 12, self.y + 10))

        # Close button
        pygame.draw.rect(surface, C_DANGER, self.close_rect, border_radius=4)
        ct = font.render("X", True, C_TEXT)
        surface.blit(ct, ct.get_rect(center=self.close_rect.center))

        # Phases
        phases = self._state.get('phases', [])
        cur = self._state.get('current_phase', 0)
        y0 = self.y + 50
        for p in phases:
            idx = p['idx']
            dirs = ', '.join(p['green_dirs']) or '-'
            dur = p['duration']
            is_cur = (idx == cur)
            color = C_SIG_G if is_cur else C_TEXT_DIM
            label = f"Phase {idx}: [{dirs}]  {dur:.0f}s"
            lt = font.render(label, True, color)
            surface.blit(lt, (self.x + 14, y0 + idx * 44))

            # +/- buttons
            minus = pygame.Rect(self.x + self.W - 80, y0 + idx * 44 - 2, 28, 22)
            plus  = pygame.Rect(self.x + self.W - 46, y0 + idx * 44 - 2, 28, 22)
            setattr(self, f'_minus_{idx}', minus)
            setattr(self, f'_plus_{idx}', plus)
            pygame.draw.rect(surface, C_BTN, minus, border_radius=4)
            pygame.draw.rect(surface, C_BTN, plus, border_radius=4)
            surface.blit(font.render("-5", True, C_TEXT), minus.move(4, 2))
            surface.blit(font.render("+5", True, C_TEXT), plus.move(3, 2))

        hint = font_small.render("각 페이즈 지속시간(초) 조정 | X로 닫기", True, C_TEXT_DIM)
        surface.blit(hint, (self.x + 12, self.y + self.H - 22))

    def handle_click(self, pos) -> bool:
        """Returns True if popup consumed the click (don't propagate)."""
        if not self.rect.collidepoint(pos):
            return False
        if self.close_rect.collidepoint(pos):
            return False  # signal close to caller
        phases = self._state.get('phases', [])
        for p in phases:
            idx = p['idx']
            minus = getattr(self, f'_minus_{idx}', None)
            plus  = getattr(self, f'_plus_{idx}', None)
            if minus and minus.collidepoint(pos):
                new_dur = max(config.MINIMUM_GREEN_TIME, p['duration'] - 5)
                self.editor.set_signal_timing(self.int_id, idx, new_dur)
                p['duration'] = new_dur
                return True
            if plus and plus.collidepoint(pos):
                new_dur = min(config.MAXIMUM_GREEN_TIME, p['duration'] + 5)
                self.editor.set_signal_timing(self.int_id, idx, new_dur)
                p['duration'] = new_dur
                return True
        return True

    def is_close_click(self, pos) -> bool:
        return self.close_rect.collidepoint(pos)


# ══════════════════════════════════════════════════════════════════════════════
def _convex_hull_2d(points):
    """Andrew's monotone chain — 2D 볼록 껍질 (스크린 좌표 리스트 반환)."""
    pts = sorted(set((round(p[0], 2), round(p[1], 2)) for p in points))
    if len(pts) < 3:
        return pts

    def cross(O, A, B):
        return (A[0]-O[0])*(B[1]-O[1]) - (A[1]-O[1])*(B[0]-O[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


# ── 최적화 보고서 팝업 ───────────────────────────────────────────────────────
class _OptReportPopup:
    """연속 최적화 완료 시 전체 분석 보고서 표시."""
    W, H = 760, 540

    def __init__(self, lines, screen_w: int, screen_h: int):
        self.x = max(10, (screen_w - self.W) // 2)
        self.y = max(10, (screen_h - self.H) // 2)
        self.rect = pygame.Rect(self.x, self.y, self.W, self.H)
        self.close_rect = pygame.Rect(self.x + self.W - 36, self.y + 8, 28, 22)
        self.lines = lines   # list[str]
        self.scroll = 0

    @property
    def _max_scroll(self):
        return max(0, len(self.lines) - 24)

    def draw(self, surface, font, font_sm, font_md):
        bg = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        bg.fill((18, 24, 42, 245))
        surface.blit(bg, (self.x, self.y))
        pygame.draw.rect(surface, (60, 200, 110), self.rect, 2, border_radius=10)

        # 제목
        t = font_md.render("교통 최적화 보고서", True, (100, 230, 150))
        surface.blit(t, (self.x + 14, self.y + 10))

        # 닫기 버튼
        pygame.draw.rect(surface, (180, 45, 45), self.close_rect, border_radius=4)
        cx = font_sm.render("✕", True, (255, 255, 255))
        surface.blit(cx, cx.get_rect(center=self.close_rect.center))

        # 내용
        LINE_H = 20
        y0 = self.y + 42
        visible = self.lines[self.scroll:self.scroll + 24]
        for i, line in enumerate(visible):
            if line.startswith('##'):
                color = (110, 230, 160)
                text = line.lstrip('#').strip()
                surf = font_md.render(text, True, color)
            elif line.startswith('▶'):
                color = (255, 210, 80)
                surf = font.render(line, True, color)
            elif line.startswith('  •'):
                color = (190, 210, 240)
                surf = font_sm.render(line, True, color)
            elif line.startswith('  ✅'):
                color = (80, 220, 130)
                surf = font.render(line.strip(), True, color)
            elif line.startswith('  ⚠'):
                color = (255, 200, 60)
                surf = font.render(line.strip(), True, color)
            elif line.startswith('  ❌'):
                color = (255, 100, 80)
                surf = font.render(line.strip(), True, color)
            else:
                color = (170, 175, 200)
                surf = font_sm.render(line, True, color)
            surface.blit(surf, (self.x + 16, y0 + i * LINE_H))

        # 스크롤 힌트
        if self._max_scroll > 0:
            pct = self.scroll / self._max_scroll
            bar_h = max(30, int(self.H * 24 / max(len(self.lines), 1)))
            bar_y = self.y + 42 + int((self.H - 60 - bar_h) * pct)
            pygame.draw.rect(surface, (80, 100, 140),
                             (self.x + self.W - 8, self.y + 42, 6, self.H - 60), border_radius=3)
            pygame.draw.rect(surface, (100, 180, 200),
                             (self.x + self.W - 8, bar_y, 6, bar_h), border_radius=3)
        hint = font_sm.render("마우스 휠 또는 ↑↓  |  클릭 후 방향키", True, (100, 105, 130))
        surface.blit(hint, (self.x + 16, self.y + self.H - 20))

    def scroll_by(self, delta: int):
        self.scroll = max(0, min(self.scroll + delta, self._max_scroll))

    def is_close_click(self, pos) -> bool:
        return self.close_rect.collidepoint(pos)


# 메인 인터랙티브 앱
# ══════════════════════════════════════════════════════════════════════════════

class InteractiveApp:
    """
    Full interactive pygame application for traffic signal optimization.

    Usage:
        app = InteractiveApp(network, simulator)
        app.run()
    """

    PANEL_W  = 330
    TOP_H    = 42
    MAX_LOG  = 60     # max lines in agent log
    # 실시간 배속 — 1.0 = 실제 1초와 시뮬레이션 1초가 동일
    SPEED_MULTIPLIERS = [1.0, 2.0, 5.0, 10.0, 20.0]

    def __init__(self, network, simulator):
        if not PYGAME_OK:
            raise RuntimeError("pygame이 설치되지 않았습니다: pip install pygame")

        self.network  = network
        self.sim      = simulator

        # ── 에디터 & 에이전트 ──────────────────────────────────────────────
        from simulation.network_editor import NetworkEditor
        from simulation.congestion import CongestionDetector
        from agents.monitor import CongestionMonitor
        from agents.coordinator import AgentCoordinator
        from agents.explainer import StrategyExplainer

        self.editor    = NetworkEditor(network, simulator)
        self.detector  = CongestionDetector(network)
        self.monitor   = CongestionMonitor(simulator, network)
        self._result_q = queue.Queue(maxsize=20)
        self.coord     = AgentCoordinator(network, simulator, self._result_q)
        self.explainer = StrategyExplainer()

        # ── Pygame 초기화 ──────────────────────────────────────────────────
        pygame.init()
        info = pygame.display.Info()
        self.W = min(config.WINDOW_WIDTH,  info.current_w - 40)
        self.H = min(config.WINDOW_HEIGHT, info.current_h - 60)
        self.screen = pygame.display.set_mode((self.W, self.H), pygame.RESIZABLE)
        pygame.display.set_caption("교통신호 최적화 시스템 — Interactive")
        self.clock = pygame.time.Clock()

        # 한글 폰트 (Malgun Gothic → 없으면 기본)
        def _font(size):
            for name in ['Malgun Gothic', 'Gulim', 'Dotum', 'Arial Unicode MS']:
                try:
                    f = pygame.font.SysFont(name, size)
                    if f:
                        return f
                except Exception:
                    pass
            return pygame.font.Font(None, size + 4)

        self.font_sm  = _font(13)
        self.font     = _font(15)
        self.font_md  = _font(17)
        self.font_lg  = _font(20)

        # ── 뷰포트 & 카메라 ────────────────────────────────────────────────
        self.vp_x = 0
        self.vp_y = self.TOP_H
        self.vp_w = self.W - self.PANEL_W
        self.vp_h = self.H - self.TOP_H
        self._init_camera()

        # ── 편집 상태 ──────────────────────────────────────────────────────
        self.mode        = EditMode.NORMAL
        self.road_start  = None   # first intersection ID for ADD_ROAD_B
        self.signal_popup: Optional[_SignalPopup] = None
        self.hover_int   = None   # intersection ID under mouse
        self.hover_road  = None   # road_id under mouse

        # ── 시뮬레이션 제어 ───────────────────────────────────────────────
        self.paused      = True  # 시작할 때는 일시정지 상태 (SPACE로 시작)
        self.speed_idx   = 0      # index into SPEED_MULTIPLIERS
        self._sim_accumulator = 0.0   # 미소진 시뮬레이션 시간(초)
        self.step_count  = 0
        self._pan_origin  = None   # (screen_x, screen_y) when pan started
        self._cam_origin  = None   # (cam_x, cam_y) when pan started
        self._pan_button  = 0      # which button owns the current pan
        self._left_press  = None   # left-button press position (for drag detection)
        self._left_panning = False  # left-drag became a pan

        # ── 체증 & 에이전트 상태 ──────────────────────────────────────────
        self.show_heatmap   = False
        self.heatmap        : Dict[str, float] = {}
        self.cong_events    = []
        self.cong_flash     = 0.0    # seconds remaining for congestion banner
        self.opt_result     = None   # last coordinator result
        self.opt_flash      = 0.0    # seconds remaining for "strategy applied" banner
        self.agent_log      : List[str] = []  # newest-first
        self.log_scroll     = 0
        self._new_intersections: Dict[str, float] = {}  # id → time.time() 추가 플래시용

        # ── 수동 최적화 & 스폰 컨트롤 ──────────────────────────────────
        self._opt_before: Optional[Dict] = None    # 현재 라운드 직전 지표 스냅샷
        self._opt_report: Optional[Dict] = None    # 배너용 비교 보고서
        self._spawn_count: int = 10                # 전체 스폰 시 교차로당 차량 수

        # ── 연속 최적화 루프 상태 ────────────────────────────────────
        self._opt_loop_active: bool = False
        self._opt_iteration: int = 0
        self._opt_max_iter: int = 6
        self._opt_baseline: Optional[Dict] = None  # 최초 시작 전 지표
        self._opt_history: List[Dict] = []          # 라운드별 기록
        self._opt_check_sim_time: float = -1.0     # 전략 적용 직후 sim 시각
        self._opt_check_delay: float = 30.0        # 효과 대기 sim 초
        self._opt_report_popup: Optional[_OptReportPopup] = None

        # ── OSM 실제 도로망 로드 ──────────────────────────────────────
        self._osm_menu      = False   # O키 메뉴 표시 여부
        self._osm_loading   = False   # 다운로드 중
        self._osm_msg       = ''      # 상태 메시지
        self._osm_result_q: queue.Queue = queue.Queue(maxsize=1)

        # ── 우측 패널 버튼 ────────────────────────────────────────────────
        self._build_panel_buttons()

    # ──────────────────────────────────────────────────────────────────────────
    # 초기화 헬퍼
    # ──────────────────────────────────────────────────────────────────────────

    def _init_camera(self):
        """Center camera on network bounding box."""
        if self.network.intersections:
            xs = [i.x for i in self.network.intersections.values()]
            ys = [i.y for i in self.network.intersections.values()]
            self.cam_x = (min(xs) + max(xs)) / 2
            self.cam_y = (min(ys) + max(ys)) / 2
        else:
            self.cam_x = 450.0
            self.cam_y = 450.0
        self.cam_zoom = 1.0

    def _build_panel_buttons(self):
        px = self.W - self.PANEL_W + 8
        bw, bh = self.PANEL_W - 16, 28
        self._mode_btns = []
        items = [
            (EditMode.NORMAL,     "일반 모드",     "Esc"),
            (EditMode.ADD_INTER,  "교차로 추가",   "I"),
            (EditMode.ADD_ROAD_A, "도로 추가",     "R"),
            (EditMode.ADD_LANE,   "차선 추가",     "L"),
            (EditMode.SPAWN,      "차량 스폰",     "V"),
            (EditMode.EDIT_SIGNAL,"신호 편집",     "S"),
            (EditMode.EDIT_LEVEL, "레벨 편집",     "E"),
            (EditMode.DELETE,     "삭제",          "D"),
        ]
        for i, (mode, label, key) in enumerate(items):
            y = 52 + i * 34
            btn = _Button((px, y, bw, bh), label, key)
            btn._mode = mode
            self._mode_btns.append(btn)

        # ── 최적화 버튼 ───────────────────────────────────────────────
        opt_y = 52 + len(items) * 34 + 8
        self._btn_optimize = _Button((px, opt_y, bw, bh),
                                     "최적화 실행", "Ctrl+O")

        # ── 스폰 수 선택 (4개 미니버튼) ─────────────────────────────
        # label at opt_y+34, mini-buttons at opt_y+50, spawn-all at opt_y+78
        mini_y = opt_y + 50
        counts = [5, 10, 20, 50]
        sw = (bw - 6) // 4
        self._spawn_count_btns = []
        for i, n in enumerate(counts):
            bx = px + i * (sw + 2)
            b = _Button((bx, mini_y, sw, 22), str(n), "")
            b._count = n
            b.active = (n == getattr(self, '_spawn_count', 10))
            self._spawn_count_btns.append(b)

        # ── 경계 교차로 스폰 버튼 ─────────────────────────────────────
        self._btn_spawn_all = _Button(
            (px, mini_y + 26, bw, bh), "경계 교차로 스폰", "B")

        # ── 정체상황연출 버튼 (KPI 위 노출) ──────────────────────────
        self._btn_congestion = _Button(
            (px, mini_y + 26 + bh + 4, bw, bh), "정체상황연출", "")
        self._congestion_active = False

        # ── 도로 채우기 (내부 참조용, 패널 미표시) ────────────────────
        self._btn_smart_spawn = _Button(
            (px, -100, bw, bh), "도로 채우기 (30%)", "")

        # ── 멀티에이전트 오케스트레이터 토글 버튼 ────────────────────
        orch_y = mini_y + 26 + bh + 4 + bh + 8
        self._btn_orchestrator = _Button(
            (px, orch_y, bw, bh), "오케스트레이터 ON", "O")
        self._orchestrator_enabled = False

    # ──────────────────────────────────────────────────────────────────────────
    # 좌표 변환
    # ──────────────────────────────────────────────────────────────────────────

    def w2s(self, wx: float, wy: float) -> Tuple[int, int]:
        """World → screen pixel."""
        sx = int((wx - self.cam_x) * self.cam_zoom + self.vp_x + self.vp_w / 2)
        sy = int((wy - self.cam_y) * self.cam_zoom + self.vp_y + self.vp_h / 2)
        return sx, sy

    def s2w(self, sx: float, sy: float) -> Tuple[float, float]:
        """Screen pixel → world."""
        wx = (sx - self.vp_x - self.vp_w / 2) / self.cam_zoom + self.cam_x
        wy = (sy - self.vp_y - self.vp_h / 2) / self.cam_zoom + self.cam_y
        return wx, wy

    def _in_viewport(self, sx: int, sy: int) -> bool:
        return (self.vp_x <= sx < self.vp_x + self.vp_w
                and self.vp_y <= sy < self.vp_y + self.vp_h)

    def _in_panel(self, sx: int, sy: int) -> bool:
        return sx >= self.W - self.PANEL_W

    # ──────────────────────────────────────────────────────────────────────────
    # 메인 루프
    # ──────────────────────────────────────────────────────────────────────────

    def run(self):
        """Main application loop. Blocking.

        벽시계(wall-clock) 기반 누산기 패턴:
          - pygame.Clock.tick()의 실제 경과 ms를 dt_real로 측정
          - dt_real × speed_multiplier 만큼 시뮬레이션 시간을 누산
          - 누산량이 SIMULATION_TIME_STEP 이상이면 sim.step() 호출
          → 1x 배속 = 시뮬레이션 시간 == 실제 시간 (신호 30s = 실제 30s)
        """
        import config as _cfg
        running = True
        SIM_DT = _cfg.SIMULATION_TIME_STEP   # 0.1s
        # 프레임당 최대 스텝 수 (느린 PC에서 나선형 지옥 방지)
        MAX_STEPS_PER_FRAME = int(self.SPEED_MULTIPLIERS[-1] * 0.2 / SIM_DT) + 5

        while running:
            # ── 실제 경과 시간 측정 (ms → s, 최대 200ms로 캡) ─────────────
            dt_ms   = self.clock.tick(60)   # 60 FPS 상한; 실제 경과 ms 반환
            dt_real = min(dt_ms / 1000.0, 0.2)

            # ── 이벤트 처리 ────────────────────────────────────────────────
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type in (pygame.VIDEORESIZE,
                                    getattr(pygame, 'WINDOWRESIZED', -1)):
                    size = pygame.display.get_window_size()
                    self.W, self.H = size
                    self.screen = pygame.display.set_mode((self.W, self.H),
                                                          pygame.RESIZABLE)
                    self.vp_w = self.W - self.PANEL_W
                    self.vp_h = self.H - self.TOP_H
                    self._build_panel_buttons()
                elif event.type == pygame.KEYDOWN:
                    running = self._handle_key(event.key, event.mod)
                elif event.type == pygame.MOUSEWHEEL:
                    mx, my = pygame.mouse.get_pos()
                    if self._opt_report_popup and self._opt_report_popup.rect.collidepoint(mx, my):
                        self._opt_report_popup.scroll_by(-event.y)
                    elif self._in_viewport(mx, my):
                        factor = 1.12 if event.y > 0 else (1 / 1.12)
                        wx, wy = self.s2w(mx, my)
                        self.cam_zoom = max(0.15, min(6.0, self.cam_zoom * factor))
                        nx, ny = self.w2s(wx, wy)
                        self.cam_x += (nx - mx) / self.cam_zoom
                        self.cam_y += (ny - my) / self.cam_zoom
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button in (2, 3):
                        self._pan_origin = event.pos
                        self._cam_origin = (self.cam_x, self.cam_y)
                        self._pan_button  = event.button
                    elif event.button == 1:
                        self._left_press   = event.pos
                        self._left_panning = False
                elif event.type == pygame.MOUSEBUTTONUP:
                    if event.button in (2, 3) and self._pan_button == event.button:
                        self._pan_origin = None
                        self._cam_origin = None
                        self._pan_button  = 0
                    elif event.button == 1:
                        if self._left_panning:
                            self._pan_origin   = None
                            self._cam_origin   = None
                            self._pan_button   = 0
                        else:
                            self._handle_click(event.pos)
                        self._left_press   = None
                        self._left_panning = False
                elif event.type == pygame.MOUSEMOTION:
                    if self._pan_origin:
                        dx = (event.pos[0] - self._pan_origin[0]) / self.cam_zoom
                        dy = (event.pos[1] - self._pan_origin[1]) / self.cam_zoom
                        self.cam_x = self._cam_origin[0] - dx
                        self.cam_y = self._cam_origin[1] - dy
                    elif self._left_press and not self._left_panning:
                        ddx = event.pos[0] - self._left_press[0]
                        ddy = event.pos[1] - self._left_press[1]
                        if math.hypot(ddx, ddy) > 6:
                            self._left_panning = True
                            self._pan_button   = 1
                            self._pan_origin   = self._left_press
                            self._cam_origin   = (self.cam_x, self.cam_y)
                    self._update_hover(event.pos)

            # ── 시뮬레이션 스텝 (벽시계 누산기) ───────────────────────────
            if not self.paused:
                speed = self.SPEED_MULTIPLIERS[self.speed_idx]
                self._sim_accumulator += dt_real * speed

                steps_this_frame = 0
                # LOD: 카메라 중심에서 700m(=2100 world units) 밖 차량은 연산 절감
                self.sim.set_lod(self.cam_x, self.cam_y, 700 * 3.0)
                # 프레임당 최대 시뮬 예산 50ms — 초과 시 누산기를 버려 나선형 지옥 방지
                _frame_sim_start = time.perf_counter()
                _FRAME_SIM_BUDGET = 0.050  # 50ms
                while (self._sim_accumulator >= SIM_DT
                       and steps_this_frame < MAX_STEPS_PER_FRAME):
                    try:
                        self.sim.step()
                    except Exception as _e:
                        import traceback
                        self._add_log(f"[ERR] {_e}")
                        traceback.print_exc()
                        self.paused = True
                        self._sim_accumulator = 0.0
                        break
                    self._sim_accumulator -= SIM_DT
                    self.step_count += 1
                    self.monitor.tick()
                    steps_this_frame += 1
                    # 예산 초과 시 누산기 리셋 (렌더링 우선)
                    if time.perf_counter() - _frame_sim_start > _FRAME_SIM_BUDGET:
                        self._sim_accumulator = 0.0
                        break

                # 히트맵 갱신 (10 스텝마다)
                if self.step_count % 10 == 0:
                    self.heatmap = self.monitor.get_heatmap()
                    self.cong_events = self.monitor.get_last_events()
                    if self.cong_events:
                        self.cong_flash = 3.0
                        worst = max(self.cong_events, key=lambda e: e.severity)
                        self._add_log("⚡ " + self.explainer.explain_congestion(worst))

            # ── 코디네이터 결과 수신 ───────────────────────────────────────
            result = self.coord.poll_result()
            if result:
                self._handle_opt_result(result)

            # ── 연속 최적화 루프 진행 체크 ────────────────────────────────
            if (self._opt_loop_active
                    and not self.coord.is_busy()
                    and self._opt_check_sim_time >= 0
                    and self.sim.current_time - self._opt_check_sim_time
                        >= self._opt_check_delay):
                self._opt_check_sim_time = -1.0
                self._check_opt_progress()

            # ── OSM 네트워크 로드 완료 수신 ────────────────────────────────
            try:
                new_net = self._osm_result_q.get_nowait()
                self._apply_osm_network(new_net)
            except queue.Empty:
                pass

            # ── 배너 타이머 ────────────────────────────────────────────────
            self.cong_flash = max(0.0, self.cong_flash - dt_real)
            self.opt_flash  = max(0.0, self.opt_flash  - dt_real)

            # ── 렌더링 ─────────────────────────────────────────────────────
            self._draw()

        pygame.quit()

    # ──────────────────────────────────────────────────────────────────────────
    # 입력 처리
    # ──────────────────────────────────────────────────────────────────────────

    def _handle_key(self, key, mod) -> bool:
        """Returns False to quit."""
        # ESC: 메뉴 닫기만 지원
        if key == pygame.K_ESCAPE:
            if self._osm_menu:
                self._osm_menu = False
                return True
            self._set_mode(EditMode.NORMAL)
            return True
        elif key == pygame.K_SPACE:
            self.paused = not self.paused
            self._add_log("일시정지" if self.paused else "재개")
        elif key == pygame.K_h:
            self.show_heatmap = not self.show_heatmap
        elif key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5,
                     pygame.K_6, pygame.K_7):
            if self._osm_menu:
                from simulation.osm_importer import PRESET_KEYS
                idx = key - pygame.K_1
                if idx < len(PRESET_KEYS):
                    self._osm_menu = False
                    self._start_osm_load(PRESET_KEYS[idx])
            elif key <= pygame.K_5:
                self.speed_idx = key - pygame.K_1
        elif key == pygame.K_PLUS or key == pygame.K_EQUALS:
            self.cam_zoom = min(6.0, self.cam_zoom * 1.2)
        elif key == pygame.K_MINUS:
            self.cam_zoom = max(0.15, self.cam_zoom / 1.2)
        elif key == pygame.K_UP:
            if self._opt_report_popup:
                self._opt_report_popup.scroll_by(-3)
            else:
                self.cam_y -= 30 / self.cam_zoom
        elif key == pygame.K_DOWN:
            if self._opt_report_popup:
                self._opt_report_popup.scroll_by(3)
            else:
                self.cam_y += 30 / self.cam_zoom
        elif key == pygame.K_LEFT:  self.cam_x -= 30 / self.cam_zoom
        elif key == pygame.K_RIGHT: self.cam_x += 30 / self.cam_zoom
        elif key == pygame.K_ESCAPE and self._opt_report_popup:
            self._opt_report_popup = None
            return True
        elif key == pygame.K_o:
            if self._osm_loading:
                self._add_log("⏳ OSM 다운로드 중... 잠시 기다려주세요")
            else:
                self._osm_menu = not self._osm_menu
        elif key == pygame.K_g:
            pass  # 도시 생성 기능 제거됨
        elif key == pygame.K_b:
            pass  # 대량 스폰 기능 제거됨
        elif key == pygame.K_f:
            # 카메라를 전체 네트워크에 맞춤
            self._fit_camera()
        elif key == pygame.K_F4 and mod & pygame.KMOD_ALT:
            return False
        return True

    def _handle_click(self, pos):
        sx, sy = pos

        # 최적화 보고서 팝업 최우선
        if self._opt_report_popup:
            if self._opt_report_popup.is_close_click(pos):
                self._opt_report_popup = None
            return  # 팝업 떠 있는 동안 배경 클릭 차단

        # 신호 편집 팝업 우선
        if self.signal_popup:
            if self.signal_popup.is_close_click(pos):
                self.signal_popup = None
                return
            if self.signal_popup.handle_click(pos):
                return
            self.signal_popup = None
            return

        # 패널 버튼
        if self._in_panel(sx, sy):
            for btn in self._mode_btns:
                if btn.clicked(pos):
                    self._set_mode(btn._mode)
                    return
            if self._btn_optimize.clicked(pos):
                self._trigger_manual_optimization()
                return
            if self._btn_spawn_all.clicked(pos):
                self._spawn_all_intersections(self._spawn_count)
                return
            if self._btn_smart_spawn.clicked(pos):
                self._smart_spawn_all()
                return
            if self._btn_orchestrator.clicked(pos):
                self._toggle_orchestrator()
                return
            if self._btn_congestion.clicked(pos):
                self._trigger_congestion_scenario()
                return
            for i, btn in enumerate(self._spawn_count_btns):
                if btn.clicked(pos):
                    self._spawn_count = btn._count
                    for b in self._spawn_count_btns:
                        b.active = (b._count == self._spawn_count)
                    return
            return

        if not self._in_viewport(sx, sy):
            return

        wx, wy = self.s2w(sx, sy)

        if self.mode == EditMode.ADD_INTER:
            # 교차로 배치 후 즉시 도로 연결 모드로 전환
            new_id = self.editor.add_intersection(wx, wy)
            self._new_intersections[new_id] = time.time()
            self._add_log(f"[편집] 교차로 '{new_id}' 배치 → 연결할 교차로(또는 빈 곳) 클릭")
            self._set_mode(EditMode.ADD_ROAD_B)
            self.road_start = new_id   # _set_mode 이후 설정

        elif self.mode == EditMode.ADD_ROAD_A:
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=55/self.cam_zoom)
            if nid:
                self.road_start = nid
                self._set_mode(EditMode.ADD_ROAD_B)
                self._add_log(f"[편집] 도로 시작: '{nid}'  → 끝 교차로 클릭")
            else:
                self._add_log("⚠ 파란 링으로 표시된 교차로를 클릭하세요")

        elif self.mode == EditMode.ADD_ROAD_B:
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=55/self.cam_zoom)
            if nid and nid != self.road_start:
                # 기존 교차로에 도로 연결
                ids = self.editor.add_road_between(self.road_start, nid)
                self._add_log(f"[편집] 도로 연결: '{self.road_start}'↔'{nid}' ({len(ids)}개)")
                self.road_start = None
                self._set_mode(EditMode.NORMAL)
            elif nid == self.road_start:
                self._add_log("⚠ 같은 교차로입니다. 다른 위치를 클릭하세요")
            else:
                # 빈 공간 클릭 → 새 교차로 생성 후 도로 연결, 체인 계속
                new_id = self.editor.add_intersection(wx, wy)
                self._new_intersections[new_id] = time.time()
                ids = self.editor.add_road_between(self.road_start, new_id)
                self._add_log(f"[편집] 새 교차로+도로: '{self.road_start}'→'{new_id}' ({len(ids)}개) → 계속 클릭")
                self._set_mode(EditMode.ADD_ROAD_B)
                self.road_start = new_id   # 새 교차로에서 계속 이어가기

        elif self.mode == EditMode.ADD_LANE:
            rid = self.editor.find_nearest_road(wx, wy, max_dist=20/self.cam_zoom)
            if rid:
                self.editor.add_lane_to_road(rid)
                self._add_log(f"[편집] {rid} 차선 추가")

        elif self.mode == EditMode.SPAWN:
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=50/self.cam_zoom)
            if nid:
                n = self.editor.spawn_burst(nid, count=10)
                self._add_log(f"[스폰] {nid}에서 {n}대 생성")

        elif self.mode == EditMode.EDIT_SIGNAL:
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=50/self.cam_zoom)
            if nid:
                self.signal_popup = _SignalPopup(nid, self.editor, self.W, self.H)

        elif self.mode == EditMode.EDIT_LEVEL:
            rid = self.editor.find_nearest_road(wx, wy, max_dist=20/self.cam_zoom)
            if rid:
                road = self.network.roads.get(rid)
                if road:
                    cur = getattr(road, 'level', 0)
                    new_level = {0: 1, 1: -1, -1: 0}[cur]
                    self.editor.set_road_level(rid, new_level)
                    _names = {0: '지면', 1: '고가도로', -1: '지하차도'}
                    self._add_log(f"[레벨] {rid} → {_names[new_level]}")

        elif self.mode == EditMode.EDIT_UTURN:
            # 교차로 클릭 → 유턴 허용 토글
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=50/self.cam_zoom)
            if nid:
                inter = self.network.intersections.get(nid)
                if inter:
                    inter.uturn_allowed = not getattr(inter, 'uturn_allowed', False)
                    state = "허용" if inter.uturn_allowed else "금지"
                    self._add_log(f"[유턴] {nid} → {state}")

        elif self.mode == EditMode.DELETE:
            nid = self.editor.find_nearest_intersection(wx, wy, max_dist=40/self.cam_zoom)
            if nid:
                self.editor.remove_intersection(nid)
                self._add_log(f"[삭제] 교차로 {nid} 제거")
                return
            rid = self.editor.find_nearest_road(wx, wy, max_dist=15/self.cam_zoom)
            if rid:
                self.editor.remove_road(rid)
                self._add_log(f"[삭제] 도로 {rid} 제거")

    def _update_hover(self, pos):
        sx, sy = pos
        # Panel buttons: always update hover regardless of viewport/panel split
        for btn in self._mode_btns:
            btn.handle(pos)
        self._btn_optimize.handle(pos)
        self._btn_spawn_all.handle(pos)
        self._btn_smart_spawn.handle(pos)
        self._btn_orchestrator.handle(pos)
        self._btn_congestion.handle(pos)
        for b in self._spawn_count_btns:
            b.handle(pos)
        if not self._in_viewport(sx, sy):
            self.hover_int = None
            self.hover_road = None
            return
        wx, wy = self.s2w(sx, sy)
        self.hover_int  = self.editor.find_nearest_intersection(wx, wy, 40/self.cam_zoom)
        self.hover_road = self.editor.find_nearest_road(wx, wy, 12/self.cam_zoom)

    def _set_mode(self, mode: EditMode):
        self.mode = mode
        self.road_start = None
        self.signal_popup = None
        for btn in self._mode_btns:
            btn.active = (btn._mode == mode)

    def _handle_opt_result(self, result: dict):
        winner   = result.get('winner', '?')
        results  = result.get('results', {})
        apply_fn = result.get('apply_fn')
        winner_pred = results.get(winner, {})
        before   = dict(self._opt_before or {})

        # 전략 설명 로그
        explanation = self.explainer.explain_choice(winner, results)
        for line in explanation.split('\n'):
            if line.strip():
                self._add_log(line)

        # 라이브 시뮬레이터에 적용
        if apply_fn:
            try:
                apply_fn(self.sim)
                tag = f"라운드 {self._opt_iteration}" if self._opt_loop_active else ""
                self._add_log(f"✅ [{winner}] 전략 적용 {tag}")
            except Exception as e:
                self._add_log(f"⚠ 전략 적용 실패: {e}")


        # 라운드 히스토리 기록 (연속 최적화 중일 때)
        if self._opt_loop_active:
            self._opt_history.append({
                'iteration':      self._opt_iteration,
                'winner':         winner,
                'all_results':    results,
                'metrics_before': before,
                'pred':           winner_pred,
                'sim_time':       self.sim.current_time,
            })
            # 전략이 효과를 나타낼 때까지 30 시뮬초 대기
            self._opt_check_sim_time = self.sim.current_time
            p_delay = winner_pred.get('delay', 0)
            self._add_log(f"  예측지체={p_delay:.1f}s  "
                          f"→ {self._opt_check_delay:.0f}s 후 효과 확인")

        # 배너용 보고서 갱신
        b_delay = before.get('delay', 0)
        b_queue = before.get('queue', 0)
        p_queue = winner_pred.get('queue', 0)
        clr     = winner_pred.get('cleared_pct', 0)
        self._opt_report = {
            'winner':   winner,
            'before':   before,
            'pred':     winner_pred,
            'all':      results,
            'sim_time': self.sim.current_time,
        }
        self._add_log(f"  전/예측 지체: {b_delay:.1f}→{winner_pred.get('delay',0):.1f}s  "
                      f"대기열: {b_queue:.1f}→{p_queue:.1f}  해소율: {clr:.0%}")

        self.opt_result = result
        self.opt_flash  = 8.0

    def _trigger_manual_optimization(self):
        """수동 최적화 버튼: 루프 시작 또는 중지."""
        if self._opt_loop_active:
            self._opt_loop_active = False
            self._opt_check_sim_time = -1.0
            self._add_log("[최적화] 사용자 중지")
            return
        if self.coord.is_busy():
            self._add_log("⚠ 코디네이터가 이미 실행 중입니다")
            return

        # 기준선 캡처
        stats = self.sim.get_simulation_stats()
        mh = stats.get('metrics', {})
        baseline = {
            'delay':      (mh.get('avg_delay') or [0.0])[-1],
            'queue':      (mh.get('avg_queue_length') or [0.0])[-1],
            'active':     stats['active_vehicles'],
            'throughput': stats['completed_vehicles'],
            'time':       self.sim.current_time,
        }
        self._opt_baseline = baseline
        self._opt_before   = dict(baseline)
        self._opt_loop_active  = True
        self._opt_iteration    = 0
        self._opt_history      = []
        self._opt_check_sim_time = -1.0
        self._opt_report_popup  = None

        self._add_log(f"▶ 연속 최적화 시작 — 최대 {self._opt_max_iter}라운드")
        self._add_log(f"  초기: 지체={baseline['delay']:.1f}s  "
                      f"대기열={baseline['queue']:.1f}대/교차로")
        self._run_next_opt_round()

    def _run_next_opt_round(self):
        """다음 최적화 라운드 실행."""
        self._opt_iteration += 1
        # 이번 라운드 시작 직전 지표 갱신
        stats = self.sim.get_simulation_stats()
        mh = stats.get('metrics', {})
        self._opt_before = {
            'delay':  (mh.get('avg_delay') or [0.0])[-1],
            'queue':  (mh.get('avg_queue_length') or [0.0])[-1],
            'active': stats['active_vehicles'],
            'throughput': stats['completed_vehicles'],
            'time':   self.sim.current_time,
        }
        events = list(self.cong_events)
        worst  = max(events, key=lambda e: e.severity) if events else None
        self._add_log(f"[라운드 {self._opt_iteration}/{self._opt_max_iter}] "
                      f"전략 평가 중... "
                      f"(현재 지체={self._opt_before['delay']:.1f}s "
                      f"대기열={self._opt_before['queue']:.1f})")
        self.coord.trigger_optimization({'events': events, 'worst': worst})

    def _check_opt_progress(self):
        """전략 효과 대기 후 해소 여부 판단 → 계속 or 종료."""
        stats = self.sim.get_simulation_stats()
        mh = stats.get('metrics', {})
        current = {
            'delay':      (mh.get('avg_delay') or [0.0])[-1],
            'queue':      (mh.get('avg_queue_length') or [0.0])[-1],
            'active':     stats['active_vehicles'],
            'throughput': stats['completed_vehicles'],
            'time':       self.sim.current_time,
        }
        resolved    = self._is_congestion_resolved(current)
        max_reached = self._opt_iteration >= self._opt_max_iter

        b = self._opt_baseline or {}
        self._add_log(f"[진행확인] 지체={current['delay']:.1f}s "
                      f"(초기 {b.get('delay', 0):.1f}s)  "
                      f"대기열={current['queue']:.1f}")

        if resolved or max_reached:
            reason = "체증 해소 완료" if resolved else f"최대 {self._opt_max_iter}라운드 도달"
            self._add_log(f"[최적화 완료] {reason}")
            self._opt_loop_active = False
            self._generate_full_opt_report(current, reason)
        else:
            self._run_next_opt_round()

    def _is_congestion_resolved(self, current: Dict) -> bool:
        baseline = self._opt_baseline
        if not baseline:
            return current.get('queue', 99) < 1.5
        q  = current.get('queue', 99)
        d  = current.get('delay', 99)
        bq = baseline.get('queue', 0)
        bd = baseline.get('delay', 0)
        if q < 1.5:
            return True
        if bd > 0 and d < bd * 0.30:
            return True
        if bq > 1 and q < bq * 0.20:
            return True
        return False

    def _generate_full_opt_report(self, final: Dict, reason: str):
        """연속 최적화 완료 보고서 생성 → 팝업 표시 + 파일 저장."""
        b = self._opt_baseline or {}
        bd = b.get('delay', 0)
        bq = b.get('queue', 0)
        fd = final.get('delay', 0)
        fq = final.get('queue', 0)
        ft = final.get('throughput', 0)
        d_imp = (bd - fd) / max(bd, 0.01) * 100
        q_imp = (bq - fq) / max(bq, 0.01) * 100

        L = []
        L.append(f"## 교통 최적화 종합 보고서")
        L.append(f"## 종료 사유: {reason}  (총 {self._opt_iteration}라운드)")
        L.append(f"## 시뮬레이션 시각: t={b.get('time',0):.0f}s → t={final.get('time',0):.0f}s")
        L.append("")
        L.append("▶ [1] 최적화 전 초기 상태")
        L.append(f"  • 평균 지체 시간: {bd:.1f}초")
        L.append(f"  • 교차로당 평균 대기열: {bq:.1f}대")
        L.append(f"  • 활성 차량: {b.get('active', 0)}대")
        L.append(f"  • 누적 처리 차량: {b.get('throughput', 0)}대")
        L.append("")

        _STRATEGY_REASON = {
            'Actuated':
                "【감응식 제어】 루프 검지기가 차량 유무를 실시간 감지, "
                "수요가 있는 방향에만 녹색을 부여하고 빈 방향은 건너뜀. "
                "교통량이 불균일하거나 시간대별 변동이 클 때 최대 효과.",
            'Heuristic':
                "【휴리스틱 적응형 제어】 대기열이 가장 긴 방향에 사이클의 75%를 집중 배분. "
                "규칙 기반 그리디 알고리즘으로 특정 방향에 체증이 몰릴 때 빠른 해소. "
                "계산 비용이 낮고 즉각 반응성이 높음.",
            'Fixed-Time 45s':
                "【고정주기 45초】 N/S 25s + E/W 20s 고정 사이클 반복 적용. "
                "모든 교차로에 동일 주기를 부여해 예측 가능하고 안정적. "
                "교통량 변화에 즉각 대응은 불가하나 균형 잡힌 기본 제어.",
            'Fixed-Time 60s':
                "【고정주기 60초】 N/S 33s + E/W 27s 고정 사이클. "
                "교통량이 많을 때 녹색 시간 여유를 늘려 처리량 향상. "
                "45s 대비 더 긴 여유로 고밀도 상황에 적합.",
            'Genetic Algorithm':
                "【유전 알고리즘】 신호 주기·분할 비율·오프셋을 염색체로 인코딩, "
                "선택(Selection)·교차(Crossover)·변이(Mutation)로 세대를 거쳐 최적해 탐색. "
                "계산량이 크지만 비선형 복잡 조합에서 전역 최적점 발견 가능.",
        }

        for rec in self._opt_history:
            it = rec['iteration']
            w  = rec['winner']
            pred = rec.get('pred', {})
            mb   = rec.get('metrics_before', {})
            all_r = rec.get('all_results', {})

            L.append(f"▶ [라운드 {it}] 채택 전략: {w}")
            reason_txt = _STRATEGY_REASON.get(w, "최저 평균 지체 전략 선택")
            L.append(f"  • 선택 이유: {reason_txt}")
            L.append(f"  • 적용 전 지체: {mb.get('delay', 0):.1f}s  "
                     f"대기열: {mb.get('queue', 0):.1f}")
            L.append(f"  • shadow sim 예측 지체: {pred.get('delay', 0):.1f}s  "
                     f"해소율: {pred.get('cleared_pct', 0):.0%}")

            if all_r:
                sorted_r = sorted(all_r.items(),
                                  key=lambda x: x[1].get('delay', 999))
                compare = "  /  ".join(
                    f"{s} {d.get('delay',0):.0f}s" for s, d in sorted_r)
                L.append(f"  • 전략 비교(지체순): {compare}")
            L.append("")

        L.append("▶ [최종 결과]")
        d_sym = "▼" if fd < bd else "▲"
        q_sym = "▼" if fq < bq else "▲"
        L.append(f"  • 평균 지체: {bd:.1f}s → {fd:.1f}s  "
                 f"({d_sym}{abs(d_imp):.0f}% 변화)")
        L.append(f"  • 교차로당 대기열: {bq:.1f} → {fq:.1f}대  "
                 f"({q_sym}{abs(q_imp):.0f}% 변화)")
        L.append(f"  • 총 처리 차량: {ft}대")
        L.append("")
        if fd < bd * 0.40:
            L.append("  ✅ 지체 60% 이상 감소 — 교통 흐름이 크게 개선되었습니다.")
        elif fd < bd * 0.70:
            L.append("  ✅ 지체 30~60% 감소 — 유의미한 개선이 달성되었습니다.")
        elif fd < bd * 0.90:
            L.append("  ⚠ 지체 10~30% 감소 — 부분 개선. 차량 추가 투입 or 도로 확장 고려.")
        else:
            L.append("  ❌ 개선 제한적 — 도로 용량 부족 또는 차량 과포화 상태입니다.")

        # 파일 저장
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            '..', 'opt_report.txt')
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(L))
            self._add_log(f"[보고서] 저장: opt_report.txt")
        except Exception as e:
            self._add_log(f"[보고서] 파일 저장 실패: {e}")

        self._opt_report_popup = _OptReportPopup(L, self.W, self.H)

    def _time_until_green(self, tl, direction: str) -> float:
        """방향 d가 다음 GREEN이 될 때까지 남은 시뮬 초. 현재 GREEN이면 잔여 녹색 시간."""
        if not tl.phases:
            return 0.0
        ci = tl.current_phase_index
        t  = tl.time_in_current_phase
        Y  = config.YELLOW_TIME
        AR = config.ALL_RED_TIME
        phase = tl.phases[ci]
        pd = phase.duration

        if direction in phase.green_directions and t < pd:
            return pd - t   # 현재 GREEN — 잔여 녹색 시간

        # 현재 페이즈가 끝날 때까지 남은 시간
        acc = max(0.0, pd + Y + AR - t)
        # 이후 페이즈를 순서대로 탐색
        for j in range(1, len(tl.phases) + 1):
            ni = (ci + j) % len(tl.phases)
            np_p = tl.phases[ni]
            if direction in np_p.green_directions:
                return acc   # 이 페이즈 시작 = GREEN 전환 시각
            acc += np_p.duration + Y + AR
        return 0.0

    def _spawn_all_intersections(self, count: int):
        """경계 교차로에서 차량 스폰 (내부 교차로 X)."""
        from simulation.vehicle import VehicleGenerator
        gen = VehicleGenerator(self.network, 100, seed=None)
        boundary = gen.find_boundary_intersections()
        if not boundary:
            boundary = list(self.network.intersections.keys())
        total = 0
        for int_id in boundary:
            total += self.editor.spawn_burst(int_id, count=count)
        self._add_log(f"[경계스폰] {len(boundary)}개 경계 교차로 × {count}대 = {total}대 생성")

    def _smart_spawn_all(self):
        """도로 위에 차량을 균등 분산 배치 (30% 밀도, 겹침 없음)."""
        if not self.network.roads:
            self._add_log("[도로채우기] 도로가 없습니다")
            return
        total = self.editor.fill_roads(density=0.30)
        self._add_log(f"[도로채우기] {total}대 도로 위 배치 완료 (밀도 30%)")

    def _add_log(self, text: str):
        """Prepend to agent log (newest first)."""
        ts = f"{self.sim.current_time:6.1f}s"
        for line in reversed(text.split('\n')):
            if line.strip():
                self.agent_log.insert(0, f"[{ts}] {line}")
        while len(self.agent_log) > self.MAX_LOG:
            self.agent_log.pop()

    def _toggle_orchestrator(self):
        """멀티에이전트 오케스트레이터 ON/OFF 토글."""
        if not self._orchestrator_enabled:
            self.sim.enable_multi_agent_orchestration()
            self._orchestrator_enabled = True
            self._btn_orchestrator.label = "오케스트레이터 OFF"
            self._btn_orchestrator.active = True
            self._add_log("[오케스트레이터] 활성화 — 교차로별 에이전트 배치 완료")
        else:
            self.sim.disable_multi_agent_orchestration()
            self._orchestrator_enabled = False
            self._btn_orchestrator.label = "오케스트레이터 ON"
            self._btn_orchestrator.active = False
            self._add_log("[오케스트레이터] 비활성화")

    def _trigger_congestion_scenario(self):
        """
        정체상황연출: 화면 중심 550m 영역에만 40% 밀도 사전배치 + 1800대/h 유입.
        배경 1000m 네트워크는 긴 경로 라우팅에 활용 (연산은 LOD로 절감).
        """
        from simulation.osm_importer import METERS_TO_WORLD
        CONGESTION_SPAWN_RATE  = 1800   # 대/h
        CONGESTION_DENSITY     = 0.4    # 도로 사전배치 밀도
        SEED_RADIUS_M          = 550    # 화면 중심에서 사전배치할 반경 (m)

        def _clear_all_vehicles():
            for road in self.sim.network.roads.values():
                for lane in road.lanes:
                    lane.vehicles.clear()
            self.sim.all_vehicles.clear()
            self.sim.completed_vehicles.clear()

        if not self._congestion_active:
            _clear_all_vehicles()
            # 차량 생성기 초기화 (초기배치는 수동으로)
            self.sim.setup_vehicle_generation(
                CONGESTION_SPAWN_RATE, 'uniform', initial_density=0.0
            )
            # 화면 중심 550m 이내 도로만 사전배치 → 연산 부담 최소화
            seed_r_w = SEED_RADIUS_M * METERS_TO_WORLD
            init_vehicles = self.sim.vehicle_generator.fill_roads(
                CONGESTION_DENSITY, self.sim.current_time,
                center_xy=(self.cam_x, self.cam_y),
                radius_w=seed_r_w,
            )
            # 빨간/황색 신호 앞 차량 즉시 정차 (첫 스텝 신호 무시 교차로 진입 방지)
            self.sim._correct_signal_speeds(init_vehicles)
            self.sim.all_vehicles.extend(init_vehicles)
            n_init = len(self.sim.all_vehicles)
            self._congestion_active = True
            self._btn_congestion.label = "■ 정체연출 중지"
            self._btn_congestion.active = True
            self._add_log(
                f"[정체연출] {n_init}대 사전배치(중심 {SEED_RADIUS_M}m) "
                f"+ {CONGESTION_SPAWN_RATE}대/h — 정체 연출 시작"
            )
        else:
            _clear_all_vehicles()
            self.sim.setup_vehicle_generation(1200, 'uniform', initial_density=0.0)
            self._congestion_active = False
            self._btn_congestion.label = "정체상황연출"
            self._btn_congestion.active = False
            self._add_log("[정체연출] 해제 — 차량 초기화, 기본 1200대/h 복귀")

    # ──────────────────────────────────────────────────────────────────────────
    # 렌더링
    # ──────────────────────────────────────────────────────────────────────────

    def _draw(self):
        self.screen.fill(C_BG)
        self._clip_viewport()
        self._draw_roads(-1)         # 지하차도 (가장 아래)
        self._draw_roads(0)          # 지면 도로
        self._draw_intersections()   # 교차로 아스팔트 (지면 위)
        # _draw_bus_stops() 제거 — 노랑 네모 마커가 혼란 유발
        self._draw_signal_lights()   # 신호등 (교차로 위)
        self._draw_roads(1)          # 고가도로 (교차로 위로 올라감)
        self._draw_vehicles()        # 차량 (모든 것 위)
        self._draw_edit_overlays()   # 편집 힌트 (최상위)
        self.screen.set_clip(None)
        self._draw_top_bar()
        self._draw_panel()
        self._draw_banners()
        self._draw_osm_overlay()
        if self.signal_popup:
            self.signal_popup.draw(self.screen, self.font, self.font_sm, self.font_md)
        if self._opt_report_popup:
            self._opt_report_popup.draw(
                self.screen, self.font, self.font_sm, self.font_md)
        pygame.display.flip()

    def _clip_viewport(self):
        self.screen.set_clip(pygame.Rect(self.vp_x, self.vp_y, self.vp_w, self.vp_h))

    # ── 렌더링 헬퍼 ─────────────────────────────────────────────────────────────

    def _get_road_perp(self, road):
        """도로 방향 단위벡터(ux,uy)와 우측 직교벡터(rx,ry) 반환.
        pygame y-down 좌표에서 rx,ry는 진행방향 우측(우핸들 차선 방향)."""
        fi = self.network.intersections.get(road.from_intersection_id)
        ti = self.network.intersections.get(road.to_intersection_id)
        if fi is None or ti is None:
            return 1.0, 0.0, 0.0, 1.0
        dx = ti.x - fi.x
        dy = ti.y - fi.y
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        rx, ry = -uy, ux  # 우측 직교벡터 (pygame y-down에서 우핸들 차선 우측)
        return ux, uy, rx, ry

    def _draw_dashed_line(self, p1, p2, color, width=1, dash=8, gap=6):
        """점선 그리기."""
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        total = math.hypot(dx, dy)
        if total < 1:
            return
        ux, uy = dx / total, dy / total
        pos = 0.0
        drawing = True
        while pos < total:
            seg = dash if drawing else gap
            end = min(pos + seg, total)
            if drawing:
                pygame.draw.line(self.screen, color,
                                 (int(p1[0] + ux * pos), int(p1[1] + uy * pos)),
                                 (int(p1[0] + ux * end), int(p1[1] + uy * end)),
                                 width)
            pos += seg
            drawing = not drawing

    def _get_vehicle_render_pos(self, vehicle):
        """차선 오프셋을 반영한 차량의 월드 좌표 반환.
        위치 계산은 항상 실제 도로 기하학 기준 — heading_rad는 차량 회전 그리기에만 사용."""
        road = vehicle.current_road
        if road is None:
            return vehicle.x, vehicle.y
        fi = self.network.intersections.get(road.from_intersection_id)
        ti = self.network.intersections.get(road.to_intersection_id)
        if fi is None or ti is None:
            return vehicle.x, vehicle.y
        n = len(road.lanes)
        if n == 0:
            return vehicle.x, vehicle.y

        # 도로 실제 기하학 기준 우측 직교벡터 (회전 중에도 항상 정확한 차선 위치)
        _, _, rx, ry = self._get_road_perp(road)

        # 차선변경 중이면 중간 위치로 보간
        if vehicle.is_lane_changing:
            t = min(1.0, vehicle.lateral_progress)
            eff = vehicle.lane_index + (vehicle.target_lane_index - vehicle.lane_index) * t
        else:
            eff = float(vehicle.lane_index)
        offset = (eff + 0.5) * config.LANE_WIDTH
        # 정류장 만(bay) 정차 버스: 본선 우측 밖으로 치우쳐 표시 (뒤 차량이 옆으로 통과)
        if getattr(vehicle, '_in_bus_bay', False):
            offset += config.LANE_WIDTH * 0.85
        return vehicle.x + rx * offset, vehicle.y + ry * offset

    def _get_road_angle_rad(self, road) -> float:
        """도로 진행 방향 각도 (라디안)."""
        fi = self.network.intersections.get(road.from_intersection_id)
        ti = self.network.intersections.get(road.to_intersection_id)
        if fi is None or ti is None:
            return 0.0
        return math.atan2(ti.y - fi.y, ti.x - fi.x)

    def _draw_car(self, sx: float, sy: float, angle_rad: float,
                  length_px: int, width_px: int, vtype: str,
                  brake_lights: bool = False, turn_signal: str = ''):
        """탑뷰 자동차 모양 그리기 (차종별 색상, 앞유리, 헤드라이트, 브레이크등)."""
        cos_a = math.cos(angle_rad)
        sin_a = math.sin(angle_rad)
        hl = length_px / 2
        hw = width_px / 2

        def rot(x, y):
            return (int(sx + x * cos_a - y * sin_a),
                    int(sy + x * sin_a + y * cos_a))

        # 차종별 차체 색상 (서울 버스 색: 파란색)
        body_colors = {
            'car':   (42, 82, 165),   # 진파랑
            'bus':   (0, 70, 180),    # 서울 간선버스 파란색
            'truck': (148, 72, 18),   # 진갈색
        }
        body_c = body_colors.get(vtype, (55, 88, 150))
        roof_c = (min(body_c[0]+45, 255), min(body_c[1]+45, 255), min(body_c[2]+45, 255))

        # 그림자 (1px 오프셋)
        shadow = [rot(-hl+1, -hw+1), rot(-hl+1, hw+1), rot(hl+1, hw+1), rot(hl+1, -hw+1)]
        pygame.draw.polygon(self.screen, (18, 20, 28), shadow)

        # 차체
        body = [rot(-hl, -hw), rot(-hl, hw), rot(hl, hw), rot(hl, -hw)]
        pygame.draw.polygon(self.screen, body_c, body)

        # 루프 (밝은 중앙부)
        if length_px >= 10:
            roof = [rot(-hl*0.55, -hw*0.62), rot(-hl*0.55, hw*0.62),
                    rot(hl*0.45, hw*0.62),  rot(hl*0.45, -hw*0.62)]
            pygame.draw.polygon(self.screen, roof_c, roof)

        # 앞유리 (밝은 하늘색)
        if length_px >= 10:
            ws = [rot(hl*0.28, -hw*0.58), rot(hl*0.28, hw*0.58),
                  rot(hl*0.78, hw*0.58),  rot(hl*0.78, -hw*0.58)]
            pygame.draw.polygon(self.screen, (148, 205, 242), ws)

        # 뒷유리 (약간 작음)
        if length_px >= 12:
            rw = [rot(-hl*0.65, -hw*0.52), rot(-hl*0.65, hw*0.52),
                  rot(-hl*0.22, hw*0.52),  rot(-hl*0.22, -hw*0.52)]
            pygame.draw.polygon(self.screen, (118, 175, 215), rw)

        # 차체 외곽선
        pygame.draw.polygon(self.screen, (14, 16, 24), body, 1)

        # 헤드라이트 (앞 양쪽 흰불)
        if length_px >= 12:
            hl_r = max(1, width_px // 6)
            pygame.draw.circle(self.screen, (255, 255, 210), rot(hl - 1, -hw*0.65), hl_r)
            pygame.draw.circle(self.screen, (255, 255, 210), rot(hl - 1,  hw*0.65), hl_r)

        # 테일라이트 (뒤 양쪽)
        if length_px >= 10:
            tl_r = max(1, width_px // 6)
            tl_c = (245, 28, 28) if brake_lights else (110, 0, 0)
            pygame.draw.circle(self.screen, tl_c, rot(-hl + 1, -hw*0.65), tl_r)
            pygame.draw.circle(self.screen, tl_c, rot(-hl + 1,  hw*0.65), tl_r)

        # 방향지시등 (앰버)
        if length_px >= 13:
            ts_r = max(2, width_px // 5)
            if turn_signal == 'L':
                pygame.draw.circle(self.screen, (255, 185, 0), rot(hl*0.38, -hw), ts_r)
            elif turn_signal == 'R':
                pygame.draw.circle(self.screen, (255, 185, 0), rot(hl*0.38,  hw), ts_r)

    # ── 도로 렌더링 ──────────────────────────────────────────────────────────────

    def _draw_roads(self, level: int = 0):
        """다차선 도로 폴리곤 + 차선 마킹 렌더링 (레벨 필터링)."""
        for road_id, road in self.network.roads.items():
            if getattr(road, 'level', 0) != level:
                continue
            fi = self.network.intersections.get(road.from_intersection_id)
            ti = self.network.intersections.get(road.to_intersection_id)
            if fi is None or ti is None:
                continue
            p1s = self.w2s(fi.x, fi.y)
            p2s = self.w2s(ti.x, ti.y)
            if not self._visible(p1s) and not self._visible(p2s):
                continue

            n_lanes = len(road.lanes)
            road_w = n_lanes * config.LANE_WIDTH
            _, _, rx, ry = self._get_road_perp(road)

            # ── 레벨별 도로 색상 ─────────────────────────────────────────────────
            # 고가(1): 황토색 — 지면 회색과 명확히 구분, 실제 고가도로 콘크리트 느낌
            # 지하(-1): 짙은 남색 — 터널 내부 어두운 환경
            # 지면(0): 기본 회색
            if level == 1:
                road_color = (200, 170, 80) if road_id == self.hover_road else (175, 148, 62)
            elif level == -1:
                road_color = (60, 65, 90) if road_id == self.hover_road else (35, 38, 58)
            elif self.show_heatmap:
                road_color = _heat_color(self.heatmap.get(road_id, 0.0))
            elif road_id == self.hover_road:
                road_color = C_ROAD_HOVER
            else:
                road_color = C_ROAD

            corners = [
                self.w2s(fi.x,            fi.y),
                self.w2s(fi.x + rx*road_w, fi.y + ry*road_w),
                self.w2s(ti.x + rx*road_w, ti.y + ry*road_w),
                self.w2s(ti.x,            ti.y),
            ]

            # 고가도로: 진한 그림자(두께 6px) → 입체감 + 명확한 구분
            if level == 1:
                shadow = [(x + 6, y + 6) for x, y in corners]
                pygame.draw.polygon(self.screen, (10, 8, 4), shadow)
            # 지하차도: 외곽 테두리만 먼저 그려 터널 느낌
            elif level == -1:
                outer = [(x - 2, y - 2) for x, y in corners]
                pygame.draw.polygon(self.screen, (80, 200, 180), outer)

            pygame.draw.polygon(self.screen, road_color, corners)

            # 레벨 텍스트 라벨 제거 — 색상(황토/남색)으로 충분히 구분됨

            if self.cam_zoom < 0.25:
                # 저줌: 테두리 색으로 레벨 강조 후 skip
                if level == 1:
                    pygame.draw.polygon(self.screen, (220, 190, 60), corners, 2)
                elif level == -1:
                    pygame.draw.polygon(self.screen, (80, 200, 180), corners, 2)
                continue

            # ── 가장자리 / 가드레일 ──────────────────────────────────────────────
            if level == 1:     # 고가 — 황색 가드레일 (실도로 안전펜스 색)
                pygame.draw.line(self.screen, (240, 210, 60), corners[0], corners[3], 2)
                pygame.draw.line(self.screen, (240, 210, 60), corners[1], corners[2], 2)
            elif level == -1:  # 지하 — 청록 테두리 (터널 벽)
                pygame.draw.polygon(self.screen, (80, 200, 180), corners, 2)
                pw = max(2, int(3 * self.cam_zoom))
                pygame.draw.line(self.screen, (80, 200, 180), corners[0], corners[1], pw)
                pygame.draw.line(self.screen, (80, 200, 180), corners[3], corners[2], pw)
            else:              # 지면 — 기본 가장자리
                edge_c = (150, 155, 165)
                pygame.draw.line(self.screen, edge_c, corners[0], corners[3], 1)
                pygame.draw.line(self.screen, edge_c, corners[1], corners[2], 1)

            # ── 버스 전용차로 오버레이 (파란 반투명 스트라이프) ─────────────────
            if level == 0 and self.cam_zoom >= 0.25:
                for li, lane in enumerate(road.lanes):
                    lt = getattr(lane, 'lane_type', 'general')
                    if lt == 'bus':
                        stripe_color = getattr(config, 'COLOR_BUS_LANE', (0, 60, 180))
                    elif lt == 'mixed':
                        stripe_color = getattr(config, 'COLOR_BUS_LANE_ALT', (220, 120, 0))
                    else:
                        continue
                    lw0 = li * config.LANE_WIDTH
                    lw1 = (li + 1) * config.LANE_WIDTH
                    stripe = [
                        self.w2s(fi.x + rx*lw0, fi.y + ry*lw0),
                        self.w2s(fi.x + rx*lw1, fi.y + ry*lw1),
                        self.w2s(ti.x + rx*lw1, ti.y + ry*lw1),
                        self.w2s(ti.x + rx*lw0, ti.y + ry*lw0),
                    ]
                    # 반투명 효과: 별도 Surface에 그린 뒤 blit
                    s_surf = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
                    pygame.draw.polygon(s_surf, (*stripe_color, 80), stripe)
                    self.screen.blit(s_surf, (0, 0))

            # ── 차선 점선 ────────────────────────────────────────────────────────
            if self.cam_zoom >= 0.4 and n_lanes > 1:
                if level == 1:
                    lane_c = (200, 175, 80)
                elif level == -1:
                    lane_c = (60, 120, 115)
                else:
                    lane_c = (190, 195, 200)
                for i in range(1, n_lanes):
                    ow = i * config.LANE_WIDTH
                    lp1 = self.w2s(fi.x + rx*ow, fi.y + ry*ow)
                    lp2 = self.w2s(ti.x + rx*ow, ti.y + ry*ow)
                    self._draw_dashed_line(lp1, lp2, lane_c, 1, dash=7, gap=9)

            # ── 방향 화살표 ──────────────────────────────────────────────────────
            if self.cam_zoom >= 0.55:
                mid_off = (0.5 + (n_lanes - 1) * 0.5) * config.LANE_WIDTH
                mwx = (fi.x + ti.x) / 2 + rx * mid_off
                mwy = (fi.y + ti.y) / 2 + ry * mid_off
                mx, my = self.w2s(mwx, mwy)
                dx = p2s[0] - p1s[0]
                dy = p2s[1] - p1s[1]
                dlen = math.hypot(dx, dy) or 1
                adx, ady = dx / dlen * 6, dy / dlen * 6
                arr_c = (240, 210, 60) if level == 1 else (80, 200, 180) if level == -1 else (165, 170, 180)
                pygame.draw.polygon(self.screen, arr_c, [
                    (mx + adx, my + ady),
                    (mx - ady * 0.5 - adx * 0.5, my + adx * 0.5 - ady * 0.5),
                    (mx + ady * 0.5 - adx * 0.5, my - adx * 0.5 - ady * 0.5),
                ])

    # ── 차량 렌더링 ──────────────────────────────────────────────────────────────

    def _get_overlapping_vehicle_ids(self) -> set:
        """물리적 겹침(버그 상태) 차량 ID 세트: 같은 차선에서 차체가 실제로 겹치는 경우."""
        overlap_ids = set()
        for road in self.sim.network.roads.values():
            road_len_m = road.length / config.WORLD_SCALE
            for lane in road.lanes:
                on_road = sorted(
                    [v for v in lane.vehicles if v.current_road is road],
                    key=lambda v: v.road_progress
                )
                for i in range(len(on_road) - 1):
                    v1, v2 = on_road[i], on_road[i + 1]
                    gap = ((v2.road_progress - v1.road_progress) * road_len_m
                           - v1.length * 0.5 - v2.length * 0.5)
                    if gap < -0.5:  # 0.5m 미만 일시적 겹침은 정상 교정 범위 — 무시
                        overlap_ids.add(v1.vehicle_id)
                        overlap_ids.add(v2.vehicle_id)
        return overlap_ids

    def _draw_vehicles(self):
        """차선 내 정확한 위치에 방향 있는 자동차 렌더링 (레벨 순서 보장).

        시각적 구분 규칙:
          - 지하차도 (level=-1): 어두운 점 + 점선 원 → '지하 터널 내부' 직관적 표시
          - 고가도로 (level=+1): 차량 아래 그림자 + 황금색 테두리 → '고가 위' 직관적 표시
          - 동일 레벨 물리 겹침 (버그): 빨간 원 경고 표시
          - 우회전 텔레포트 은닉 (render_hidden): 건너뜀
        """
        import math as _math

        def _vlevel(v):
            return getattr(v.current_road, 'level', 0) if v.current_road else 0

        # 물리 겹침 차량 세트 (같은 도로·차선에서 차체 겹침 = 시뮬레이터 버그)
        _overlap_ids = self._get_overlapping_vehicle_ids()

        for v in sorted(self.sim.all_vehicles, key=_vlevel):
            # 우회전 텔레포트 은닉 차량 건너뜀
            if getattr(v, 'render_hidden', False):
                continue

            road = v.current_road
            v_level = getattr(road, 'level', 0) if road else 0

            if road is not None:
                wx, wy = self._get_vehicle_render_pos(v)
            else:
                wx, wy = v.x, v.y
            sx, sy = self.w2s(wx, wy)
            if not self._visible((sx, sy)):
                continue

            # 절대 속도 기준 (IDM_DESIRED_SPEED 기준) → 정체·자유흐름이 색으로 뚜렷하게 구분
            spd_ratio = min(v.speed / max(config.IDM_DESIRED_SPEED, 0.01), 1.0)

            # ── 지하차도 차량 ─────────────────────────────────────────────────
            if v_level == -1:
                # 어두운 중심점 + 점선 원 → '터널 안 차량' 직관적 표시
                r_dot = max(3, int(4 * self.cam_zoom))
                c_dot = (50, 140, 130) if spd_ratio > 0.3 else (110, 45, 45)
                pygame.draw.circle(self.screen, c_dot, (int(sx), int(sy)), r_dot)
                r_ring = max(6, int(8 * self.cam_zoom))
                for seg in range(8):
                    if seg % 2 == 0:
                        a1 = _math.pi * 2 * seg / 8
                        a2 = _math.pi * 2 * (seg + 1) / 8
                        p1 = (int(sx + _math.cos(a1) * r_ring),
                              int(sy + _math.sin(a1) * r_ring))
                        p2 = (int(sx + _math.cos(a2) * r_ring),
                              int(sy + _math.sin(a2) * r_ring))
                        pygame.draw.line(self.screen, (160, 210, 205), p1, p2, 1)
                continue

            # 낮은 줌: 컬러 점으로 간략 렌더링
            if self.cam_zoom < 0.32:
                c = (C_VEH_FAST if spd_ratio > 0.6 else
                     C_VEH_MID  if spd_ratio > 0.2 else C_VEH_SLOW)
                r_pt = max(2, int(2.5 * self.cam_zoom + 0.5))
                pygame.draw.circle(self.screen, c, (int(sx), int(sy)), r_pt)
                # 고가도로: 간략 렌더에서도 황금 테두리
                if v_level == 1:
                    pygame.draw.circle(self.screen, (255, 210, 0),
                                       (int(sx), int(sy)), r_pt + 2, 1)
                continue

            # 부드러운 회전 헤딩 사용 (순간 방향전환 깜빡임 방지)
            angle_rad = getattr(v, 'heading_rad', None)
            if angle_rad is None:
                angle_rad = (self._get_road_angle_rad(v.current_road)
                             if v.current_road else 0.0)
            car_len = max(10, int(v.length * self.cam_zoom * 2.0))
            car_wid = max(5,  int(v.width  * self.cam_zoom * 1.5))
            brake_on = (spd_ratio < 0.1 and v.speed < 0.2)

            # ── 고가도로 차량: 그림자 + 황금 테두리 → '다리 위' 직관적 표시 ──
            if v_level == 1:
                sh = max(2, int(3 * self.cam_zoom))
                self._draw_car(sx + sh, sy + sh, angle_rad, car_len, car_wid,
                               getattr(v, 'vehicle_type', 'car'))
                self._draw_car(sx, sy, angle_rad, car_len, car_wid,
                               getattr(v, 'vehicle_type', 'car'),
                               brake_lights=brake_on,
                               turn_signal=getattr(v, 'turn_signal', ''))
                # 황금색 테두리
                cos_a = _math.cos(angle_rad); sin_a = _math.sin(angle_rad)
                hl = car_len / 2; hw = car_wid / 2
                bp = [
                    (int(sx - hl*cos_a + hw*sin_a), int(sy - hl*sin_a - hw*cos_a)),
                    (int(sx - hl*cos_a - hw*sin_a), int(sy - hl*sin_a + hw*cos_a)),
                    (int(sx + hl*cos_a - hw*sin_a), int(sy + hl*sin_a + hw*cos_a)),
                    (int(sx + hl*cos_a + hw*sin_a), int(sy + hl*sin_a - hw*cos_a)),
                ]
                pygame.draw.polygon(self.screen, (255, 210, 0), bp, 2)
                continue

            # ── 일반 지상 차량 렌더링 ──────────────────────────────────────────
            self._draw_car(sx, sy, angle_rad, car_len, car_wid,
                           getattr(v, 'vehicle_type', 'car'),
                           brake_lights=brake_on,
                           turn_signal=getattr(v, 'turn_signal', ''))

            # ── 물리 겹침 경고 (동일 레벨 버그) ───────────────────────────────
            if v.vehicle_id in _overlap_ids:
                warn_r = max(car_len, car_wid) // 2 + 4
                pygame.draw.circle(self.screen, (255, 30, 30),
                                   (int(sx), int(sy)), warn_r, 2)

    # ── 교차로 렌더링 ────────────────────────────────────────────────────────────

    def _get_intersection_box(self, int_id: str) -> int:
        """교차로 최대 차선 폭 기반 반경(px) — 신호등 위치 계산용."""
        max_lanes = 1
        for road in self.network.roads.values():
            if road.from_intersection_id == int_id or road.to_intersection_id == int_id:
                max_lanes = max(max_lanes, len(road.lanes))
        return max(8, int(max_lanes * config.LANE_WIDTH * self.cam_zoom))

    def _intersection_poly(self, int_id: str, inter):
        """도로 발자국 볼록 껍질로 교차로 폴리곤 계산 (스크린 좌표)."""
        world_pts = []
        px, py = inter.x, inter.y

        for road in self.network.roads.values():
            is_from = (road.from_intersection_id == int_id)
            is_to   = (road.to_intersection_id   == int_id)
            if not (is_from or is_to):
                continue
            fi = self.network.intersections.get(road.from_intersection_id)
            ti = self.network.intersections.get(road.to_intersection_id)
            if fi is None or ti is None:
                continue

            n = len(road.lanes)
            road_w = n * config.LANE_WIDTH
            ux, uy, rx, ry = self._get_road_perp(road)
            # 도로 방향으로 교차로 안쪽까지 연장 (road_w * 0.7)
            ext = road_w * 0.7

            if is_from:
                # P 에서 출발하는 도로: P 뒤쪽(교차로 중심 방향)으로 연장
                ex, ey = -ux * ext, -uy * ext
            else:
                # P 에 도착하는 도로: P 앞쪽(진행 방향)으로 연장
                ex, ey = ux * ext, uy * ext

            world_pts += [
                (px,                py),
                (px + road_w*rx,    py + road_w*ry),
                (px + ex,           py + ey),
                (px + road_w*rx+ex, py + road_w*ry+ey),
            ]

        if len(world_pts) < 3:
            r = config.LANE_WIDTH * 2
            world_pts = [(px-r,py-r),(px+r,py-r),(px+r,py+r),(px-r,py+r)]

        screen_pts = [self.w2s(wx, wy) for wx, wy in world_pts]
        hull = _convex_hull_2d(screen_pts)
        return hull if len(hull) >= 3 else screen_pts

    def _draw_bus_stops(self):
        """버스 정류장 노란 사각형 마커 렌더링 (줌 0.3 이상에서만)."""
        if self.cam_zoom < 0.3:
            return
        stop_color = getattr(config, 'COLOR_BUS_STOP', (255, 200, 0))
        for road in self.network.roads.values():
            if getattr(road, 'level', 0) != 0:
                continue
            fi = self.network.intersections.get(road.from_intersection_id)
            ti = self.network.intersections.get(road.to_intersection_id)
            if fi is None or ti is None:
                continue
            _, _, rx, ry = self._get_road_perp(road)

            for li, lane in enumerate(road.lanes):
                for stop in getattr(lane, 'bus_stops', []):
                    # 정류장 월드 좌표
                    t = stop.progress
                    wx = fi.x + (ti.x - fi.x) * t + rx * (li + 0.5) * config.LANE_WIDTH
                    wy = fi.y + (ti.y - fi.y) * t + ry * (li + 0.5) * config.LANE_WIDTH
                    sx, sy = self.w2s(wx, wy)
                    if not self._visible((sx, sy)):
                        continue
                    r = max(4, int(6 * self.cam_zoom))
                    pygame.draw.rect(self.screen, stop_color,
                                     (sx - r, sy - r, r * 2, r * 2))
                    pygame.draw.rect(self.screen, (200, 150, 0),
                                     (sx - r, sy - r, r * 2, r * 2), 1)
                    # 정차 중 버스 있으면 진한 주황 표시
                    if stop.is_occupied() and self.cam_zoom >= 0.5:
                        pygame.draw.circle(self.screen, (255, 100, 0),
                                           (sx, sy), r + 3, 2)

    def _draw_intersections(self):
        """교차로를 도로 방향에 맞는 볼록 껍질 폴리곤으로 렌더링."""
        for int_id, inter in self.network.intersections.items():
            sx, sy = self.w2s(inter.x, inter.y)
            if not self._visible((sx, sy)):
                continue

            if int_id == self.hover_int:
                fill = (100, 105, 118)
                border = C_ACCENT
                bw = 2
            elif self.road_start == int_id:
                fill = (100, 118, 80)
                border = C_INTER_SEL
                bw = 2
            else:
                fill = C_ROAD
                border = (100, 104, 112)
                bw = 1

            poly = self._intersection_poly(int_id, inter)
            pygame.draw.polygon(self.screen, fill, poly)
            pygame.draw.polygon(self.screen, border, poly, bw)

            # 유턴 허용 구간: 청록 원 + "U" 표시
            if getattr(inter, 'uturn_allowed', False):
                import math as _math
                box_h = self._get_intersection_box(int_id)
                ur = max(8, int(box_h * 0.85))
                # 반투명 청록 원
                pygame.draw.circle(self.screen, (0, 200, 180), (int(sx), int(sy)), ur, 2)
                # U자형 호 (3/4 원호 = 270도)
                if self.cam_zoom >= 0.35:
                    for ang_deg in range(45, 315, 12):
                        a1 = _math.radians(ang_deg)
                        a2 = _math.radians(ang_deg + 12)
                        p1 = (int(sx + _math.cos(a1) * ur * 0.6),
                              int(sy + _math.sin(a1) * ur * 0.6))
                        p2 = (int(sx + _math.cos(a2) * ur * 0.6),
                              int(sy + _math.sin(a2) * ur * 0.6))
                        pygame.draw.line(self.screen, (0, 220, 200), p1, p2, 2)
                    # 화살표 끝
                    ax = int(sx + _math.cos(_math.radians(315)) * ur * 0.6)
                    ay = int(sy + _math.sin(_math.radians(315)) * ur * 0.6)
                    pygame.draw.polygon(self.screen, (0, 220, 200), [
                        (ax, ay), (ax - 4, ay - 6), (ax + 4, ay - 6)
                    ])
                if self.cam_zoom >= 0.55:
                    ulbl = self.font_sm.render("U턴", True, (0, 230, 210))
                    self.screen.blit(ulbl, (sx - ulbl.get_width() // 2,
                                           sy - ulbl.get_height() // 2 - ur - 2))

            # ID 레이블 (줌 0.65 이상)
            box_h2 = self._get_intersection_box(int_id)
            if self.cam_zoom >= 0.65:
                lbl = self.font_sm.render(int_id, True, (210, 215, 225))
                self.screen.blit(lbl, (sx - lbl.get_width() // 2, sy + box_h2 + 3))

    # ── 신호등 렌더링 ────────────────────────────────────────────────────────────

    def _draw_signal_lights(self):
        """각 방향 진입로에 실제 신호등(빨·노·초) + 잔여시간 표시."""
        if self.cam_zoom < 0.22:
            return

        # 진입 방향 벡터 (방향 D로 들어오는 차가 보는 신호등 위치: D의 반대쪽)
        approach = {'N': (0, 1), 'S': (0, -1), 'E': (-1, 0), 'W': (1, 0)}

        for int_id, inter in self.network.intersections.items():
            sx, sy = self.w2s(inter.x, inter.y)
            if not self._visible((sx, sy)):
                continue

            ctrl = self.sim.signal_controllers.get(int_id)
            if not ctrl or not ctrl.traffic_lights:
                continue
            tl = ctrl.traffic_lights[0]

            box_h = self._get_intersection_box(int_id)

            for d in tl.controlled_directions:
                av = approach.get(d, (0, 0))
                sig = tl.get_signal(d)
                # 방향별 남은 시간: 녹색이면 잔여 녹색, 적색이면 녹색 전환까지 대기
                remaining = self._time_until_green(tl, d)

                gap = max(3, int(5 * self.cam_zoom))
                lx = sx + int(av[0] * (box_h + gap))
                ly = sy + int(av[1] * (box_h + gap))

                is_r = (sig == SignalColor.RED)
                is_y = (sig == SignalColor.YELLOW)
                is_g = (sig == SignalColor.GREEN)

                if self.cam_zoom < 0.42:
                    # 낮은 줌: 단일 컬러 점
                    c = (C_SIG_G if is_g else C_SIG_Y if is_y else C_SIG_R)
                    r = max(3, int(4 * self.cam_zoom))
                    pygame.draw.circle(self.screen, c, (lx, ly), r)
                    continue

                # 신호등 하우징
                hw_s = max(6, int(9 * self.cam_zoom))
                hh_s = max(18, int(26 * self.cam_zoom))
                hrect = pygame.Rect(lx - hw_s // 2, ly - hh_s // 2, hw_s, hh_s)
                pygame.draw.rect(self.screen, (12, 12, 12), hrect, border_radius=3)
                pygame.draw.rect(self.screen, (45, 45, 45), hrect, 1, border_radius=3)

                dot_r = max(2, hw_s // 2 - 1)
                sp = hh_s // 3

                # 빨강 (상단)
                rc = (235, 38, 38) if is_r else (52, 8, 8)
                ry_pos = ly - sp + 1
                pygame.draw.circle(self.screen, rc, (lx, ry_pos), dot_r)
                if is_r and dot_r > 2:
                    pygame.draw.circle(self.screen, (255, 130, 130), (lx, ry_pos), max(1, dot_r - 1), 1)

                # 노랑 (중간)
                yc = (245, 198, 0) if is_y else (62, 52, 0)
                pygame.draw.circle(self.screen, yc, (lx, ly), dot_r)
                if is_y and dot_r > 2:
                    pygame.draw.circle(self.screen, (255, 240, 120), (lx, ly), max(1, dot_r - 1), 1)

                # 초록 (하단)
                gc = (0, 222, 62) if is_g else (0, 48, 14)
                gy_pos = ly + sp - 1
                pygame.draw.circle(self.screen, gc, (lx, gy_pos), dot_r)
                if is_g and dot_r > 2:
                    pygame.draw.circle(self.screen, (100, 255, 150), (lx, gy_pos), max(1, dot_r - 1), 1)

                # 잔여시간 (줌 0.6 이상): 녹색=잔여녹색, 황색=황색, 적색=다음녹색까지
                if self.cam_zoom >= 0.6:
                    tc = C_SIG_G if is_g else (C_SIG_Y if is_y else C_SIG_R)
                    rem_s = self.font_sm.render(f"{remaining:.0f}s", True, tc)
                    self.screen.blit(rem_s, (lx - rem_s.get_width() // 2,
                                             ly + hh_s // 2 + 2))

    def _draw_edit_overlays(self):
        """편집 모드별 시각 힌트 + 안내 문구."""
        mx, my = pygame.mouse.get_pos()
        in_vp = self._in_viewport(mx, my)
        now = time.time()

        # ── 교차로 추가: 마우스 미리보기 고스트 ──────────────────────────
        if self.mode == EditMode.ADD_INTER and in_vp:
            r = max(8, int(12 * self.cam_zoom))
            pygame.draw.circle(self.screen, (66, 165, 245), (mx, my), r, 2)
            pygame.draw.circle(self.screen, (66, 165, 245), (mx, my), max(2, r//3))
            hint = self.font_sm.render("클릭 → 교차로 배치", True, C_ACCENT)
            self.screen.blit(hint, (mx + r + 4, my - 7))

        # ── 도로 추가 A: 시작 교차로 선택 안내 ─────────────────────────
        elif self.mode == EditMode.ADD_ROAD_A:
            pulse = int(3 + 2 * math.sin(now * 5))
            for int_id, inter in self.network.intersections.items():
                isx, isy = self.w2s(inter.x, inter.y)
                if self._visible((isx, isy)):
                    pygame.draw.circle(self.screen, (66, 165, 245), (isx, isy),
                                       max(9, int(13 * self.cam_zoom) + pulse), 2)
            hint = self.font.render("▶ 도로 시작 교차로를 클릭하세요", True, C_ACCENT)
            self.screen.blit(hint, (self.vp_x + 10, self.vp_y + self.vp_h - 32))

        # ── 도로 추가 B: 끝 교차로 선택 + 고무줄 선 ────────────────────
        elif self.mode == EditMode.ADD_ROAD_B and self.road_start:
            src = self.network.intersections.get(self.road_start)
            if src:
                p1 = self.w2s(src.x, src.y)
                pygame.draw.line(self.screen, C_ACCENT, p1, (mx, my), 2)
                pygame.draw.circle(self.screen, C_INTER_SEL, p1,
                                   max(9, int(13 * self.cam_zoom)), 3)
            pulse = int(3 + 2 * math.sin(now * 5))
            for int_id, inter in self.network.intersections.items():
                if int_id == self.road_start:
                    continue
                isx, isy = self.w2s(inter.x, inter.y)
                if self._visible((isx, isy)):
                    pygame.draw.circle(self.screen, (80, 220, 100), (isx, isy),
                                       max(8, int(11 * self.cam_zoom) + pulse), 2)
            hint = self.font.render("▶ 연결할 끝 교차로를 클릭하세요 (Esc=취소)", True, C_OK)
            self.screen.blit(hint, (self.vp_x + 10, self.vp_y + self.vp_h - 32))

        # ── 차량 스폰: 교차로 하이라이트 ────────────────────────────────
        elif self.mode == EditMode.SPAWN:
            for int_id, inter in self.network.intersections.items():
                isx, isy = self.w2s(inter.x, inter.y)
                if self._visible((isx, isy)):
                    pygame.draw.circle(self.screen, C_WARN, (isx, isy),
                                       max(8, int(11 * self.cam_zoom)), 2)
            hint = self.font.render("▶ 교차로 클릭 → 차량 10대 스폰", True, C_WARN)
            self.screen.blit(hint, (self.vp_x + 10, self.vp_y + self.vp_h - 32))

        # ── 삭제: 호버 대상 강조 ─────────────────────────────────────────
        elif self.mode == EditMode.DELETE:
            if self.hover_int:
                inter = self.network.intersections.get(self.hover_int)
                if inter:
                    isx, isy = self.w2s(inter.x, inter.y)
                    pygame.draw.circle(self.screen, C_DANGER, (isx, isy),
                                       max(12, int(18 * self.cam_zoom)), 3)
            hint = self.font.render("▶ 클릭 → 교차로/도로 삭제", True, C_DANGER)
            self.screen.blit(hint, (self.vp_x + 10, self.vp_y + self.vp_h - 32))

        # ── 신규 교차로 플래시 애니메이션 ──────────────────────────────
        for nid, t_added in list(self._new_intersections.items()):
            elapsed = now - t_added
            if elapsed > 2.5:
                self._new_intersections.pop(nid, None)
                continue
            inter = self.network.intersections.get(nid)
            if not inter:
                continue
            isx, isy = self.w2s(inter.x, inter.y)
            fade = max(0, int(255 * (1 - elapsed / 2.5)))
            pr = max(10, int((18 + 10 * math.sin(elapsed * 12)) * self.cam_zoom))
            # 알파가 없는 환경에서 여러 링으로 빠른 축소 효과 대체
            for dr in (0, 3, 6):
                c_val = max(0, fade - dr * 30)
                if c_val > 0 and pr - dr > 0:
                    pygame.draw.circle(self.screen, (66, min(255, 165 + c_val//4), 245),
                                       (isx, isy), pr - dr, 2)

        # ── 체증 교차로 주황 펄싱 링 ─────────────────────────────────
        for ev in self.cong_events:
            inter = self.network.intersections.get(ev.intersection_id)
            if inter:
                isx, isy = self.w2s(inter.x, inter.y)
                r = max(14, int(18 * self.cam_zoom))
                pr = r + int(4 * math.sin(now * 4))
                pygame.draw.circle(self.screen, C_WARN, (isx, isy), pr, 3)

    # ── 상단 바 ──────────────────────────────────────────────────────────────

    # 모드별 안내 문구
    _MODE_HINTS = {
        EditMode.NORMAL:      "🚦 SPACE=시작/정지  🎨 H=히트맵  📍 O=강남역  ⚙️ 1~5=속도  🔄 우클릭드래그=이동  스크롤=줌  Esc=메뉴닫기",
    }

    def _draw_top_bar(self):
        pygame.draw.rect(self.screen, C_PANEL, (0, 0, self.W, self.TOP_H))
        pygame.draw.line(self.screen, C_PANEL_BDR, (0, self.TOP_H), (self.W, self.TOP_H), 1)

        speed_val = self.SPEED_MULTIPLIERS[self.speed_idx]
        speed_str = f"{speed_val:.0f}x" if speed_val == int(speed_val) else f"{speed_val}x"
        paused_str = "■ 정지" if self.paused else f"► {speed_str}"
        t_str = f"t={self.sim.current_time:.0f}s"
        veh_str = f"차량 {len(self.sim.all_vehicles)}+{len(self.sim.completed_vehicles)}"
        hint = self._MODE_HINTS.get(self.mode, "")

        cy = (self.TOP_H - self.font.get_height()) // 2

        # 제목
        title_s = self.font_md.render("교통신호 최적화", True, C_ACCENT)
        self.screen.blit(title_s, (10, cy))

        # 시간 + 속도
        ts_s = self.font.render(f"{t_str}  {paused_str}  {veh_str}", True, C_TEXT)
        self.screen.blit(ts_s, (190, cy))

        # 모드 안내 (가운데 영역)
        hint_s = self.font_sm.render(hint, True,
                                     C_WARN if self.mode != EditMode.NORMAL else C_TEXT_DIM)
        max_hint_w = (self.W - self.PANEL_W) - 470
        if hint_s.get_width() > max_hint_w > 0:
            pass  # 너무 길면 그냥 clip
        self.screen.blit(hint_s, (470, cy + 1))

        # 도로 레벨 + 차량 시각 범례 (상단바 우측)
        lx = self.W - self.PANEL_W - 420
        ly = (self.TOP_H - 14) // 2

        # 고가도로 차량 아이콘 (황금 테두리)
        pygame.draw.rect(self.screen, (42, 82, 165), (lx, ly, 14, 14))
        pygame.draw.rect(self.screen, (255, 210, 0), (lx, ly, 14, 14), 2)
        self.screen.blit(self.font_sm.render("고가 차량", True, (255, 230, 80)),
                         (lx + 17, ly))

        # 지하차도 차량 아이콘 (점선 원)
        lx2 = lx + 90
        pygame.draw.circle(self.screen, (50, 140, 130), (lx2 + 7, ly + 7), 4)
        pygame.draw.circle(self.screen, (160, 210, 205), (lx2 + 7, ly + 7), 7, 1)
        self.screen.blit(self.font_sm.render("지하 차량", True, (80, 220, 200)),
                         (lx2 + 17, ly))

        # 물리 겹침 경고 아이콘 (빨간 원)
        lx3 = lx2 + 90
        pygame.draw.rect(self.screen, (42, 82, 165), (lx3, ly, 14, 14))
        pygame.draw.circle(self.screen, (255, 30, 30), (lx3 + 7, ly + 7), 9, 2)
        self.screen.blit(self.font_sm.render("겹침(버그)", True, (255, 80, 80)),
                         (lx3 + 17, ly))

        # 도로 레벨 범례
        lx4 = lx3 + 90
        pygame.draw.rect(self.screen, (175, 148, 62), (lx4, ly, 14, 14))
        pygame.draw.rect(self.screen, (240, 210, 60), (lx4, ly, 14, 14), 1)
        self.screen.blit(self.font_sm.render("고가", True, (255, 230, 80)),
                         (lx4 + 17, ly))
        lx5 = lx4 + 55
        pygame.draw.rect(self.screen, (35, 38, 58), (lx5, ly, 14, 14))
        pygame.draw.rect(self.screen, (80, 200, 180), (lx5, ly, 14, 14), 1)
        self.screen.blit(self.font_sm.render("지하", True, (80, 220, 200)),
                         (lx5 + 17, ly))

    # ── 우측 패널 ─────────────────────────────────────────────────────────────

    def _draw_panel(self):
        px = self.W - self.PANEL_W
        pygame.draw.rect(self.screen, C_PANEL, (px, 0, self.PANEL_W, self.H))
        pygame.draw.line(self.screen, C_PANEL_BDR, (px, 0), (px, self.H), 1)

        # ── 편집 모드 버튼 ──────────────────────────────────────────────
        lbl = self.font_md.render("편집 모드", True, C_ACCENT)
        self.screen.blit(lbl, (px + 8, 30))
        for btn in self._mode_btns:
            btn.draw(self.screen, self.font, self.font_sm)

        # ── 최적화 버튼 ──────────────────────────────────────────────
        busy = self.coord.is_busy()
        if self._opt_loop_active:
            it = self._opt_iteration
            self._btn_optimize.label = (f"⚙ 라운드{it} 분석중..." if busy
                                        else f"■ 최적화중({it}회) 중지")
        else:
            self._btn_optimize.label = "최적화 실행"
        self._btn_optimize.draw(self.screen, self.font, self.font_sm)

        # ── 스폰 수 선택 ───────────────────────────────────────────────
        sc_lbl = self.font_sm.render(f"스폰 수 (교차로당)", True, C_TEXT_DIM)
        self.screen.blit(sc_lbl, (px + 8, self._btn_optimize.rect.bottom + 8))
        for b in self._spawn_count_btns:
            b.active = (b._count == self._spawn_count)
            b.draw(self.screen, self.font_sm, self.font_sm)

        # ── 전체 스폰 버튼 ───────────────────────────────────────────
        self._btn_spawn_all.draw(self.screen, self.font, self.font_sm)

        # ── 정체상황연출 버튼 ─────────────────────────────────────────
        self._btn_congestion.draw(self.screen, self.font, self.font_sm)

        # ── KPI ──────────────────────────────────────────────────────────
        ky = self._btn_congestion.rect.bottom + 10
        pygame.draw.line(self.screen, C_PANEL_BDR, (px+6, ky), (self.W-6, ky), 1)
        ky += 8
        lbl = self.font_md.render("실시간 KPI", True, C_ACCENT)
        self.screen.blit(lbl, (px + 8, ky)); ky += 22

        stats = self.sim.get_simulation_stats()
        mh = stats.get('metrics', {})
        kpis = [
            ("활성 차량",   f"{len(self.sim.all_vehicles)}대"),
            ("완료 차량",   f"{len(self.sim.completed_vehicles)}대"),
            ("평균 지체",   f"{(mh.get('avg_delay', [0]) or [0])[-1]:.1f}s"),
            ("평균 대기열", f"{(mh.get('avg_queue_length', [0]) or [0])[-1]:.1f}대/교차로"),
            ("시뮬 시간",   f"{self.sim.current_time:.0f}s"),
        ]
        for key, val in kpis:
            ks = self.font_sm.render(key, True, C_TEXT_DIM)
            vs = self.font.render(val, True, C_TEXT)
            self.screen.blit(ks, (px + 10, ky))
            self.screen.blit(vs, (self.W - vs.get_width() - 10, ky))
            ky += 22

        # ── 에이전트 상태 ─────────────────────────────────────────────
        ky += 6
        pygame.draw.line(self.screen, C_PANEL_BDR, (px+6, ky), (self.W-6, ky), 1)
        ky += 8

        busy_str = "⚙ 분석 중..." if self.coord.is_busy() else "대기 (버튼으로 실행)"
        busy_color = C_WARN if self.coord.is_busy() else C_TEXT_DIM
        lbl = self.font_md.render("에이전트", True, C_ACCENT)
        self.screen.blit(lbl, (px + 8, ky))
        bs = self.font.render(busy_str, True, busy_color)
        self.screen.blit(bs, (self.W - bs.get_width() - 10, ky)); ky += 22

        cong_cnt = len(self.cong_events)
        cc = C_DANGER if cong_cnt else C_TEXT_DIM
        cs = self.font.render(f"체증 교차로: {cong_cnt}개", True, cc)
        self.screen.blit(cs, (px + 10, ky)); ky += 20

        # ── 오케스트레이터 토글 버튼 ─────────────────────────────────
        ky += 6
        pygame.draw.line(self.screen, C_PANEL_BDR, (px+6, ky), (self.W-6, ky), 1)
        ky += 6
        self._btn_orchestrator.rect.y = ky
        self._btn_orchestrator.draw(self.screen, self.font, self.font_sm)
        ky = self._btn_orchestrator.rect.bottom + 4

        # ── 오케스트레이터 상태 패널 ──────────────────────────────────
        if self._orchestrator_enabled and self.sim.network_orchestrator:
            orch = self.sim.network_orchestrator
            bots = orch.get_bottlenecks()
            if bots:
                bot_str = "병목: " + ", ".join(bots[:3])
                if len(bots) > 3:
                    bot_str += f" +{len(bots)-3}"
                bs = self.font_sm.render(bot_str, True, C_DANGER)
            else:
                bs = self.font_sm.render("병목: 없음", True, C_OK)
            self.screen.blit(bs, (px + 8, ky)); ky += 16

            # 교차로별 대기열 미니 요약 (상위 4개)
            summary = orch.get_agent_summary()
            for row in summary[:4]:
                int_id = row['id']
                q = row['queue']
                action = row['action'][:12]
                is_bot = row['is_bottleneck']
                col = C_DANGER if is_bot else (C_WARN if q >= 6 else C_TEXT_DIM)
                line_txt = f"{int_id:<8} q={q:2d} {action}"
                rs = self.font_sm.render(line_txt[:30], True, col)
                self.screen.blit(rs, (px + 8, ky)); ky += 14

            # 오케스트레이터 최근 이벤트
            events = orch.get_events(last_n=4)
            if events:
                ky += 2
                for ev in reversed(events):
                    ev_col = (C_DANGER if ev.event_type == 'BOTTLENECK'
                              else C_OK if ev.event_type == 'WAVE'
                              else C_WARN)
                    es = self.font_sm.render(str(ev)[:34], True, ev_col)
                    self.screen.blit(es, (px + 8, ky)); ky += 13
            ky += 4

        # ── 에이전트 로그 ─────────────────────────────────────────────
        pygame.draw.line(self.screen, C_PANEL_BDR, (px+6, ky), (self.W-6, ky), 1)
        ky += 6
        lbl = self.font_md.render("에이전트 로그", True, C_ACCENT)
        self.screen.blit(lbl, (px + 8, ky)); ky += 18

        line_h = 13
        avail_h = self.H - ky - 4
        max_lines = avail_h // line_h
        log_slice = self.agent_log[:max_lines]
        for i, entry in enumerate(log_slice):
            color = (C_OK if '✅' in entry
                     else C_DANGER if '⚡' in entry
                     else C_WARN if '⚠' in entry
                     else C_TEXT_DIM)
            truncated = entry[:45] + ('…' if len(entry) > 45 else '')
            s = self.font_sm.render(truncated, True, color)
            self.screen.blit(s, (px + 6, ky + i * line_h))

    # ── 도시 생성 / 카메라 ───────────────────────────────────────────────────────

    # ── OSM 실제 도로망 ──────────────────────────────────────────────────────

    def _start_osm_load(self, preset_name: str):
        """백그라운드 스레드에서 OSM 데이터 다운로드."""
        self._osm_loading = True
        self._osm_msg = f'⏳ [{preset_name}] OSM 다운로드 중...'
        self._add_log(self._osm_msg)
        self.paused = True

        def _worker():
            try:
                from simulation.osm_importer import load_osm_preset
                net = load_osm_preset(preset_name)
                self._osm_result_q.put(net)
                self._osm_msg = f'✓ [{preset_name}] 로드 완료'
            except Exception as e:
                self._osm_msg = f'✗ OSM 오류: {e}'
                self._add_log(self._osm_msg)
            finally:
                self._osm_loading = False

        threading.Thread(target=_worker, daemon=True,
                         name='osm-loader').start()

    def _apply_osm_network(self, new_network):
        """로드된 OSM 네트워크를 라이브 시뮬레이터에 반영."""
        from simulation.network_editor import NetworkEditor
        from simulation.vehicle import VehicleGenerator
        from optimization.fixed_time import create_fixed_time_controller

        # 시뮬레이터 상태 초기화
        self.sim.all_vehicles.clear()
        self.sim.completed_vehicles.clear()
        self.sim.signal_controllers.clear()
        self.sim.current_time = 0.0
        self.sim.current_step = 0

        # 네트워크 교체
        self.network = new_network
        self.sim.network = new_network

        # 에디터·에이전트 참조 갱신
        self.editor.network    = new_network
        self.editor.simulator  = self.sim
        self.monitor.network   = new_network
        self.coord.network     = new_network

        # 신호 제어기 재초기화
        self.sim._initialize_traffic_lights()
        create_fixed_time_controller(self.sim, 'uniform_60')

        # 차량 생성기 재초기화 (경계 진입로 점진적 유입 방식)
        self.sim.setup_vehicle_generation(1200, 'uniform', initial_density=0.0)

        # 카메라 맞추기 (강남역은 1000m 시뮬 / 550m 뷰)
        display_r = new_network.metadata.get('display_radius_m')
        self._fit_camera(display_radius_m=display_r)
        self.paused = True  # 로드 후 일시정지 상태에서 시작 (SPACE 누르면 시작)

        desc = new_network.metadata.get('description', '')
        self._add_log(f'✅ [{desc}] 로드 완료 - 최적 리스폰 활성화됨 (Press SPACE to start)')
        self._add_log(f'   초기배치: Pre-load 25% + 유입 1200대/시간')
        self._add_log(f'  교차로 {len(new_network.intersections)}개 '
                      f'도로 {len(new_network.roads)}개 — 시뮬레이션 시작')

    def _draw_osm_overlay(self):
        """O 키 메뉴 오버레이 렌더링."""
        if not (self._osm_menu or self._osm_loading):
            return

        from simulation.osm_importer import PRESET_KEYS

        # 반투명 배경
        ow, oh = 420, 60 + len(PRESET_KEYS) * 32
        ox_ = (self.W - self.PANEL_W - ow) // 2
        oy_ = (self.H - oh) // 2

        surf = pygame.Surface((ow, oh), pygame.SRCALPHA)
        surf.fill((15, 20, 40, 220))
        pygame.draw.rect(surf, (80, 160, 255), (0, 0, ow, oh), 2, border_radius=8)
        self.screen.blit(surf, (ox_, oy_))

        # 제목
        title = self.font_lg.render('실제 도로망 선택  (숫자 키)', True, (200, 220, 255))
        self.screen.blit(title, (ox_ + 16, oy_ + 12))

        if self._osm_loading:
            msg = self.font.render(self._osm_msg, True, (255, 200, 60))
            self.screen.blit(msg, (ox_ + 16, oy_ + 38))
            return

        for i, name in enumerate(PRESET_KEYS):
            y = oy_ + 48 + i * 32
            key_surf = self.font.render(f'{i+1}', True, (255, 200, 60))
            name_surf = self.font.render(f'  {name}', True, (220, 240, 220))
            self.screen.blit(key_surf, (ox_ + 16, y))
            self.screen.blit(name_surf, (ox_ + 28, y))

        esc = self.font_sm.render('Esc 또는 O = 닫기', True, (140, 140, 160))
        self.screen.blit(esc, (ox_ + 16, oy_ + oh - 20))

    def _generate_city_grid(self, rows: int = 5, cols: int = 5,
                            spacing: float = 180.0):
        """현재 화면 중심에 rows×cols 격자 도로망 추가 후 자동 스폰."""
        base_x = self.cam_x - (cols - 1) * spacing / 2
        base_y = self.cam_y - (rows - 1) * spacing / 2
        ids = {}
        for r in range(rows):
            for c in range(cols):
                nid = self.editor.add_intersection(
                    base_x + c * spacing, base_y + r * spacing)
                ids[(r, c)] = nid
        road_cnt = 0
        for r in range(rows):
            for c in range(cols - 1):
                road_cnt += len(self.editor.add_road_between(ids[(r, c)], ids[(r, c+1)]))
        for r in range(rows - 1):
            for c in range(cols):
                road_cnt += len(self.editor.add_road_between(ids[(r, c)], ids[(r+1, c)]))
        # 자동으로 차량 100대 스폰
        import random as _rnd
        int_list = list(ids.values())
        spawned = sum(self.editor.spawn_burst(_rnd.choice(int_list), count=5)
                      for _ in range(20))
        self._add_log(f"[도시] {rows}×{cols} 격자 생성: {rows*cols}교차로 {road_cnt}도로 "
                      f"+ 차량 {spawned}대 스폰")
        self._fit_camera()

    def _fit_camera(self, display_radius_m: int = None):
        """카메라를 네트워크에 맞게 조정.

        display_radius_m: 지정 시 전체 네트워크 대신 중심에서 해당 반경만 표시.
        1000m 네트워크를 550m 뷰로 보여줄 때 사용.
        """
        from simulation.osm_importer import METERS_TO_WORLD
        inters = list(self.network.intersections.values())
        if not inters:
            return
        xs = [i.x for i in inters]
        ys = [i.y for i in inters]
        self.cam_x = (min(xs) + max(xs)) / 2
        self.cam_y = (min(ys) + max(ys)) / 2
        if display_radius_m is not None:
            diam_w = display_radius_m * 2 * METERS_TO_WORLD + 200
            self.cam_zoom = max(0.15, min(3.0,
                min(self.vp_w / diam_w, self.vp_h / diam_w) * 0.88))
        else:
            rng_x = max(xs) - min(xs) + 200
            rng_y = max(ys) - min(ys) + 200
            self.cam_zoom = max(0.15, min(3.0,
                min(self.vp_w / max(rng_x, 1), self.vp_h / max(rng_y, 1)) * 0.88))

    # ── 배너 ─────────────────────────────────────────────────────────────────

    def _draw_banners(self):
        # Congestion alert banner
        if self.cong_flash > 0 and self.cong_events:
            worst = max(self.cong_events, key=lambda e: e.severity)
            banner = pygame.Surface((self.vp_w, 36), pygame.SRCALPHA)
            alpha = min(220, int(220 * self.cong_flash / 3.0))
            banner.fill((200, 40, 40, alpha))
            self.screen.blit(banner, (self.vp_x, self.vp_y))
            msg = (f"⚠ 체증 감지: {worst.intersection_id}  "
                   f"심각도 {worst.severity:.0%}  —  우측 [최적화 실행] 클릭")
            t = self.font.render(msg, True, (255, 240, 200))
            self.screen.blit(t, (self.vp_x + 10, self.vp_y + 8))

        # ── 최적화 결과 전후 비교 배너 ──────────────────────────────────
        if self.opt_flash > 0 and self._opt_report:
            rpt    = self._opt_report
            winner = rpt.get('winner', '?')
            before = rpt.get('before', {})
            pred   = rpt.get('pred', {})
            b_delay = before.get('delay', 0.0)
            p_delay = pred.get('delay', 0.0)
            b_queue = before.get('queue', 0.0)
            p_queue = pred.get('queue', 0.0)
            clr     = pred.get('cleared_pct', 0.0) * 100

            banner_h = 52
            banner = pygame.Surface((self.vp_w, banner_h), pygame.SRCALPHA)
            alpha = min(220, int(220 * self.opt_flash / 10.0))
            banner.fill((20, 110, 55, alpha))
            self.screen.blit(banner, (self.vp_x, self.vp_y + 36))

            line1 = (f"✅ 최적 전략: [{winner}]  |  "
                     f"평균지체: {b_delay:.1f}s → {p_delay:.1f}s "
                     f"({'▼' if p_delay < b_delay else '▲'}{abs(b_delay-p_delay):.1f}s)  |  "
                     f"대기열: {b_queue:.1f} → {p_queue:.1f}  |  "
                     f"해소율: {clr:.0f}%")
            t1 = self.font.render(line1, True, (200, 255, 200))
            self.screen.blit(t1, (self.vp_x + 10, self.vp_y + 42))

            all_results = rpt.get('all', {})
            compare = "  vs  ".join(
                f"{s}:{d.get('delay', 0):.0f}s"
                for s, d in sorted(all_results.items(),
                                   key=lambda x: x[1].get('delay', 999))
            )
            t2 = self.font_sm.render(f"전략 비교: {compare}", True, (160, 220, 160))
            self.screen.blit(t2, (self.vp_x + 10, self.vp_y + 60))

    # ── 유틸 ─────────────────────────────────────────────────────────────────

    def _visible(self, pos: Tuple[int, int], margin: int = 50) -> bool:
        sx, sy = pos
        return (self.vp_x - margin <= sx <= self.vp_x + self.vp_w + margin
                and self.vp_y - margin <= sy <= self.vp_y + self.vp_h + margin)


# ── 팩토리 함수 ───────────────────────────────────────────────────────────────

def create_interactive_app(network, simulator) -> InteractiveApp:
    """Create and return an InteractiveApp instance."""
    return InteractiveApp(network, simulator)
