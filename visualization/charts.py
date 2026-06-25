"""
분석 차트 생성 모듈 (matplotlib 기반)
Post-Simulation Analysis Charts - Strategy Comparison Visualizations
"""

import os
from typing import Dict, List, Optional


def _import_matplotlib():
    """matplotlib 가용 여부 확인 및 임포트 (한글 폰트 설정 포함)"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches
        import numpy as np
        import warnings

        # 한글 지원 폰트 설정 (Windows: Malgun Gothic, Linux: NanumGothic)
        import platform
        if platform.system() == 'Windows':
            font_candidates = ['Malgun Gothic', 'Gulim', 'Dotum']
        else:
            font_candidates = ['NanumGothic', 'NanumBarunGothic', 'DejaVu Sans']

        import matplotlib.font_manager as fm
        available = {f.name for f in fm.fontManager.ttflist}
        chosen = next((f for f in font_candidates if f in available), None)
        if chosen:
            plt.rcParams['font.family'] = chosen
        plt.rcParams['axes.unicode_minus'] = False  # 마이너스 기호 깨짐 방지
        warnings.filterwarnings('ignore', category=UserWarning,
                                module='matplotlib')

        return plt, mpatches, np
    except ImportError:
        return None, None, None


class TrafficCharts:
    """
    교통 시뮬레이션 분석 차트 생성기

    지원 차트:
    1. 전략별 평균 지체 비교 막대 그래프
    2. 시간에 따른 처리량 선 그래프
    3. 시간에 따른 대기행렬 선 그래프
    4. 도로 구간별 점유율 히트맵
    5. 전략 종합 성능 레이더 차트
    """

    # 전략별 색상
    STRATEGY_COLORS = {
        'Fixed-Time': '#2196F3',
        'Actuated': '#4CAF50',
        'Genetic Algorithm': '#FF9800',
        'Reinforcement Learning': '#E91E63',
    }
    DEFAULT_COLORS = ['#2196F3', '#4CAF50', '#FF9800', '#E91E63',
                      '#9C27B0', '#00BCD4']

    def __init__(self):
        self.results: Dict[str, object] = {}  # {strategy: MetricsCollector}
        self.summaries: Dict[str, Dict] = {}  # {strategy: summary_dict}

    def add_result(self, strategy_name: str, collector):
        """
        전략 시뮬레이션 결과 추가

        Args:
            strategy_name: 전략 이름 (범례 라벨)
            collector: MetricsCollector 인스턴스
        """
        self.results[strategy_name] = collector
        self.summaries[strategy_name] = collector.get_summary()

    def _get_color(self, strategy_name: str, idx: int) -> str:
        return self.STRATEGY_COLORS.get(
            strategy_name, self.DEFAULT_COLORS[idx % len(self.DEFAULT_COLORS)]
        )

    # ------------------------------------------------------------------
    # 차트 1: 평균 지체 비교 막대 그래프
    # ------------------------------------------------------------------

    def plot_delay_comparison(self, save_path: Optional[str] = None,
                              show: bool = False):
        """
        전략별 평균 지체(초)를 비교하는 막대 그래프

        Args:
            save_path: 이미지 저장 경로 (None이면 저장 안 함)
            show: 화면 표시 여부
        """
        plt, mpatches, np = _import_matplotlib()
        if plt is None:
            print("  matplotlib 미설치 - 차트 생략")
            return

        strategies = list(self.summaries.keys())
        avg_delays = [self.summaries[s].get('avg_delay', 0) for s in strategies]
        std_delays = [self.summaries[s].get('std_delay', 0) for s in strategies]
        colors = [self._get_color(s, i) for i, s in enumerate(strategies)]

        fig, ax = plt.subplots(figsize=(9, 5))
        x = np.arange(len(strategies))
        bars = ax.bar(x, avg_delays, yerr=std_delays, capsize=5,
                      color=colors, alpha=0.85, edgecolor='white', linewidth=1.2)

        # Fixed-Time 대비 개선율 표시
        baseline = avg_delays[0] if avg_delays[0] > 0 else 1.0
        for bar, delay, strategy in zip(bars, avg_delays, strategies):
            improvement = (baseline - delay) / baseline * 100
            label = (f"{delay:.1f}s"
                     if strategy == strategies[0]
                     else f"{delay:.1f}s\n({improvement:+.1f}%)")
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + max(std_delays) * 0.1,
                    label, ha='center', va='bottom', fontsize=9, fontweight='bold')

        ax.set_xticks(x)
        ax.set_xticklabels(strategies, fontsize=10)
        ax.set_ylabel('평균 지체 (초)', fontsize=11)
        ax.set_title('신호 제어 전략별 평균 지체 비교\nAverage Delay by Control Strategy',
                     fontsize=12, fontweight='bold', pad=14)
        ax.set_ylim(0, max(avg_delays) * 1.4 if avg_delays else 1)
        ax.grid(axis='y', alpha=0.35, linestyle='--')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 2: 시간별 처리량 선 그래프
    # ------------------------------------------------------------------

    def plot_throughput_over_time(self, save_path: Optional[str] = None,
                                  show: bool = False):
        """
        시간에 따른 차량 처리량(차량/분) 비교 선 그래프
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        fig, ax = plt.subplots(figsize=(10, 5))
        plotted = False

        for i, (name, collector) in enumerate(self.results.items()):
            times = collector.get_time_series('time')
            throughputs = collector.get_time_series('throughput_per_min')
            if not times or not throughputs:
                continue
            color = self._get_color(name, i)
            # 이동평균으로 부드럽게
            if len(throughputs) > 5:
                smoothed = _moving_average(throughputs, window=5)
                ax.plot(times[:len(smoothed)], smoothed,
                        label=name, color=color, linewidth=2.0)
                ax.fill_between(times[:len(smoothed)], smoothed,
                                alpha=0.1, color=color)
            else:
                ax.plot(times, throughputs, label=name,
                        color=color, linewidth=2.0)
            plotted = True

        if not plotted:
            plt.close(fig)
            return

        ax.set_xlabel('시뮬레이션 시간 (초)', fontsize=11)
        ax.set_ylabel('처리량 (차량/분)', fontsize=11)
        ax.set_title('시간에 따른 차량 처리량\nVehicle Throughput Over Time',
                     fontsize=12, fontweight='bold', pad=14)
        ax.legend(fontsize=9)
        ax.grid(alpha=0.35, linestyle='--')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 3: 대기행렬 길이 선 그래프
    # ------------------------------------------------------------------

    def plot_queue_length_over_time(self, save_path: Optional[str] = None,
                                    show: bool = False):
        """
        시간에 따른 교차로당 평균 대기행렬 비교 선 그래프
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        fig, ax = plt.subplots(figsize=(10, 5))
        plotted = False

        for i, (name, collector) in enumerate(self.results.items()):
            times = collector.get_time_series('time')
            queues = collector.get_time_series('avg_queue_per_intersection')
            if not times or not queues:
                continue
            color = self._get_color(name, i)
            smoothed = _moving_average(queues, window=5) if len(queues) > 5 else queues
            ax.plot(times[:len(smoothed)], smoothed,
                    label=name, color=color, linewidth=2.0)
            ax.fill_between(times[:len(smoothed)], smoothed,
                            alpha=0.08, color=color)
            plotted = True

        if not plotted:
            plt.close(fig)
            return

        ax.set_xlabel('시뮬레이션 시간 (초)', fontsize=11)
        ax.set_ylabel('교차로당 평균 대기행렬 (대)', fontsize=11)
        ax.set_title('교차로당 평균 대기행렬 변화\nAverage Queue Length per Intersection',
                     fontsize=12, fontweight='bold', pad=14)
        ax.legend(fontsize=9)
        ax.grid(alpha=0.35, linestyle='--')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 4: 도로별 점유율 히트맵
    # ------------------------------------------------------------------

    def plot_occupancy_heatmap(self, strategy_name: str,
                               network,
                               save_path: Optional[str] = None,
                               show: bool = False):
        """
        도로 구간별 평균 점유율 히트맵 (네트워크 레이아웃 기반)

        Args:
            strategy_name: 히트맵 제목에 쓸 전략 이름
            network: RoadNetwork 객체
            save_path: 저장 경로
            show: 화면 표시 여부
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        collector = self.results.get(strategy_name)
        if collector is None:
            return

        heatmap_data = collector.get_road_heatmap_data()
        if not heatmap_data:
            return

        fig, ax = plt.subplots(figsize=(9, 7))

        # 도로 구간을 선으로 그리고 색상으로 점유율 표현
        import matplotlib.cm as cm
        try:
            cmap = cm.get_cmap('RdYlGn_r')
        except AttributeError:
            cmap = plt.colormaps['RdYlGn_r']

        for road_id, road in network.roads.items():
            occ = heatmap_data.get(road_id, 0.0)
            from_int = network.intersections[road.from_intersection_id]
            to_int = network.intersections[road.to_intersection_id]
            color = cmap(occ)
            lw = 2.0 + 4.0 * occ  # 점유율 높을수록 굵음
            ax.plot([from_int.x, to_int.x], [from_int.y, to_int.y],
                    color=color, linewidth=lw, solid_capstyle='round')

        # 교차로 표시
        for int_id, intersection in network.intersections.items():
            ax.plot(intersection.x, intersection.y, 'ko', markersize=8, zorder=5)
            ax.text(intersection.x, intersection.y - 15, int_id,
                    ha='center', fontsize=7, color='#333333')

        # 컬러바
        sm = plt.cm.ScalarMappable(cmap=cmap,
                                   norm=plt.Normalize(vmin=0, vmax=1))
        sm.set_array([])
        cbar = plt.colorbar(sm, ax=ax, fraction=0.03, pad=0.04)
        cbar.set_label('평균 점유율', fontsize=10)

        ax.set_title(
            f'도로 구간별 교통 밀도 히트맵 [{strategy_name}]\nTraffic Density Heatmap',
            fontsize=12, fontweight='bold', pad=14
        )
        ax.set_aspect('equal')
        ax.axis('off')

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 5: 레이더 차트 (다차원 성능 비교)
    # ------------------------------------------------------------------

    def plot_radar_chart(self, save_path: Optional[str] = None,
                         show: bool = False):
        """
        4가지 지표를 동시에 비교하는 레이더 차트
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        if not self.summaries:
            return

        categories = ['처리량\n(높을수록 좋음)',
                      '지체 효율\n(낮을수록 좋음)',
                      '대기열 효율\n(낮을수록 좋음)',
                      '점유율 효율\n(낮을수록 좋음)']
        N = len(categories)

        # 각 지표 정규화 (0~1, 높을수록 좋은 방향으로)
        strategies = list(self.summaries.keys())
        all_throughput = [self.summaries[s].get('avg_throughput_per_min', 0)
                          for s in strategies]
        all_delay = [self.summaries[s].get('avg_delay', 0) for s in strategies]
        all_queue = [self.summaries[s].get('avg_queue_per_intersection', 0)
                     for s in strategies]
        all_occ = [self.summaries[s].get('avg_occupancy', 0) for s in strategies]

        def norm_high(vals):
            mx = max(vals) if max(vals) > 0 else 1
            return [v / mx for v in vals]

        def norm_low(vals):
            mx = max(vals) if max(vals) > 0 else 1
            return [1 - v / mx for v in vals]

        radar_data = {}
        nt = norm_high(all_throughput)
        nd = norm_low(all_delay)
        nq = norm_low(all_queue)
        no = norm_low(all_occ)
        for i, s in enumerate(strategies):
            radar_data[s] = [nt[i], nd[i], nq[i], no[i]]

        angles = [n / float(N) * 2 * 3.14159265 for n in range(N)]
        angles += angles[:1]

        fig, ax = plt.subplots(figsize=(7, 7),
                               subplot_kw=dict(projection='polar'))

        for i, (name, values) in enumerate(radar_data.items()):
            vals = values + values[:1]
            color = self._get_color(name, i)
            ax.plot(angles, vals, linewidth=2, color=color, label=name)
            ax.fill(angles, vals, alpha=0.12, color=color)

        ax.set_xticks(angles[:-1])
        ax.set_xticklabels(categories, fontsize=9)
        ax.set_ylim(0, 1)
        ax.set_yticks([0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels(['25%', '50%', '75%', '100%'], fontsize=7)
        ax.grid(alpha=0.4)
        ax.set_title('전략별 종합 성능 비교\nMulti-Dimensional Performance Radar',
                     fontsize=12, fontweight='bold', y=1.10)
        ax.legend(loc='upper right', bbox_to_anchor=(1.35, 1.1), fontsize=9)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 6: KPI 요약 테이블 이미지
    # ------------------------------------------------------------------

    def plot_summary_table(self, save_path: Optional[str] = None,
                           show: bool = False):
        """
        전략별 KPI 요약 테이블 이미지 생성
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        if not self.summaries:
            return

        strategies = list(self.summaries.keys())
        baseline_delay = self.summaries[strategies[0]].get('avg_delay', 1.0)

        col_labels = ['전략', '완료 차량\n(대)',
                      '평균 지체\n(초)', '지체 개선율\n(%)',
                      '처리량\n(대/분)', '평균 대기행렬\n(대)']

        rows = []
        for s in strategies:
            sm = self.summaries[s]
            avg_d = sm.get('avg_delay', 0)
            improvement = (baseline_delay - avg_d) / max(baseline_delay, 0.01) * 100
            rows.append([
                s,
                f"{sm.get('total_completed', 0)}",
                f"{avg_d:.1f}",
                f"{improvement:+.1f}%" if s != strategies[0] else '-',
                f"{sm.get('avg_throughput_per_min', 0):.2f}",
                f"{sm.get('avg_queue_per_intersection', 0):.2f}",
            ])

        fig, ax = plt.subplots(figsize=(11, 1.2 + len(rows) * 0.6))
        ax.axis('off')
        table = ax.table(cellText=rows, colLabels=col_labels,
                         loc='center', cellLoc='center')
        table.auto_set_font_size(False)
        table.set_fontsize(10)
        table.scale(1.0, 1.6)

        # 헤더 색상
        for j in range(len(col_labels)):
            table[0, j].set_facecolor('#1565C0')
            table[0, j].set_text_props(color='white', fontweight='bold')

        # 데이터 행 교대 색상
        for i in range(1, len(rows) + 1):
            for j in range(len(col_labels)):
                table[i, j].set_facecolor(
                    '#E3F2FD' if i % 2 == 0 else '#FFFFFF'
                )

        ax.set_title('신호 제어 전략별 KPI 요약\nKPI Summary by Control Strategy',
                     fontsize=12, fontweight='bold', pad=10, y=0.98)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 7: GA 세대별 적합도 수렴 곡선
    # ------------------------------------------------------------------

    def plot_ga_fitness_curve(self, ga_optimizer,
                              save_path: Optional[str] = None,
                              show: bool = False):
        """
        GA 세대별 최고·평균 적합도 수렴 곡선

        Args:
            ga_optimizer: GeneticAlgorithmOptimizer 인스턴스
            save_path: 저장 경로
            show: 화면 표시 여부
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        best_hist = ga_optimizer.fitness_history       # 세대별 최고
        avg_hist = ga_optimizer.avg_fitness_history    # 세대별 평균
        if not best_hist:
            return

        generations = list(range(1, len(best_hist) + 1))
        best_delays = [-f for f in best_hist]
        avg_delays = [-f for f in avg_hist]

        fig, ax = plt.subplots(figsize=(9, 5))
        ax.plot(generations, best_delays, 'o-',
                color='#FF9800', linewidth=2.2, markersize=5,
                label='최고 (Best)')
        ax.fill_between(generations, best_delays, avg_delays,
                        alpha=0.12, color='#FF9800')
        ax.plot(generations, avg_delays, 's--',
                color='#FF5722', linewidth=1.5, markersize=4,
                label='평균 (Average)')

        # 최적값 강조
        best_gen = int(np.argmin(best_delays)) + 1
        best_val = min(best_delays)
        ax.annotate(f'최적: {best_val:.1f}s\n(세대 {best_gen})',
                    xy=(best_gen, best_val),
                    xytext=(best_gen + max(1, len(generations) // 6), best_val + 1),
                    arrowprops=dict(arrowstyle='->', color='#333'),
                    fontsize=9, color='#333')

        ax.set_xlabel('세대 (Generation)', fontsize=11)
        ax.set_ylabel('평균 지체 (초)', fontsize=11)
        ax.set_title('GA 세대별 최적 지체 수렴 곡선\nGA Fitness Convergence Curve',
                     fontsize=12, fontweight='bold', pad=14)
        ax.legend(fontsize=10)
        ax.grid(alpha=0.35, linestyle='--')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 차트 8: RL 에피소드별 학습 곡선
    # ------------------------------------------------------------------

    def plot_rl_learning_curve(self, trainer,
                               save_path: Optional[str] = None,
                               show: bool = False):
        """
        RL 에피소드별 누적 보상 및 ε 감쇠 곡선

        Args:
            trainer: RLTrainer 인스턴스 (train() 완료 상태)
            save_path: 저장 경로
            show: 화면 표시 여부
        """
        plt, _, np = _import_matplotlib()
        if plt is None:
            return

        rewards = trainer.episode_rewards
        if not rewards:
            return

        episodes = list(range(1, len(rewards) + 1))
        smoothed = _moving_average(rewards, window=3)

        fig, ax1 = plt.subplots(figsize=(9, 5))

        # 보상 (좌측 축)
        ax1.bar(episodes, rewards, color='#E91E63', alpha=0.35, label='에피소드 보상')
        ax1.plot(episodes, smoothed, 'o-',
                 color='#C2185B', linewidth=2.0, markersize=5,
                 label='이동 평균')

        ax1.set_xlabel('에피소드 (Episode)', fontsize=11)
        ax1.set_ylabel('누적 보상', fontsize=11, color='#C2185B')
        ax1.tick_params(axis='y', labelcolor='#C2185B')

        # 손실 히스토리 (우측 축, 있는 경우)
        loss_hist = trainer.agent.loss_history
        if loss_hist:
            ax2 = ax1.twinx()
            loss_x = np.linspace(1, len(rewards), len(loss_hist))
            ax2.plot(loss_x, loss_hist, '--',
                     color='#9C27B0', linewidth=1.5, alpha=0.7,
                     label='학습 손실 (Loss)')
            ax2.set_ylabel('학습 손실', fontsize=10, color='#9C27B0')
            ax2.tick_params(axis='y', labelcolor='#9C27B0')
            ax2.legend(loc='upper right', fontsize=9)

        ax1.set_title('RL 에이전트 학습 곡선\nRL Agent Learning Curve',
                      fontsize=12, fontweight='bold', pad=14)
        ax1.legend(loc='upper left', fontsize=9)
        ax1.grid(alpha=0.3, linestyle='--', axis='y')
        ax1.spines['top'].set_visible(False)

        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f"  저장: {save_path}")
        if show:
            plt.show()
        plt.close(fig)

    # ------------------------------------------------------------------
    # 전체 차트 일괄 생성
    # ------------------------------------------------------------------

    def generate_all_charts(self, output_dir: str = 'results',
                            network=None, show: bool = False,
                            ga_optimizer=None, rl_trainer=None):
        """
        모든 분석 차트를 output_dir에 저장

        Args:
            output_dir: 저장 폴더 경로
            network: 히트맵용 RoadNetwork (None이면 히트맵 생략)
            show: 화면 표시 여부
        """
        os.makedirs(output_dir, exist_ok=True)
        print(f"\n차트 생성 중 → {output_dir}/")

        self.plot_delay_comparison(
            save_path=os.path.join(output_dir, 'delay_comparison.png'),
            show=show
        )
        self.plot_throughput_over_time(
            save_path=os.path.join(output_dir, 'throughput_over_time.png'),
            show=show
        )
        self.plot_queue_length_over_time(
            save_path=os.path.join(output_dir, 'queue_length_over_time.png'),
            show=show
        )
        self.plot_radar_chart(
            save_path=os.path.join(output_dir, 'radar_chart.png'),
            show=show
        )
        self.plot_summary_table(
            save_path=os.path.join(output_dir, 'kpi_table.png'),
            show=show
        )

        if network is not None:
            for strategy_name in self.results:
                safe_name = strategy_name.replace(' ', '_').replace('/', '_')
                self.plot_occupancy_heatmap(
                    strategy_name=strategy_name,
                    network=network,
                    save_path=os.path.join(
                        output_dir, f'heatmap_{safe_name}.png'
                    ),
                    show=show
                )

        if ga_optimizer is not None:
            self.plot_ga_fitness_curve(
                ga_optimizer,
                save_path=os.path.join(output_dir, 'ga_fitness_curve.png'),
                show=show
            )

        if rl_trainer is not None:
            self.plot_rl_learning_curve(
                rl_trainer,
                save_path=os.path.join(output_dir, 'rl_learning_curve.png'),
                show=show
            )

        print("  차트 생성 완료.")


# ------------------------------------------------------------------
# 내부 유틸
# ------------------------------------------------------------------

def _moving_average(data: List[float], window: int = 5) -> List[float]:
    """이동 평균 계산"""
    result = []
    for i in range(len(data)):
        start = max(0, i - window // 2)
        end = min(len(data), i + window // 2 + 1)
        result.append(sum(data[start:end]) / (end - start))
    return result
