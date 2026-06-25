import time
from typing import Dict, List, Optional
from agents.base_agent import BaseAgent, AgentRole
from simulation.congestion import CongestionDetector, CongestionEvent

class CongestionMonitor(BaseAgent):
    """
    Monitors the live simulator every CHECK_INTERVAL seconds.
    When congestion is detected, publishes a 'CONGESTION' message to the coordinator.
    """

    CHECK_INTERVAL_STEPS = 50   # check every 50 sim steps (~5s at dt=0.1)
    COOLDOWN_STEPS = 200        # don't re-trigger within 200 steps after one event

    def __init__(self, simulator, network=None):
        super().__init__('monitor', AgentRole.MONITOR)
        self.simulator = simulator
        self.network = network or simulator.network
        self.detector = CongestionDetector(self.network)

        self._step_since_check = 0
        self._cooldown_remaining = 0
        self._last_events: List[CongestionEvent] = []
        self._triggered_count = 0

    def tick(self):
        """Call this every simulator step. Fires congestion alerts when needed."""
        self._step_since_check += 1
        if self._cooldown_remaining > 0:
            self._cooldown_remaining -= 1
            return

        if self._step_since_check < self.CHECK_INTERVAL_STEPS:
            return
        self._step_since_check = 0

        events = self.detector.detect(self.simulator)
        self._last_events = events

        if events:
            worst = max(events, key=lambda e: e.severity)
            self.log(f"체증 감지: {worst.intersection_id} "
                     f"심각도={worst.severity:.0%}")
            self.send('coordinator', 'CONGESTION', {
                'events': events,
                'worst': worst,
                'sim_time': self.simulator.current_time,
            })
            self._cooldown_remaining = self.COOLDOWN_STEPS
            self._triggered_count += 1

    def get_heatmap(self) -> Dict[str, float]:
        """Return road severity map for rendering."""
        return self.detector.get_road_severity(self.simulator)

    def get_last_events(self) -> List[CongestionEvent]:
        return list(self._last_events)

    def act(self, state: Dict) -> Dict:
        events = self.detector.detect(self.simulator)
        return {'events': events, 'count': len(events)}

    def explain(self) -> str:
        if not self._last_events:
            return "모니터: 현재 체증 없음"
        worst = max(self._last_events, key=lambda e: e.severity)
        return (f"모니터: {worst.intersection_id} 심각도 "
                f"{worst.severity:.0%} 체증 감지 "
                f"(총 {self._triggered_count}회 발생)")
