"""
교통신호 최적화 분석 시스템 - 진입점
Traffic Signal Optimization System - Main Entry Point

실행 방법:
  python main.py --interactive            # 4단계: 인터랙티브 GUI (기본)
  python main.py --batch                  # 빠른 배치 테스트
  python main.py --compare                # 2단계: Fixed-Time vs Actuated 비교
  python main.py --stage3                 # 3단계: Fixed/Actuated/GA/RL 4-way 비교
  python main.py --scenario grid_3x3 --duration 600 --vehicles 200
  python main.py --osm 강남역             # 실제 도로망 로드 (osmnx 필요)

인터랙티브 GUI 조작법:
  SPACE  일시정지/재개    H  히트맵 토글
  I  교차로 추가          R  도로 추가    L  차선 추가
  V  차량 스폰 (10대)     S  신호 편집    D  삭제
  O  실제 도로망 메뉴     G  5×5 도시생성  B  차량 대량스폰
  Esc  일반 모드          1~5  속도 선택  스크롤  줌
  우클릭 드래그  카메라 이동
"""

import sys
import os
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import config
from simulation.road_network import RoadNetwork
from simulation.simulator import Simulator
from optimization.fixed_time import create_fixed_time_controller
from visualization.renderer import create_renderer


# ------------------------------------------------------------------
# 도로망 생성 헬퍼
# ------------------------------------------------------------------

def setup_simple_4way_network() -> RoadNetwork:
    """기본 2×2 교차로 네트워크 생성"""
    network = RoadNetwork()
    network.add_intersection("I_0", 300, 300, "4way")
    network.add_intersection("I_1", 600, 300, "4way")
    network.add_intersection("I_2", 300, 600, "4way")
    network.add_intersection("I_3", 600, 600, "4way")

    # 동-서 연결
    network.add_road("I_0", "I_1", num_lanes=2, speed_limit=50, direction="E")
    network.add_road("I_1", "I_0", num_lanes=2, speed_limit=50, direction="W")
    network.add_road("I_2", "I_3", num_lanes=2, speed_limit=50, direction="E")
    network.add_road("I_3", "I_2", num_lanes=2, speed_limit=50, direction="W")

    # 남-북 연결
    network.add_road("I_0", "I_2", num_lanes=2, speed_limit=50, direction="S")
    network.add_road("I_2", "I_0", num_lanes=2, speed_limit=50, direction="N")
    network.add_road("I_1", "I_3", num_lanes=2, speed_limit=50, direction="S")
    network.add_road("I_3", "I_1", num_lanes=2, speed_limit=50, direction="N")

    network.metadata = {'name': 'simple_4way', 'description': '기본 2×2 교차로'}
    return network


def setup_grid_network(rows: int = 3, cols: int = 3,
                       spacing: float = 200.0) -> RoadNetwork:
    """격자형 도로망 생성"""
    network = RoadNetwork()
    network.generate_grid(rows, cols, spacing)
    network.metadata = {
        'name': f'grid_{rows}x{cols}',
        'description': f'{rows}×{cols} 격자 도로망'
    }
    return network


# ------------------------------------------------------------------
# 단일 전략 시뮬레이션
# ------------------------------------------------------------------

def _run_single(network: RoadNetwork,
                strategy_name: str,
                apply_strategy_fn,
                duration: float,
                vehicle_count: int,
                pattern: str,
                collect_metrics: bool = True):
    """
    단일 전략을 실행하고 MetricsCollector를 반환

    Args:
        network: 도로망 (공유 - 각 실행마다 동일 구조 사용)
        strategy_name: 전략 이름
        apply_strategy_fn: simulator → None 형태의 전략 적용 함수
        duration: 시뮬레이션 시간 (초)
        vehicle_count: 시간당 차량 수
        pattern: 교통 패턴
        collect_metrics: MetricsCollector 연결 여부

    Returns:
        (Simulator, MetricsCollector)
    """
    from analysis.metrics import MetricsCollector

    simulator = Simulator(network, seed=config.RANDOM_SEED)
    collector = None

    if collect_metrics:
        collector = MetricsCollector(network, strategy_name)
        simulator.set_metrics_collector(collector)

    apply_strategy_fn(simulator)
    simulator.run(duration, vehicle_count, pattern, verbose=True)

    # 잔여 완료 차량 기록
    if collector:
        for v in simulator.completed_vehicles:
            if v.vehicle_id not in {r['vehicle_id']
                                    for r in collector.vehicle_records}:
                collector.record_vehicle_completed(v, network)

    return simulator, collector


