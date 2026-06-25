"""
에이전트 코디네이터 — 그림자 시뮬레이션 기반 신호 전략 최적화.

체증 감지 시 백그라운드 스레드에서 Actuated / Heuristic / Fixed-Time / GA
4가지 전략을 SHADOW_DURATION 초 그림자 시뮬레이션으로 평가하고
최적 전략을 라이브 시뮬레이터에 적용한다.
"""

import copy
import threading
import queue as Q
from typing import Callable, Dict, List, Optional

import config
from agents.base_agent import BaseAgent, AgentRole
from simulation.simulator import Simulator


class OptimizationResult:
    """단일 신호 전략의 그림자 시뮬레이션 평가 결과."""

    def __init__(self, strategy: str, delay: float, queue_len: float,
                 cleared_pct: float, apply_fn: Callable):
        """
        Args:
            strategy: 전략 이름
            delay: 평균 지체 (초)
            queue_len: 평균 대기행렬 (대)
            cleared_pct: 초기 대비 체증 해소율 (0~1)
            apply_fn: 라이브 시뮬레이터에 적용할 콜백 ``(Simulator) -> None``
        """
        self.strategy = strategy
        self.delay = delay
        self.queue_len = queue_len
        self.cleared_pct = cleared_pct
        self.apply_fn = apply_fn

    def as_dict(self) -> Dict:
        return {
            'delay': self.delay,
            'queue': self.queue_len,
            'cleared_pct': self.cleared_pct,
        }


