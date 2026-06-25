"""
유전 알고리즘 기반 교통신호 최적화
Genetic Algorithm for Traffic Signal Timing Optimization

염색체 인코딩:
  각 교차로 → {cycle_length(40~120s), ns_ratio(0.25~0.75)}
  cycle_length: 총 신호 사이클 시간
  ns_ratio: 남북 방향에 할당되는 초록 시간 비율 (동서는 1-ns_ratio)

적합도 함수:
  단기 시뮬레이션의 평균 지체 최소화 (음수 변환)
"""

import copy
import random
import numpy as np
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field
import config
from simulation.simulator import Simulator


# ------------------------------------------------------------------
# 데이터 클래스
# ------------------------------------------------------------------

@dataclass
class Chromosome:
    """
    신호 타이밍 계획을 나타내는 염색체

    Attributes:
        genes: {교차로 ID: {'cycle_length': float, 'ns_ratio': float}}
        fitness: 평가된 적합도 (-avg_delay; 높을수록 우수)
    """
    genes: Dict[str, Dict]
    fitness: float = -float('inf')

    def __lt__(self, other: 'Chromosome') -> bool:
        return self.fitness < other.fitness


# ------------------------------------------------------------------
# 유전 알고리즘 최적화기
# ------------------------------------------------------------------