# ------------------------------------------------------------------
# 4단계: 인터랙티브 GUI (멀티에이전트 실시간 최적화)
# ------------------------------------------------------------------

def run_interactive(scenario: str = 'simple_4way', vehicles: int = 150,
                    osm_preset: str = ''):
    """
    완전 인터랙티브 GUI 모드

    기능:
      - 실시간 시뮬레이션 시각화
      - 교차로/도로/차량 직접 편집
      - 체증 감지 → 멀티에이전트 자동 최적화
      - 에이전트 설명 패널 (결정 근거 실시간 표시)
      - 실제 OSM 도로망 로드 (osm_preset 지정 시)
    """
    try:
        from gui.interactive import create_interactive_app
    except ImportError as e:
        print(f"GUI 모듈 로드 실패: {e}")
        print("pygame 설치 확인: pip install pygame")
        return

    # ── 네트워크 생성 ──────────────────────────────────────────────
    if osm_preset:
        from simulation.osm_importer import load_osm_preset
        network = load_osm_preset(osm_preset)
    elif scenario == 'simple_4way':
        network = setup_simple_4way_network()
    elif scenario.startswith('grid_'):
        parts = scenario.split('_')[1].split('x')
        rows, cols = int(parts[0]), int(parts[1])
        network = setup_grid_network(rows, cols)
    else:
        network = setup_simple_4way_network()

    # ── 시뮬레이터 초기화 ──────────────────────────────────────────
    simulator = Simulator(network, seed=config.RANDOM_SEED)
    # _initialize_traffic_lights()가 이미 올바른 위상 및 오프셋을 설정하므로
    # create_fixed_time_controller 호출 불필요 (호출 시 위상 오프셋 파괴됨)
    # interactive 모드: 즉시 정체 형성 + 안정적 도시 교통 시뮬레이션
    # spawn_strategy_test.py 결과: Pre-load 25% + Uniform 1200/h
    # → t=0초 즉시 정체 (829대) + 정체% 6-7% + 속도 3.8-5.5m/s (도시 정체 속도) ✅
    spawn_rate = 1200  # 시간당 1200대 유입 (균등 분산)
    # initial_density=0: 경계 진입로에서만 점진적 유입 (현실적 정체 형성)
    simulator.setup_vehicle_generation(spawn_rate, 'uniform', initial_density=0.0)

    print(f"\n[Interactive] {network.metadata.get('name', scenario)} 로드됨")
    print(f"  교차로: {len(network.intersections)}개  도로: {len(network.roads)}개")
    print("  인터랙티브 창이 열립니다...")
    print("  H=히트맵  I=교차로추가  R=도로추가  V=차량스폰  S=신호편집  Esc=일반")

    app = create_interactive_app(network, simulator)
    app.run()


# ------------------------------------------------------------------
# 1단계: 대화형 데모 (레거시)
# ------------------------------------------------------------------

