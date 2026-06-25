import copy
import threading
import time
import queue as Q
from typing import Dict, List, Optional, Callable
import config
from agents.base_agent import BaseAgent, AgentRole
from simulation.simulator import Simulator

class OptimizationResult:
    def __init__(self, strategy: str, delay: float, queue_len: float,
                 cleared_pct: float, apply_fn: Callable):
        self.strategy = strategy
        self.delay = delay
        self.queue_len = queue_len
        self.cleared_pct = cleared_pct
        self.apply_fn = apply_fn  # callable: (live_simulator) -> None

    def as_dict(self) -> Dict:
        return {
            'delay': self.delay,
            'queue': self.queue_len,
            'cleared_pct': self.cleared_pct,
        }

class AgentCoordinator(BaseAgent):
    """
    Runs shadow simulations for each strategy (Fixed/Actuated/GA/Heuristic)
    in a background thread when triggered by CongestionMonitor.

    Result is placed in result_queue for the GUI to consume.
    """

    SHADOW_DURATION = 60.0     # seconds of shadow simulation per strategy
    SHADOW_VEHICLES = 300      # vehicle rate during shadow eval

    def __init__(self, network, live_simulator,
                 result_queue: Optional[Q.Queue] = None):
        super().__init__('coordinator', AgentRole.COORDINATOR)
        self.network = network
        self.live_simulator = live_simulator
        self.result_queue = result_queue or Q.Queue(maxsize=20)

        self._busy = False
        self._last_result: Optional[Dict] = None
        self._thread: Optional[threading.Thread] = None

    # ── Public API ────────────────────────────────────────────────────────────
    def trigger_optimization(self, congestion_payload: Dict):
        """Called by monitor (or GUI) to start background optimization."""
        if self._busy:
            return  # already running
        self._busy = True
        self._thread = threading.Thread(
            target=self._run_optimization,
            args=(congestion_payload,),
            daemon=True,
            name='coordinator-thread'
        )
        self._thread.start()

    def poll_result(self) -> Optional[Dict]:
        """Non-blocking poll. Returns result dict or None."""
        try:
            return self.result_queue.get_nowait()
        except Q.Empty:
            return None

    def is_busy(self) -> bool:
        return self._busy

    # ── Background thread ─────────────────────────────────────────────────────
    def _run_optimization(self, payload: Dict):
        try:
            results = self._evaluate_all_strategies(payload)
            if not results:
                self._busy = False
                return

            winner = min(results, key=lambda r: r.delay)
            self.log(f"최적 전략: {winner.strategy} "
                     f"지체={winner.delay:.1f}s")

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
        """Run shadow sims for each strategy and collect results."""
        from optimization.fixed_time import create_fixed_time_controller
        from optimization.actuated import create_actuated_controller

        # Snapshot current queue lengths (for cleared_pct calculation)
        initial_queue = self._total_queue(self.live_simulator)

        strategies_to_test = [
            ('Actuated', lambda sim: create_actuated_controller(sim)),
            ('Heuristic', lambda sim: self._apply_heuristic(sim, payload)),
            ('Fixed-Time 45s', lambda sim: create_fixed_time_controller(sim, 'uniform_45')),
        ]

        # Try GA only if available and not too slow (skip if network is large)
        if len(self.network.intersections) <= 6:
            try:
                from optimization.genetic_algorithm import GeneticAlgorithmOptimizer
                def apply_ga(sim, _ga=None):
                    ga = GeneticAlgorithmOptimizer(
                        self.network,
                        eval_duration=20.0,
                        eval_vehicles=self.SHADOW_VEHICLES,
                        seed=config.RANDOM_SEED
                    )
                    ga.GENERATIONS = 5
                    ga.POPULATION_SIZE = 8
                    ga.optimize(verbose=False)
                    ga.apply_best_plan(sim)
                strategies_to_test.append(('Genetic Algorithm', apply_ga))
            except Exception:
                pass

        results = []
        for name, apply_fn in strategies_to_test:
            try:
                r = self._run_shadow(name, apply_fn, initial_queue)
                if r:
                    results.append(r)
            except Exception as e:
                self.log(f"[{name}] 평가 실패: {e}")

        return results

    def _run_shadow(self, strategy_name: str, apply_fn: Callable,
                    initial_queue: float) -> Optional[OptimizationResult]:
        """Shadow 시뮬레이션으로 신호 전략 자체의 성능 평가."""
        shadow_network = copy.deepcopy(self.network)
        shadow_sim = Simulator(shadow_network, seed=config.RANDOM_SEED + 99)
        apply_fn(shadow_sim)

        shadow_sim.run(
            duration=self.SHADOW_DURATION,
            base_vehicle_volume=self.SHADOW_VEHICLES,
            traffic_pattern='uniform',
            verbose=False
        )
        stats = shadow_sim.get_simulation_stats()
        mh = stats['metrics']

        delay = mh['avg_delay'][-1] if mh.get('avg_delay') else 50.0
        queue = mh['avg_queue_length'][-1] if mh.get('avg_queue_length') else 10.0
        final_q = self._total_queue(shadow_sim)
        cleared = max(0.0, 1.0 - (final_q / max(initial_queue, 1.0)))

        _name = strategy_name
        _apply = apply_fn
        def live_apply(live_sim, _n=_name, _f=_apply):
            _f(live_sim)

        return OptimizationResult(
            strategy=strategy_name,
            delay=delay,
            queue_len=queue,
            cleared_pct=cleared,
            apply_fn=live_apply,
        )

    def _total_queue(self, simulator) -> float:
        return sum(
            len(lane.vehicles)
            for road in simulator.network.roads.values()
            for lane in road.lanes
        )

    def _apply_heuristic(self, simulator, payload: Dict):
        """
        Adaptive heuristic: give 75% green to congested directions.
        payload may have 'worst' CongestionEvent.
        """
        worst = payload.get('worst')
        if worst is None:
            return
        congested_dirs = set(worst.affected_directions)
        for int_id, ctrl in simulator.signal_controllers.items():
            if not ctrl.traffic_lights:
                continue
            tl = ctrl.traffic_lights[0]
            for phase in tl.phases:
                green_dirs = set(phase.green_directions)
                if green_dirs & congested_dirs:
                    phase.duration = config.MAXIMUM_GREEN_TIME * 0.75
                else:
                    phase.duration = max(
                        config.MINIMUM_GREEN_TIME,
                        config.MAXIMUM_GREEN_TIME * 0.25
                    )

    def act(self, state: Dict) -> Dict:
        return {'busy': self._busy, 'last_result': self._last_result}

    def explain(self) -> str:
        if self._last_result is None:
            return "코디네이터: 최적화 미실행"
        w = self._last_result['winner']
        rs = self._last_result['results']
        r = rs.get(w, {})
        return (f"코디네이터: {w} 선택 "
                f"(지체={r.get('delay', 0):.1f}s, "
                f"해소율={r.get('cleared_pct', 0):.0%})")
