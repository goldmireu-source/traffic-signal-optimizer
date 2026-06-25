"""
Pygame 기반 실시간 렌더러
Real-time Traffic Visualization with Pygame
"""

import math
try:
    import pygame
    PYGAME_AVAILABLE = True
except ImportError:
    PYGAME_AVAILABLE = False

import config
from simulation.simulator import Simulator
from simulation.traffic_light import SignalColor


class TrafficRenderer:
    """교통 시뮬레이션 실시간 렌더러"""
    
    def __init__(self, simulator: Simulator, enable_graphics: bool = True):
        """
        렌더러 초기화
        
        Args:
            simulator: Simulator 객체
            enable_graphics: pygame 그래픽 사용 여부
        """
        self.simulator = simulator
        self.enable_graphics = enable_graphics and PYGAME_AVAILABLE
        
        # Pygame 초기화
        if self.enable_graphics:
            pygame.init()
            self.screen = pygame.display.set_mode(
                (config.WINDOW_WIDTH, config.WINDOW_HEIGHT)
            )
            pygame.display.set_caption("Traffic Signal Optimization System")
            self.clock = pygame.time.Clock()
            self.font_small = pygame.font.Font(None, 20)
            self.font_medium = pygame.font.Font(None, 24)
            self.font_large = pygame.font.Font(None, 32)
        else:
            self.screen = None
            self.clock = None
        
        # 렌더링 상태
        self.simulation_speed = 1.0  # 시뮬레이션 속도 배수
        self.paused = False
        self.show_stats = True
    
    def _draw_roads(self):
        """도로 그리기"""
        if not self.screen:
            return
        
        # 도로 그리기
        for road in self.simulator.network.roads.values():
            from_int = self.simulator.network.intersections[road.from_intersection_id]
            to_int = self.simulator.network.intersections[road.to_intersection_id]
            
            x1, y1 = from_int.x, from_int.y
            x2, y2 = to_int.x, to_int.y
            
            # 도로 폭 (차선 수에 따라)
            road_width = len(road.lanes) * config.LANE_WIDTH
            
            # 도로 선 그리기
            pygame.draw.line(self.screen, config.COLOR_ROAD, (x1, y1), (x2, y2), 
                           int(road_width))
            
            # 차선 표시 (점선)
            if len(road.lanes) > 1:
                # 중앙선
                mid_x = (x1 + x2) / 2
                mid_y = (y1 + y2) / 2
                dx = x2 - x1
                dy = y2 - y1
                length = math.sqrt(dx**2 + dy**2)
                
                if length > 0:
                    # 수직 벡터 (도로에 수직)
                    perp_x = -dy / length
                    perp_y = dx / length
                    
                    # 점선 그리기
                    num_dashes = int(length / 20)
                    for i in range(num_dashes):
                        t1 = i / num_dashes
                        t2 = (i + 0.5) / num_dashes
                        
                        p1_x = x1 + dx * t1
                        p1_y = y1 + dy * t1
                        p2_x = x1 + dx * t2
                        p2_y = y1 + dy * t2
                        
                        pygame.draw.line(self.screen, config.COLOR_LANE_MARK,
                                       (p1_x, p1_y), (p2_x, p2_y), 1)
        
        # 교차로 그리기 (원)
        for intersection in self.simulator.network.intersections.values():
            pygame.draw.circle(self.screen, config.COLOR_INTERSECTION,
                             (int(intersection.x), int(intersection.y)), 15)
    
    def _draw_vehicles(self):
        """차량 그리기"""
        if not self.screen:
            return
        
        for vehicle in self.simulator.all_vehicles:
            # 속도에 따른 색상
            color = vehicle.get_color_by_speed()
            
            # 차량 크기 (간단한 사각형)
            size = 6
            pygame.draw.rect(self.screen, color,
                           (int(vehicle.x) - size, int(vehicle.y) - size, 
                            size * 2, size * 2))
    
    def _draw_traffic_lights(self):
        """신호등 그리기"""
        if not self.screen:
            return
        
        for intersection_id, controller in self.simulator.signal_controllers.items():
            intersection = self.simulator.network.intersections[intersection_id]
            
            if not controller.traffic_lights:
                continue
            
            traffic_light = controller.traffic_lights[0]
            
            # 각 방향별 신호 그리기
            offset_map = {
                'N': (0, -30),
                'S': (0, 30),
                'E': (30, 0),
                'W': (-30, 0)
            }
            
            for direction in traffic_light.controlled_directions:
                signal = traffic_light.get_signal(direction)
                
                if signal == SignalColor.RED:
                    color = config.COLOR_RED
                elif signal == SignalColor.YELLOW:
                    color = config.COLOR_YELLOW
                else:  # GREEN
                    color = config.COLOR_GREEN
                
                offset = offset_map.get(direction, (0, 0))
                x = int(intersection.x) + offset[0]
                y = int(intersection.y) + offset[1]
                
                pygame.draw.circle(self.screen, color, (x, y), 5)
    
    def _draw_stats_panel(self):
        """우측 패널에 통계 표시"""
        if not self.screen or not self.show_stats:
            return
        
        stats = self.simulator.get_simulation_stats()
        
        # 패널 배경
        panel_x = config.WINDOW_WIDTH - 250
        panel_width = 250
        pygame.draw.rect(self.screen, (220, 220, 220),
                        (panel_x, 0, panel_width, config.WINDOW_HEIGHT))
        
        # 텍스트 정보
        info_texts = [
            f"Time: {stats['current_time']:.1f}s",
            f"Vehicles: {stats['active_vehicles']}",
            f"Completed: {stats['completed_vehicles']}",
            f"Speed: {self.simulation_speed}x",
            "",
            "Controls:",
            "SPACE: Pause",
            "UP: Speed up",
            "DOWN: Speed down",
            "S: Toggle stats",
            "Q: Quit"
        ]
        
        y = 10
        for text in info_texts:
            if text:
                surf = self.font_small.render(text, True, (0, 0, 0))
                self.screen.blit(surf, (panel_x + 10, y))
            y += 20
    
    def _handle_events(self) -> bool:
        """이벤트 처리"""
        if not self.screen:
            return True
        
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    self.paused = not self.paused
                elif event.key == pygame.K_UP:
                    self.simulation_speed = min(self.simulation_speed * 1.5, 20.0)
                elif event.key == pygame.K_DOWN:
                    self.simulation_speed = max(self.simulation_speed / 1.5, 0.1)
                elif event.key == pygame.K_s:
                    self.show_stats = not self.show_stats
                elif event.key == pygame.K_q:
                    return False
        
        return True
    
    def render_frame(self) -> bool:
        """한 프레임 렌더링"""
        if not self.enable_graphics:
            return True
        
        # 배경 채우기
        self.screen.fill(config.COLOR_BACKGROUND)
        
        # 요소 그리기
        self._draw_roads()
        self._draw_traffic_lights()
        self._draw_vehicles()
        self._draw_stats_panel()
        
        # 화면 업데이트
        pygame.display.flip()
        
        # 이벤트 처리
        if not self._handle_events():
            return False
        
        # FPS 제어
        self.clock.tick(config.FPS)
        
        return True
    
    def run_interactive_simulation(self, duration: float = 3600.0,
                                  base_vehicle_volume: int = 100,
                                  traffic_pattern: str = 'uniform'):
        """
        대화형 시뮬레이션 실행
        
        Args:
            duration: 시뮬레이션 시간 (초)
            base_vehicle_volume: 기본 차량 수
            traffic_pattern: 교통 패턴
        """
        self.simulator.setup_vehicle_generation(base_vehicle_volume, traffic_pattern)
        
        total_steps = int(duration / config.SIMULATION_TIME_STEP)
        
        running = True
        while running and self.simulator.current_step < total_steps:
            # 시뮬레이션 스텝
            if not self.paused:
                for _ in range(int(self.simulation_speed)):
                    if self.simulator.current_step < total_steps:
                        self.simulator.step()
            
            # 렌더링
            running = self.render_frame()
        
        if self.enable_graphics:
            pygame.quit()
    
    def close(self):
        """렌더러 종료"""
        if self.enable_graphics and self.screen:
            pygame.quit()


def create_renderer(simulator: Simulator, 
                   enable_graphics: bool = True) -> TrafficRenderer:
    """
    렌더러 생성
    
    Args:
        simulator: Simulator 객체
        enable_graphics: pygame 그래픽 사용 여부
    
    Returns:
        TrafficRenderer 객체
    """
    if not PYGAME_AVAILABLE and enable_graphics:
        print("Warning: pygame not available. Running without graphics.")
        enable_graphics = False
    
    return TrafficRenderer(simulator, enable_graphics)