def run_interactive_demo():
    """대화형 모드 - pygame 실시간 시각화"""
    print("=" * 55)
    print("  🚦 교통신호 최적화 분석 시스템")
    print("=" * 55)

    # 시나리오 선택
    print("\n시나리오 선택:")
    print("  1. 기본 4거리 교차로 (2×2)")
    print("  2. 3×3 격자 도로망")
    print("  3. 5×5 격자 도로망")
    choice = input("\n선택 (1-3, 기본값 1): ").strip() or "1"

    if choice == "2":
        network = setup_grid_network(3, 3, 250)
    elif choice == "3":
        network = setup_grid_network(5, 5, 200)
    else:
        network = setup_simple_4way_network()

    print(f"\n✓ '{network.metadata['name']}' 로드됨  "
          f"({len(network.intersections)}개 교차로, "
          f"{len(network.roads)}개 도로)")

    # 설정
    try:
        duration = float(input("시뮬레이션 시간 (초, 기본 300): ").strip() or "300")
    except ValueError:
        duration = 300.0
    try:
        vehicles = int(input("시간당 차량 수 (기본 100): ").strip() or "100")
    except ValueError:
        vehicles = 100

    print("\n신호 제어 전략:")
    print("  1. Fixed-Time 60초 사이클 (기본)")
    print("  2. Fixed-Time 80초 사이클")
    strat = input("\n선택 (1-2, 기본 1): ").strip() or "1"
    plan = 'uniform_80' if strat == "2" else 'uniform_60'

    # 시뮬레이터 생성
    simulator = Simulator(network, seed=config.RANDOM_SEED)
    create_fixed_time_controller(simulator, plan)

    # 실시간 렌더러
    renderer = create_renderer(simulator, enable_graphics=True)

    print("\n▶ 시뮬레이션 시작 (SPACE=일시정지, ↑↓=속도, Q=종료)")
    try:
        renderer.run_interactive_simulation(duration, vehicles, 'uniform')
    except KeyboardInterrupt:
        print("\n중단됨")

    # 결과 출력
    stats = simulator.get_simulation_stats()
    _print_stats(stats)


# ------------------------------------------------------------------
# 2단계: 전략 비교 모드
# ------------------------------------------------------------------

def run_comparison(network: RoadNetwork,
                   duration: float = 600.0,
                   vehicle_count: int = 150,
                   pattern: str = 'uniform',
                   output_dir: str = 'results'):
    """
    Fixed-Time vs Actuated 비교 시뮬레이션 (2단계 핵심)

    Args:
        network: 도로망
        duration: 시뮬레이션 시간 (초)
        vehicle_count: 시간당 차량 수
        pattern: 교통 패턴
        output_dir: 결과 저장 폴더
    """
    from optimization.actuated import create_actuated_controller
    from visualization.charts import TrafficCharts

    print("\n" + "=" * 55)
    print("  2단계: 신호 제어 전략 비교 분석")
    print("=" * 55)
    print(f"  네트워크: {network.metadata.get('name', '?')}")
    print(f"  시간: {duration}초 / 차량: {vehicle_count}대/시 / 패턴: {pattern}")

    strategies = {
        'Fixed-Time': lambda sim: create_fixed_time_controller(sim, 'uniform_60'),
        'Actuated': lambda sim: create_actuated_controller(sim),
    }

    collectors = {}

    for name, fn in strategies.items():
        print(f"\n[{name}] 실행 중...")
        _, collector = _run_single(
            network, name, fn, duration, vehicle_count, pattern
        )
        collectors[name] = collector

        # CSV 저장
        os.makedirs(output_dir, exist_ok=True)
        safe = name.replace(' ', '_').replace('/', '_')
        collector.save_csv(
            os.path.join(output_dir, f'{safe}_steps.csv')
        )
        collector.save_vehicle_csv(
            os.path.join(output_dir, f'{safe}_vehicles.csv')
        )

    # 요약 출력
    print("\n" + "=" * 55)
    print("  📊 비교 결과")
    print("=" * 55)
    baseline_delay = None
    for name, col in collectors.items():
        sm = col.get_summary()
        delay = sm.get('avg_delay', 0)
        if baseline_delay is None:
            baseline_delay = delay
        improvement = (
            f"  (Fixed-Time 대비 {(baseline_delay - delay) / max(baseline_delay, 0.01) * 100:+.1f}%)"
            if name != 'Fixed-Time' else ''
        )
        print(f"\n  [{name}]{improvement}")
        print(f"    완료 차량:    {sm.get('total_completed', 0):>6} 대")
        print(f"    평균 지체:    {delay:>6.1f} 초")
        print(f"    처리량:       {sm.get('avg_throughput_per_min', 0):>6.2f} 대/분")
        print(f"    대기행렬:     {sm.get('avg_queue_per_intersection', 0):>6.2f} 대/교차로")
        print(f"    도로 점유율:  {sm.get('avg_occupancy', 0):>6.1%}")

    # 차트 생성
    charts = TrafficCharts()
    for name, col in collectors.items():
        charts.add_result(name, col)

    charts.generate_all_charts(output_dir=output_dir, network=network)

    print(f"\n✅ 결과 저장 완료 → {output_dir}/")
    return collectors