class GeneticAlgorithmOptimizer:
    """
    유전 알고리즘으로 교차로별 신호 타이밍을 최적화

    사용 흐름:
        ga = GeneticAlgorithmOptimizer(network, eval_duration=60)
        best = ga.optimize(pattern='uniform')
        ga.apply_best_plan(simulator)   # 비교 시뮬레이션에 적용
    """

    # ── GA 파라미터 ───────────────────────────────────────────────
    POPULATION_SIZE: int = 15
    GENERATIONS: int = 20
    ELITE_SIZE: int = 2          # 엘리트 보존 개수
    CROSSOVER_RATE: float = 0.8
    MUTATION_RATE: float = 0.35  # 유전자(교차로)별 변이 확률
    TOURNAMENT_SIZE: int = 3     # 토너먼트 선택 크기

    # 변이 표준편차
    MUTATION_STD_CYCLE: float = 6.0    # 사이클 길이 변이 (초)
    MUTATION_STD_RATIO: float = 0.06   # NS 비율 변이

    # 타이밍 경계
    MIN_CYCLE: float = 40.0
    MAX_CYCLE: float = 120.0
    MIN_NS_RATIO: float = 0.25
    MAX_NS_RATIO: float = 0.75

    def __init__(self, network, eval_duration: float = 60.0,
                 eval_vehicles: int = 300, seed: Optional[int] = None):
        """
        Args:
            network: RoadNetwork 객체
            eval_duration: 개체 평가용 시뮬레이션 시간 (초)
            eval_vehicles: 평가 시 시간당 차량 수
            seed: 난수 시드
        """
        self.network = network
        self.eval_duration = eval_duration
        self.eval_vehicles = eval_vehicles
        self.seed = seed if seed is not None else config.RANDOM_SEED

        self.best_chromosome: Optional[Chromosome] = None
        self.fitness_history: List[float] = []      # 세대별 최고 적합도
        self.avg_fitness_history: List[float] = []  # 세대별 평균 적합도
        self.generation: int = 0

        random.seed(self.seed)
        np.random.seed(self.seed)

    # ------------------------------------------------------------------
    # 공개 API
    # ------------------------------------------------------------------

    def optimize(self, pattern: str = 'uniform',
                 verbose: bool = True) -> Chromosome:
        """
        GA 최적화 실행

        Args:
            pattern: 교통 패턴 ('uniform' | 'rush_hour' | 'random')
            verbose: 세대별 진행 상황 출력 여부

        Returns:
            최적 Chromosome
        """
        # ── 초기 집단 ──────────────────────────────────────────────
        population: List[Chromosome] = [
            self._random_chromosome() for _ in range(self.POPULATION_SIZE)
        ]

        for gen in range(self.GENERATIONS):
            self.generation = gen + 1

            # ── 적합도 평가 (미평가 개체만) ───────────────────────
            for chrom in population:
                if chrom.fitness == -float('inf'):
                    chrom.fitness = self._evaluate(chrom, pattern)

            # ── 정렬 (내림차순: 높은 적합도가 앞) ─────────────────
            population.sort(reverse=True)

            best_f = population[0].fitness
            avg_f = sum(c.fitness for c in population) / len(population)
            self.fitness_history.append(best_f)
            self.avg_fitness_history.append(avg_f)

            if verbose:
                print(f"  [GA 세대 {gen+1:2d}/{self.GENERATIONS}] "
                      f"최적 지체: {-best_f:5.1f}s  "
                      f"평균: {-avg_f:5.1f}s")

            if (self.best_chromosome is None or
                    best_f > self.best_chromosome.fitness):
                self.best_chromosome = copy.deepcopy(population[0])

            if gen == self.GENERATIONS - 1:
                break  # 마지막 세대는 다음 집단 불필요

            # ── 다음 세대 생성 ─────────────────────────────────────
            new_pop: List[Chromosome] = population[:self.ELITE_SIZE]  # 엘리트

            while len(new_pop) < self.POPULATION_SIZE:
                p1 = self._tournament_select(population)
                p2 = self._tournament_select(population)

                if random.random() < self.CROSSOVER_RATE:
                    c1, c2 = self._crossover(p1, p2)
                else:
                    c1 = copy.deepcopy(p1)
                    c2 = copy.deepcopy(p2)

                c1 = self._mutate(c1)
                c2 = self._mutate(c2)
                new_pop.extend([c1, c2])

            population = new_pop[:self.POPULATION_SIZE]

        return self.best_chromosome

    def apply_best_plan(self, simulator: Simulator):
        """
        최적 타이밍 계획을 시뮬레이터의 신호등에 적용

        Args:
            simulator: Simulator 객체 (signal_controllers가 이미 초기화된 상태)
        """
        chrom = self.best_chromosome
        if chrom is None:
            return
        self._apply_chromosome(simulator, chrom)

    # ------------------------------------------------------------------
    # 내부 메서드
    # ------------------------------------------------------------------

    def _random_chromosome(self) -> Chromosome:
        """무작위 염색체 생성"""
        genes = {
            int_id: {
                'cycle_length': random.uniform(self.MIN_CYCLE, self.MAX_CYCLE),
                'ns_ratio': random.uniform(self.MIN_NS_RATIO, self.MAX_NS_RATIO),
            }
            for int_id in self.network.intersections
        }
        return Chromosome(genes=genes)

    def _evaluate(self, chromosome: Chromosome, pattern: str) -> float:
        """
        단기 시뮬레이션으로 염색체 적합도 계산

        Returns:
            float: 적합도 (−avg_delay; 높을수록 좋음)
        """
        sim = Simulator(self.network, seed=self.seed)
        self._apply_chromosome(sim, chromosome)
        sim.run(self.eval_duration, self.eval_vehicles, pattern, verbose=False)

        stats = sim.get_simulation_stats()
        metrics = stats['metrics']

        if (stats['completed_vehicles'] > 0
                and metrics.get('avg_delay')):
            return -metrics['avg_delay'][-1]
        elif metrics.get('avg_queue_length'):
            # 완료 차량이 없을 경우 대기행렬 기반 proxy
            return -(metrics['avg_queue_length'][-1] * 5.0)
        else:
            return -999.0

    def _apply_chromosome(self, simulator: Simulator, chromosome: Chromosome):
        """염색체의 타이밍 계획을 시뮬레이터에 적용 (내부용)"""
        n_phases_overhead = config.YELLOW_TIME + config.ALL_RED_TIME

        for int_id, ctrl in simulator.signal_controllers.items():
            if not ctrl.traffic_lights:
                continue

            tl = ctrl.traffic_lights[0]
            gene = chromosome.genes.get(int_id)
            if gene is None or not tl.phases:
                continue

            num_phases = len(tl.phases)
            overhead_total = n_phases_overhead * num_phases
            effective_green = max(
                gene['cycle_length'] - overhead_total,
                config.MINIMUM_GREEN_TIME * num_phases
            )

            ns_ratio = gene['ns_ratio']
            ratios = [ns_ratio, 1.0 - ns_ratio]  # Phase 0: N-S, Phase 1: E-W

            for i, phase in enumerate(tl.phases):
                ratio = ratios[i % 2] if i < 2 else 0.5
                duration = max(effective_green * ratio,
                               config.MINIMUM_GREEN_TIME)
                duration = min(duration, config.MAXIMUM_GREEN_TIME)
                phase.duration = duration

    def _tournament_select(self, population: List[Chromosome]) -> Chromosome:
        """토너먼트 선택 (크기 TOURNAMENT_SIZE)"""
        candidates = random.sample(
            population, min(self.TOURNAMENT_SIZE, len(population))
        )
        return max(candidates, key=lambda c: c.fitness)

    def _crossover(self, p1: Chromosome,
                   p2: Chromosome) -> Tuple[Chromosome, Chromosome]:
        """
        균일 교차 (Uniform Crossover)

        교차로마다 독립적으로 부모 선택 (50% 확률)
        """
        g1, g2 = {}, {}
        all_ids = set(p1.genes.keys()) | set(p2.genes.keys())

        for int_id in all_ids:
            g1_base = p1.genes.get(int_id) or p2.genes.get(int_id)
            g2_base = p2.genes.get(int_id) or p1.genes.get(int_id)
            if random.random() < 0.5:
                g1[int_id] = copy.deepcopy(g1_base)
                g2[int_id] = copy.deepcopy(g2_base)
            else:
                g1[int_id] = copy.deepcopy(g2_base)
                g2[int_id] = copy.deepcopy(g1_base)

        return Chromosome(genes=g1), Chromosome(genes=g2)

    def _mutate(self, chromosome: Chromosome) -> Chromosome:
        """
        가우시안 변이

        각 교차로 유전자를 MUTATION_RATE 확률로 변이
          - cycle_length ← clamp(N(μ, σ_cycle), MIN, MAX)
          - ns_ratio     ← clamp(N(μ, σ_ratio), MIN, MAX)
        """
        for int_id in chromosome.genes:
            if random.random() < self.MUTATION_RATE:
                gene = chromosome.genes[int_id]
                gene['cycle_length'] = float(np.clip(
                    gene['cycle_length']
                    + np.random.normal(0, self.MUTATION_STD_CYCLE),
                    self.MIN_CYCLE, self.MAX_CYCLE
                ))
                gene['ns_ratio'] = float(np.clip(
                    gene['ns_ratio']
                    + np.random.normal(0, self.MUTATION_STD_RATIO),
                    self.MIN_NS_RATIO, self.MAX_NS_RATIO
                ))
        chromosome.fitness = -float('inf')  # 재평가 필요 표시
        return chromosome

    # ------------------------------------------------------------------
    # 결과 조회
    # ------------------------------------------------------------------

    def get_best_plan_summary(self) -> Dict:
        """최적 타이밍 계획 요약"""
        if self.best_chromosome is None:
            return {}

        summary = {
            'generations': self.generation,
            'best_fitness': self.best_chromosome.fitness,
            'best_delay': -self.best_chromosome.fitness,
            'intersections': {}
        }

        overhead = config.YELLOW_TIME + config.ALL_RED_TIME
        for int_id, gene in self.best_chromosome.genes.items():
            effective = gene['cycle_length'] - overhead * 2
            summary['intersections'][int_id] = {
                'cycle_length': round(gene['cycle_length'], 1),
                'ns_green': round(effective * gene['ns_ratio'], 1),
                'ew_green': round(effective * (1 - gene['ns_ratio']), 1),
                'ns_ratio': round(gene['ns_ratio'], 3),
            }
        return summary


def create_ga_controller(simulator: Simulator,
                          ga_optimizer: GeneticAlgorithmOptimizer):
    """
    GA 최적 계획을 적용하는 팩토리 함수

    Args:
        simulator: Simulator 객체
        ga_optimizer: 이미 optimize()를 완료한 GeneticAlgorithmOptimizer

    Notes:
        GA는 오프라인 최적화기이므로 optimizer를 별도로 설정하지 않음.
        Fixed-Time 방식으로 최적화된 타이밍만 적용.
    """
    ga_optimizer.apply_best_plan(simulator)