class AgentCoordinator(BaseAgent):
    """
    체증 감지 시 백그라운드에서 신호 전략을 평가하고 최적안을 추천하는 코디네이터.

    사용 흐름:
        1. CongestionMonitor 또는 GUI가 trigger_optimization() 호출
        2. 백그라운드 스레드에서 _evaluate_all_strategies() 실행
        3. 결과는 result_queue에 적재; poll_result()로 GUI가 소비
    """

    SHADOW_DURATION = 60.0  # 전략 평가용 그림자 시뮬레이션 시간 (초)
    SHADOW_VEHICLES = 300   # 그림자 시뮬레이션 시간당 차량 수

    def __init__(self, network, live_simulator: Simulator,
                 result_queue: Optional[Q.Queue] = None):
        """
        Args:
            network: RoadNetwork 객체
            live_simulator: 실시간 Simulator (상태 스냅샷용)
            result_queue: 결과 전달용 큐. None 이면 내부 생성.
        """
        super().__init__('coordinator', AgentRole.COORDINATOR)
        self.network = network
        self.live_simulator = live_simulator
        self.result_queue = result_queue or Q.Queue(maxsize=20)

        self._busy = False
        self._last_result: Optional[Dict] = None
        self._thread: Optional[threading.Thread] = None

    # ── Public API ────────────────────────────────────────────────────

    def trigger_optimization(self, congestion_payload: Dict):
        """백그라운드 최적화 시작. 이미 실행 중이면 무시."""
        if self._busy:
            return
        self._busy = True
        self._thread = threading.Thread(
            target=self._run_optimization,
            args=(congestion_payload,),
            daemon=True,
            name='coordinator-thread',
        )
        self._thread.start()

    def poll_result(self) -> Optional[Dict]:
        """비블로킹 결과 조회. 결과 없으면 None 반환."""
        try:
            return self.result_queue.get_nowait()
        except Q.Empty:
            return None

    def is_busy(self) -> bool:
        return self._busy

    # ── 백그라운드 스레드 ─────────────────────────────────────────────

    def _run_optimization(self, payload: Dict):
        try:
            results = self._evaluate_all_strategies(payload)
            if not results:
                return

            winner = min(results, key=lambda r: r.delay)
            self.log(f"최적 전략: {winner.strategy} (지체={winner.delay:.1f}s)")

            result_dict = {
                'winner': winner.strategy,
                'results': {r.strategy: r.as_dict() for r in results},
                'apply_fn': winner.apply_fn,
                'sim_time': self.live_simulator.current_time,
            }
            self._last_result = result_dict
            try:
                self.result_queue.put_nowait(result_dict)
            except Q.Full:
                pass
            self.send('*', 'RESULT', result_dict)
        except Exception as e:
            self.log(f"오류: {e}")
        finally:
            self._busy = False

    def _evaluate_all_strategies(self, payload: Dict) -> List[OptimizationResult]:
        """각 전략별 그림자 시뮬레이션을 실행하고 결과 목록 반환."""
        from optimization.fixed_time import create_fixed_time_controller
        from optimization.actuated import create_actuated_controller

        initial_queue = self._total_queue(self.live_simulator)

        strategies: List = [
            ('Actuated',
             lambda sim: create_actuated_controller(sim)),
            ('Heuristic',
             lambda sim: self._apply_heuristic(sim, payload)),
            ('Fixed-Time 45s',
             lambda sim: create_fixed_time_controller(sim, 'uniform_45')),
        ]

        # 소규모 네트워크에서만 GA 추가 (실행 시간 과다 방지)
        if len(self.network.intersections) <= 6:
            try:
                from optimization.genetic_algorithm import GeneticAlgorithmOptimizer

                def apply_ga(sim: Simulator):
                    ga = GeneticAlgorithmOptimizer(
                        self.network,
                        eval_duration=20.0,
                        eval_vehicles=self.SHADOW_VEHICLES,
                        seed=config.RANDOM_SEED,
                    )
                    ga.GENERATIONS = 5
                    ga.POPULATION_SIZE = 8
                    ga.optimize(verbose=False)
                    ga.apply_best_plan(sim)

                strategies.append(('Genetic Algorithm', apply_ga))
            except Exception:
                pass

        results = []
        for name, apply_fn in strategies:
            try:
                result = self._run_shadow(name, apply_fn, initial_queue)
                if result:
                    results.append(result)
            except Exception as e:
                self.log(f"[{name}] 평가 실패: {e}")
        return results

    def _run_shadow(self, strategy_name: str, apply_fn: Callable,
                    initial_queue: float) -> Optional[OptimizationResult]:
        """
        단일 전략을 그림자 시뮬레이션으로 평가.

        Args:
            strategy_name: 전략 이름
            apply_fn: ``(Simulator) -> None`` 형태의 전략 적용 함수
            initial_queue: 최적화 시작 시점의 총 대기 차량 수 (cleared_pct 계산용)

        Returns:
            OptimizationResult, 실패 시 None
        """
        shadow_network = copy.deepcopy(self.network)
        shadow_sim = Simulator(shadow_network, seed=config.RANDOM_SEED + 99)
        apply_fn(shadow_sim)
        shadow_sim.run(
            duration=self.SHADOW_DURATION,
            base_vehicle_volume=self.SHADOW_VEHICLES,
            traffic_pattern='uniform',
            verbose=False,
        )

        metrics = shadow_sim.get_simulation_stats()['metrics']
        delay = metrics['avg_delay'][-1] if metrics.get('avg_delay') else 50.0
        queue = (metrics['avg_queue_length'][-1]
                 if metrics.get('avg_queue_length') else 10.0)
        cleared = max(0.0, 1.0 - self._total_queue(shadow_sim)
                      / max(initial_queue, 1.0))

        # 기본값 인자로 루프 변수를 클로저에 고정 (Python 클로저 캡처 특성 대응)
        def live_apply(live_sim: Simulator,
                       _fn: Callable = apply_fn) -> None:
            _fn(live_sim)

        return OptimizationResult(
            strategy=strategy_name,
            delay=delay,
            queue_len=queue,
            cleared_pct=cleared,
            apply_fn=live_apply,
        )

    def _total_queue(self, simulator: Simulator) -> float:
        """시뮬레이터 전체 차선의 차량 수 합산."""
        return sum(
            len(lane.vehicles)
            for road in simulator.network.roads.values()
            for lane in road.lanes
        )

    def _apply_heuristic(self, simulator: Simulator, payload: Dict):
        """
        혼잡 방향에 녹색 시간 75%를 집중하는 적응형 휴리스틱.

        Args:
            simulator: 전략을 적용할 Simulator
            payload: ``{'worst': CongestionEvent}`` 형태.
                     worst 가 없으면 무동작.
        """
        worst = payload.get('worst')
        if worst is None:
            return
        congested_dirs = set(worst.affected_directions)
        for ctrl in simulator.signal_controllers.values():
            if not ctrl.traffic_lights:
                continue
            for phase in ctrl.traffic_lights[0].phases:
                if set(phase.green_directions) & congested_dirs:
                    phase.duration = config.MAXIMUM_GREEN_TIME * 0.75
                else:
                    phase.duration = max(
                        config.MINIMUM_GREEN_TIME,
                        config.MAXIMUM_GREEN_TIME * 0.25,
                    )

    # ── BaseAgent 구현 ────────────────────────────────────────────────

    def act(self, state: Dict) -> Dict:
        return {'busy': self._busy, 'last_result': self._last_result}

    def explain(self) -> str:
        if self._last_result is None:
            return "코디네이터: 최적화 미실행"
        winner = self._last_result['winner']
        result = self._last_result['results'].get(winner, {})
        return (f"코디네이터: {winner} 선택 "
                f"(지체={result.get('delay', 0):.1f}s, "
                f"해소율={result.get('cleared_pct', 0):.0%})")