# ------------------------------------------------------------------
# 3단계: 4가지 전략 비교 모드 (Fixed-Time / Actuated / GA / RL)
# ------------------------------------------------------------------

def run_stage3(network: RoadNetwork,
               duration: float = 600.0,
               vehicle_count: int = 150,
               pattern: str = 'uniform',
               output_dir: str = 'results',
               ga_generations: int = 20,
               ga_eval_duration: float = 60.0,
               rl_episodes: int = 10,
               rl_episode_duration: float = 120.0):
    """
    4가지 신호 제어 전략의 정량 비교 (3단계 핵심)

    순서:
      1. GA 최적화 (오프라인, 사전 실행)
      2. RL 사전 훈련 (멀티 에피소드)
      3. 4가지 전략 동일 환경 시뮬레이션
      4. 결과 집계 + 차트 생성 (9종)

    Args:
        network: 도로망
        duration: 최종 비교 시뮬레이션 시간 (초)
        vehicle_count: 시간당 차량 수
        pattern: 교통 패턴
        output_dir: 결과 저장 폴더
        ga_generations: GA 세대 수
        ga_eval_duration: GA 개체 평가 시간 (초)
        rl_episodes: RL 훈련 에피소드 수
        rl_episode_duration: RL 에피소드당 시간 (초)
    """
    from optimization.actuated import create_actuated_controller
    from optimization.genetic_algorithm import GeneticAlgorithmOptimizer
    from optimization.rl_agent import RLTrainer
    from visualization.charts import TrafficCharts

    print("\n" + "=" * 60)
    print("  3단계: 4-way 신호 제어 전략 비교 분석")
    print("=" * 60)
    print(f"  네트워크: {network.metadata.get('name', '?')}")
    print(f"  비교 시간: {duration}초 / 차량: {vehicle_count}대/시 / 패턴: {pattern}")
    os.makedirs(output_dir, exist_ok=True)

    # ── 1단계: GA 최적화 ──────────────────────────────────────────
    print(f"\n[GA 최적화] {ga_generations}세대 × {ga_eval_duration:.0f}s 평가...")
    ga_opt = GeneticAlgorithmOptimizer(
        network,
        eval_duration=ga_eval_duration,
        eval_vehicles=vehicle_count,
        seed=config.RANDOM_SEED
    )
    ga_opt.GENERATIONS = ga_generations
    ga_opt.optimize(pattern=pattern, verbose=True)

    plan = ga_opt.get_best_plan_summary()
    print(f"  GA 최적 지체: {plan.get('best_delay', 0):.1f}초")

    # ── 2단계: RL 사전 훈련 ──────────────────────────────────────
    print(f"\n[RL 훈련] {rl_episodes}에피소드 × {rl_episode_duration:.0f}s...")
    rl_trainer = RLTrainer(
        network,
        episodes=rl_episodes,
        episode_duration=rl_episode_duration,
        episode_vehicles=vehicle_count,
        seed=config.RANDOM_SEED
    )
    rl_trainer.train(pattern=pattern, verbose=True)

    # ── 3단계: 4가지 전략 비교 시뮬레이션 ───────────────────────
    def apply_fixed(sim):
        create_fixed_time_controller(sim, 'uniform_60')

    def apply_actuated(sim):
        create_actuated_controller(sim)

    def apply_ga(sim):
        ga_opt.apply_best_plan(sim)  # 오프라인 계획 적용, optimizer는 None

    def apply_rl(sim):
        rl_trainer.create_controller(sim)  # 추론 전용 컨트롤러

    strategies = {
        'Fixed-Time': apply_fixed,
        'Actuated': apply_actuated,
        'Genetic Algorithm': apply_ga,
        'Reinforcement Learning': apply_rl,
    }

    collectors = {}

    for name, fn in strategies.items():
        print(f"\n[{name}] 비교 시뮬레이션 실행 ({duration:.0f}s)...")
        _, collector = _run_single(
            network, name, fn, duration, vehicle_count, pattern
        )
        collectors[name] = collector

        safe = name.replace(' ', '_').replace('/', '_')
        collector.save_csv(os.path.join(output_dir, f'{safe}_steps.csv'))
        collector.save_vehicle_csv(
            os.path.join(output_dir, f'{safe}_vehicles.csv')
        )

    # ── 4단계: 결과 출력 + 차트 생성 ────────────────────────────
    print("\n" + "=" * 60)
    print("  3단계 비교 결과")
    print("=" * 60)

    baseline_delay = None
    for name, col in collectors.items():
        sm = col.get_summary()
        delay = sm.get('avg_delay', 0)
        if baseline_delay is None:
            baseline_delay = max(delay, 0.01)
        improvement = (
            f"  (Fixed-Time 대비 "
            f"{(baseline_delay - delay) / baseline_delay * 100:+.1f}%)"
            if name != 'Fixed-Time' else ''
        )
        print(f"\n  [{name}]{improvement}")
        print(f"    완료 차량:    {sm.get('total_completed', 0):>6} 대")
        print(f"    평균 지체:    {delay:>6.1f} 초")
        print(f"    처리량:       {sm.get('avg_throughput_per_min', 0):>6.2f} 대/분")
        print(f"    대기행렬:     {sm.get('avg_queue_per_intersection', 0):>6.2f} 대/교차로")
        print(f"    도로 점유율:  {sm.get('avg_occupancy', 0):>6.1%}")

    charts = TrafficCharts()
    for name, col in collectors.items():
        charts.add_result(name, col)

    charts.generate_all_charts(
        output_dir=output_dir,
        network=network,
        ga_optimizer=ga_opt,
        rl_trainer=rl_trainer
    )

    print(f"\n✅ 3단계 결과 저장 완료 → {output_dir}/")
    return collectors, ga_opt, rl_trainer


