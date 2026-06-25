import copy
from typing import Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from simulation.congestion import CongestionEvent

class StrategyExplainer:
    """
    Generates bilingual (Korean/English) explanations for:
    - Congestion events
    - Strategy selection decisions
    - Before/after metric comparisons
    - Individual strategy logic
    """

    STRATEGY_DESCRIPTIONS = {
        'Fixed-Time': (
            "고정 신호 (Fixed-Time)\n"
            "▸ 원리: 모든 교차로가 미리 설정된 주기(60초)로 고정 운영\n"
            "▸ 장점: 단순, 예측 가능\n"
            "▸ 단점: 실시간 교통 변화에 무반응"
        ),
        'Actuated': (
            "감응식 신호 (Actuated)\n"
            "▸ 원리: 가상 루프 감지기로 접근 차량 파악 → 초록 연장\n"
            "▸ 장점: 실시간 반응, 저밀도 구간 효율\n"
            "▸ 기술: 단위 연장 3초, MAX_GREEN 60초 보장"
        ),
        'Genetic Algorithm': (
            "유전 알고리즘 (GA)\n"
            "▸ 원리: 진화적 탐색으로 {cycle_length, ns_ratio} 최적화\n"
            "▸ 장점: 전역 최적값 탐색, 교차로간 협조\n"
            "▸ 기술: 토너먼트 선택 + 균일 교차 + 가우시안 변이"
        ),
        'Reinforcement Learning': (
            "강화학습 DQN (RL)\n"
            "▸ 원리: 경험 재현 + 이중 Q-네트워크로 상황별 최적 페이즈 학습\n"
            "▸ 장점: 복잡한 패턴 학습, 지속 개선\n"
            "▸ 기술: 상태(대기열×4+위상+시간), 행동(유지/전환), 보상(-대기열변화)"
        ),
        'Adaptive Heuristic': (
            "적응형 휴리스틱 (Heuristic)\n"
            "▸ 원리: 혼잡 방향에 초록 비중 즉시 이동\n"
            "▸ 장점: 초고속 반응 (연산 비용 없음)\n"
            "▸ 기술: 혼잡 방향 초록 75%, 반대 25%"
        ),
    }

    SEVERITY_LABELS = {
        (0.0, 0.3): ("경미 체증", "mild congestion"),
        (0.3, 0.6): ("중간 체증", "moderate congestion"),
        (0.6, 0.8): ("심각 체증", "severe congestion"),
        (0.8, 1.1): ("극심 체증", "critical congestion"),
    }

    def explain_congestion(self, event) -> str:
        """Return Korean explanation of a congestion event."""
        sev_label = "체증"
        for (lo, hi), (kor, eng) in self.SEVERITY_LABELS.items():
            if lo <= event.severity < hi:
                sev_label = kor
                break
        dirs = ', '.join(event.affected_directions)
        max_q = max(event.queue_lengths.values()) if event.queue_lengths else 0
        return (
            f"[체증 감지] {event.intersection_id}\n"
            f"  심각도: {event.severity:.0%}  ({sev_label})\n"
            f"  혼잡 방향: {dirs}\n"
            f"  최대 대기: {max_q}대  평균속도: {event.avg_speed:.1f}m/s\n"
            f"  → 최적화 에이전트 가동"
        )

    def explain_strategy(self, strategy_name: str) -> str:
        """Return description of how a strategy works."""
        return self.STRATEGY_DESCRIPTIONS.get(
            strategy_name,
            f"{strategy_name}: 설명 없음"
        )

    def explain_choice(self, winner: str, results: Dict[str, Dict],
                       event=None) -> str:
        """
        Explain why winner was selected over alternatives.

        Args:
            winner: Name of the winning strategy
            results: {strategy_name: {'delay': float, 'queue': float, 'cleared_pct': float}}
            event: CongestionEvent (optional)
        """
        if not results:
            return f"[결과] {winner} 선택됨 (비교 데이터 없음)"

        lines = ["[에이전트 최적화 결과]", ""]
        sorted_r = sorted(results.items(), key=lambda x: x[1].get('delay', 999))

        for i, (name, r) in enumerate(sorted_r):
            rank = "★ " if name == winner else f"  {i+1}. "
            delay = r.get('delay', 0)
            queue = r.get('queue', 0)
            clr = r.get('cleared_pct', 0) * 100
            lines.append(
                f"{rank}{name}\n"
                f"     지체: {delay:.1f}s  대기열: {queue:.1f}대  "
                f"해소율: {clr:.0f}%"
            )
        lines.append("")
        if winner in self.STRATEGY_DESCRIPTIONS:
            lines.append("선택 근거:")
            lines.append(self.STRATEGY_DESCRIPTIONS[winner])
        return '\n'.join(lines)

    def explain_metrics(self, before: Dict, after: Dict) -> str:
        """Compare before/after metrics and explain improvement."""
        bd = before.get('avg_delay', 0)
        ad = after.get('avg_delay', 0)
        bq = before.get('avg_queue', 0)
        aq = after.get('avg_queue', 0)
        bt = before.get('throughput', 0)
        at_ = after.get('throughput', 0)

        d_delay = bd - ad
        d_queue = bq - aq

        lines = ["[적용 전후 비교]"]
        sign = lambda v: f"+{v:.1f}" if v > 0 else f"{v:.1f}"
        lines.append(f"  지체:    {bd:.1f}s → {ad:.1f}s  ({sign(d_delay)}s 개선)")
        lines.append(f"  대기열:  {bq:.1f} → {aq:.1f}대  ({sign(d_queue)}대 감소)")
        lines.append(f"  처리량:  {bt} → {at_}대")
        return '\n'.join(lines)

    def generate_summary(self, event, winner: str, results: Dict,
                          before: Dict, after: Dict) -> str:
        """Generate full optimization report."""
        parts = []
        if event:
            parts.append(self.explain_congestion(event))
            parts.append("")
        parts.append(self.explain_choice(winner, results, event))
        parts.append("")
        if before and after:
            parts.append(self.explain_metrics(before, after))
        return '\n'.join(parts)
