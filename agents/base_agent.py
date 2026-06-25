import queue
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class AgentRole(Enum):
    MONITOR = "monitor"
    OPTIMIZER = "optimizer"
    COORDINATOR = "coordinator"
    EXPLAINER = "explainer"


@dataclass
class AgentMessage:
    sender: str
    receiver: str     # agent name or '*' for broadcast
    msg_type: str     # 'CONGESTION' | 'RESULT' | 'APPLY' | 'EXPLAIN' | 'STATUS'
    payload: Any
    timestamp: float = field(default_factory=time.time)


class AgentBus:
    """
    Thread-safe in-process publish/subscribe message bus.
    Singleton pattern - all agents share one bus.
    """
    _instance: Optional['AgentBus'] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._queues: Dict[str, queue.Queue] = {}
            cls._instance._broadcast_queues: List[queue.Queue] = []
        return cls._instance

    @classmethod
    def reset(cls):
        """Reset singleton (for testing / new simulation session)."""
        if cls._instance:
            cls._instance._queues.clear()
            cls._instance._broadcast_queues.clear()
        cls._instance = None

    def subscribe(self, agent_name: str) -> queue.Queue:
        """Register agent and return its inbox queue."""
        q = queue.Queue(maxsize=100)
        self._queues[agent_name] = q
        self._broadcast_queues.append(q)
        return q

    def unsubscribe(self, agent_name: str):
        q = self._queues.pop(agent_name, None)
        if q and q in self._broadcast_queues:
            self._broadcast_queues.remove(q)

    def publish(self, msg: AgentMessage):
        """Deliver message to target agent(s). Non-blocking; drops if full."""
        if msg.receiver == '*':
            for q in self._broadcast_queues:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass
        else:
            q = self._queues.get(msg.receiver)
            if q:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass

    def drain(self, agent_name: str) -> List[AgentMessage]:
        """Return all pending messages for agent (non-blocking)."""
        q = self._queues.get(agent_name)
        if q is None:
            return []
        msgs = []
        while True:
            try:
                msgs.append(q.get_nowait())
            except queue.Empty:
                break
        return msgs


class BaseAgent(ABC):
    """Abstract base for all traffic optimization agents."""

    def __init__(self, name: str, role: AgentRole):
        self.name = name
        self.role = role
        self.bus = AgentBus()
        self._inbox = self.bus.subscribe(name)
        self.active = True
        self._log: List[str] = []

    def send(self, receiver: str, msg_type: str, payload: Any):
        """Send a message via the bus."""
        self.bus.publish(AgentMessage(
            sender=self.name,
            receiver=receiver,
            msg_type=msg_type,
            payload=payload,
        ))

    def broadcast(self, msg_type: str, payload: Any):
        """Broadcast to all agents."""
        self.send('*', msg_type, payload)

    def receive_all(self) -> List[AgentMessage]:
        """Drain inbox and return messages."""
        return self.bus.drain(self.name)

    def log(self, msg: str):
        """Add timestamped entry to internal log."""
        entry = f"[{self.name}] {msg}"
        self._log.append(entry)
        if len(self._log) > 200:
            self._log.pop(0)

    def get_log(self) -> List[str]:
        return list(self._log)

    @abstractmethod
    def act(self, state: Dict) -> Dict:
        """Process state and return action dict."""
        ...

    @abstractmethod
    def explain(self) -> str:
        """Return human-readable explanation of last action."""
        ...