# ------------------------------------------------------------------
# 배치 모드
# ------------------------------------------------------------------

def run_batch_simulation(duration: float = 300.0,
                         vehicle_count: int = 100,
                         scenario: str = 'simple_4way'):
    """빠른 배치 테스트 (그래픽 없음)"""
    print(f"🚦 배치 시뮬레이션: {scenario} / {duration}s / {vehicle_count}대/시")

    if scenario == 'simple_4way':
        network = setup_simple_4way_network()
    elif scenario.startswith('grid_'):
        parts = scenario.split('_')[1].split('x')
        rows, cols = int(parts[0]), int(parts[1])
        network = setup_grid_network(rows, cols)
    else:
        network = setup_simple_4way_network()

    simulator = Simulator(network, seed=config.RANDOM_SEED)
    create_fixed_time_controller(simulator, 'uniform_60')
    simulator.run(duration, vehicle_count, 'uniform', verbose=True)

    _print_stats(simulator.get_simulation_stats())


# ------------------------------------------------------------------
# 유틸
# ------------------------------------------------------------------

def _print_stats(stats: dict):
    """시뮬레이션 통계 출력"""
    print("\n" + "=" * 40)
    print(f"  시간: {stats['current_time']:.1f}s  "
          f"생성: {stats['total_vehicles_created']}대  "
          f"완료: {stats['completed_vehicles']}대")
    s = stats.get('summary', {})
    if s:
        print(f"  평균 지체:   {s.get('avg_delay', 0):.2f}초")
        print(f"  처리량:      {s.get('throughput', 0)}대 (누적)")
        print(f"  대기행렬:    {s.get('avg_queue', 0):.2f}대/교차로")
        print(f"  도로 점유율: {s.get('occupancy', 0):.1%}")
    print("=" * 40)


# ------------------------------------------------------------------
# 진입점
# ------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Traffic Signal Optimization System v2.0"
    )
    parser.add_argument('--interactive', action='store_true',
                        help='4단계: 인터랙티브 GUI (멀티에이전트 실시간 최적화)')
    parser.add_argument('--batch', action='store_true',
                        help='배치 모드 (그래픽 없음)')
    parser.add_argument('--compare', action='store_true',
                        help='2단계: Fixed-Time vs Actuated 비교')
    parser.add_argument('--stage3', action='store_true',
                        help='3단계: Fixed-Time / Actuated / GA / RL 4-way 비교')
    parser.add_argument('--ga-generations', type=int, default=20,
                        help='GA 세대 수 (기본 20)')
    parser.add_argument('--ga-eval', type=float, default=60.0,
                        help='GA 개체 평가 시간 초 (기본 60)')
    parser.add_argument('--rl-episodes', type=int, default=10,
                        help='RL 훈련 에피소드 수 (기본 10)')
    parser.add_argument('--rl-ep-duration', type=float, default=120.0,
                        help='RL 에피소드당 시간 초 (기본 120)')
    parser.add_argument('--scenario', type=str, default='simple_4way',
                        help='시나리오 (simple_4way | grid_3x3 | grid_5x5)')
    parser.add_argument('--duration', type=float, default=300.0,
                        help='시뮬레이션 시간 (초)')
    parser.add_argument('--vehicles', type=int, default=100,
                        help='시간당 기본 차량 수')
    parser.add_argument('--pattern', type=str, default='uniform',
                        choices=['uniform', 'rush_hour', 'random'],
                        help='교통 패턴')
    parser.add_argument('--output', type=str, default='results',
                        help='결과 저장 폴더')
    parser.add_argument('--osm', type=str, default='',
                        help='실제 도로망 프리셋 (강남역|올림픽대로|판교분기점|홍대입구|여의도환승|한남대교북단|사당역)')

    args = parser.parse_args()

    # 시나리오 → 네트워크
    def build_network(scenario: str) -> RoadNetwork:
        if scenario == 'simple_4way':
            return setup_simple_4way_network()
        if scenario.startswith('grid_'):
            parts = scenario.split('_')[1].split('x')
            rows, cols = int(parts[0]), int(parts[1])
            return setup_grid_network(rows, cols)
        return setup_simple_4way_network()

    if args.interactive or (not args.stage3 and not args.compare and not args.batch):
        run_interactive(args.scenario, args.vehicles, osm_preset=args.osm)
    elif args.stage3:
        network = build_network(args.scenario)
        run_stage3(
            network,
            duration=args.duration,
            vehicle_count=args.vehicles,
            pattern=args.pattern,
            output_dir=args.output,
            ga_generations=args.ga_generations,
            ga_eval_duration=args.ga_eval,
            rl_episodes=args.rl_episodes,
            rl_episode_duration=args.rl_ep_duration,
        )
    elif args.compare:
        network = build_network(args.scenario)
        run_comparison(network, args.duration, args.vehicles,
                       args.pattern, args.output)
    elif args.batch:
        run_batch_simulation(args.duration, args.vehicles, args.scenario)


if __name__ == '__main__':
    main()
