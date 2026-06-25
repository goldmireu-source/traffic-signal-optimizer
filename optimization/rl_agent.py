"""
강화학습 기반 교통신호 제어 (DQN)
Reinforcement Learning Traffic Signal Control using Deep Q-Network

설계:
  상태 벡터(교차로당 6차원):
    [N_queue/20, S_queue/20, E_queue/20, W_queue/20, phase_idx/(P-1), time/MAX_GREEN]

  행동 공간: {0: 현재 페이즈 유지, 1: 다음 페이즈로 전환}

  보상:
    r = -(총 대기 차량 수 변화) + 완료_차량 * 2
    → 대기열 줄이면 양수 보상, 늘어나면 음수 보상

  네트워크: numpy 3-계층 FC (6→64→64→2), He 초기화, ReLU 활성화

  공유 가중치: 모든 교차로가 같은 DQN 파라미터 사용
"""

import math
import random
import collections
import numpy as np
from typing import List, Dict, Optional, Tuple, Deque
import config
from simulation.traffic_light import SignalColor


# ==============================================================================
# 신경망 구현 (numpy 기반)
# ==============================================================================

class _SimpleNN:
    """
    3-계층 완전연결 신경망 (numpy 구현)

    구조: input → (Linear+ReLU) → (Linear+ReLU) → output
    """

    def __init__(self, in_dim: int, hidden_dim: int, out_dim: int,
                 lr: float = 5e-4):
        self.lr = lr
        self._init_weights(in_dim, hidden_dim, out_dim)

        # forward 캐시 (backward 사용)
        self._x: Optional[np.ndarray] = None
        self._h1: Optional[np.ndarray] = None
        self._h2: Optional[np.ndarray] = None

    def _init_weights(self, in_dim: int, hidden_dim: int, out_dim: int):
        """He 초기화 (ReLU 네트워크 표준)"""
        self.W1 = np.random.randn(in_dim, hidden_dim) * math.sqrt(2.0 / in_dim)
        self.b1 = np.zeros((1, hidden_dim))
        self.W2 = np.random.randn(hidden_dim, hidden_dim) * math.sqrt(2.0 / hidden_dim)
        self.b2 = np.zeros((1, hidden_dim))
        self.W3 = np.random.randn(hidden_dim, out_dim) * math.sqrt(2.0 / hidden_dim)
        self.b3 = np.zeros((1, out_dim))

    # ── 순전파 (학습용, 캐시 저장) ────────────────────────────────────────────
    def forward(self, x: np.ndarray) -> np.ndarray:
        """
        순전파 (배치 입력 지원)

        Args:
            x: (batch, in_dim) 또는 (in_dim,) 형태

        Returns:
            (batch, out_dim) Q값 행렬
        """
        if x.ndim == 1:
            x = x.reshape(1, -1)

        h1_pre = x @ self.W1 + self.b1
        h1 = np.maximum(0.0, h1_pre)           # ReLU

        h2_pre = h1 @ self.W2 + self.b2
        h2 = np.maximum(0.0, h2_pre)           # ReLU

        out = h2 @ self.W3 + self.b3

        # 캐시 저장
        self._x = x
        self._h1_pre = h1_pre
        self._h1 = h1
        self._h2_pre = h2_pre
        self._h2 = h2

        return out

    # ── 역전파 ────────────────────────────────────────────────────────────────
    def backward(self, loss_grad: np.ndarray):
        """
        역전파 + 경사하강법 파라미터 갱신

        Args:
            loss_grad: (batch, out_dim) 손실의 출력에 대한 기울기
        """
        batch = self._x.shape[0]

        # 출력층
        dW3 = (self._h2.T @ loss_grad) / batch
        db3 = loss_grad.mean(axis=0, keepdims=True)

        # 은닉층 2
        dh2 = loss_grad @ self.W3.T
        dh2_pre = dh2 * (self._h2_pre > 0).astype(float)
        dW2 = (self._h1.T @ dh2_pre) / batch
        db2 = dh2_pre.mean(axis=0, keepdims=True)

        # 은닉층 1
        dh1 = dh2_pre @ self.W2.T
        dh1_pre = dh1 * (self._h1_pre > 0).astype(float)
        dW1 = (self._x.T @ dh1_pre) / batch
        db1 = dh1_pre.mean(axis=0, keepdims=True)

        # 경사하강법 업데이트
        self.W3 -= self.lr * np.clip(dW3, -1.0, 1.0)
        self.b3 -= self.lr * np.clip(db3, -1.0, 1.0)
        self.W2 -= self.lr * np.clip(dW2, -1.0, 1.0)
        self.b2 -= self.lr * np.clip(db2, -1.0, 1.0)
        self.W1 -= self.lr * np.clip(dW1, -1.0, 1.0)
        self.b1 -= self.lr * np.clip(db1, -1.0, 1.0)

    # ── 추론 (캐시 미저장) ────────────────────────────────────────────────────
    def predict(self, x: np.ndarray) -> np.ndarray:
        """추론 전용 순전파 (캐시 없음, 학습 불변)"""
        if x.ndim == 1:
            x = x.reshape(1, -1)
        h1 = np.maximum(0.0, x @ self.W1 + self.b1)
        h2 = np.maximum(0.0, h1 @ self.W2 + self.b2)
        return h2 @ self.W3 + self.b3

    # ── 가중치 복사 (타깃 네트워크용) ────────────────────────────────────────
    def copy_weights_from(self, other: '_SimpleNN'):
        """다른 네트워크의 가중치를 현재 네트워크로 복사"""
        self.W1 = other.W1.copy()
        self.b1 = other.b1.copy()
        self.W2 = other.W2.copy()
        self.b2 = other.b2.copy()
        self.W3 = other.W3.copy()
        self.b3 = other.b3.copy()


# ==============================================================================
# 경험 재현 버퍼
# ==============================================================================

class ReplayBuffer:
    """고정 용량 원형 경험 재현 버퍼"""

    def __init__(self, capacity: int = 10000):
        self.buffer: Deque = collections.deque(maxlen=capacity)

    def push(self, state: np.ndarray, action: int,
             reward: float, next_state: np.ndarray, done: bool):
        self.buffer.append((state, action, reward, next_state, done))

    def sample(self, batch_size: int) -> Tuple:
        batch = random.sample(self.buffer, batch_size)
        states, actions, rewards, next_states, dones = zip(*batch)
        return (
            np.array(states, dtype=np.float32),
            np.array(actions, dtype=np.int64),
            np.array(rewards, dtype=np.float32),
            np.array(next_states, dtype=np.float32),
            np.array(dones, dtype=np.float32),
        )

    def __len__(self) -> int:
        return len(self.buffer)


# ==============================================================================
# DQN 에이전트 (교차로 1개 담당)
# ==============================================================================

class DQNAgent:
    """
    단일 교차로용 DQN 에이전트

    모든 교차로가 공유 인스턴스를 사용 (공유 가중치).
    """

    STATE_DIM = 6       # 상태 벡터 차원 (위 설계 참조)
    ACTION_DIM = 2      # 0=유지, 1=전환

    def __init__(self,
                 hidden_dim: int = 64,
                 gamma: float = 0.95,
                 lr: float = 5e-4,
                 epsilon_start: float = 1.0,
                 epsilon_end: float = 0.01,
                 epsilon_decay: float = 0.995,
                 target_update_freq: int = 100,
                 batch_size: int = 64,
                 replay_capacity: int = 10000,
                 min_replay: int = 200,
                 seed: int = 42):

        random.seed(seed)
        np.random.seed(seed)

        self.gamma = gamma
        self.epsilon = epsilon_start
        self.epsilon_end = epsilon_end
        self.epsilon_decay = epsilon_decay
        self.target_update_freq = target_update_freq
        self.batch_size = batch_size
        self.min_replay = min_replay

        self.online_net = _SimpleNN(self.STATE_DIM, hidden_dim, self.ACTION_DIM, lr)
        self.target_net = _SimpleNN(self.STATE_DIM, hidden_dim, self.ACTION_DIM, lr)
        self.target_net.copy_weights_from(self.online_net)

        self.replay_buffer = ReplayBuffer(replay_capacity)

        self.step_count: int = 0
        self.total_loss: float = 0.0
        self.loss_count: int = 0
        self.loss_history: List[float] = []

    # ── 행동 선택 ──────────────────────────────────────────────────────────────
    def select_action(self, state: np.ndarray) -> int:
        """ε-탐욕 정책으로 행동 선택"""
        if random.random() < self.epsilon:
            return random.randint(0, self.ACTION_DIM - 1)
        q_values = self.online_net.predict(state)
        return int(np.argmax(q_values[0]))

    # ── 경험 저장 ──────────────────────────────────────────────────────────────
    def store(self, state: np.ndarray, action: int, reward: float,
              next_state: np.ndarray, done: bool):
        self.replay_buffer.push(state, action, reward, next_state, done)

    # ── 학습 스텝 ──────────────────────────────────────────────────────────────
    def learn(self) -> Optional[float]:
        """
        미니배치 DQN 업데이트 (Bellman 방정식)

        Returns:
            현재 배치 손실값 (버퍼가 부족하면 None)
        """
        if len(self.replay_buffer) < self.min_replay:
            return None

        states, actions, rewards, next_states, dones = \
            self.replay_buffer.sample(self.batch_size)

        # 현재 Q값
        q_all = self.online_net.forward(states)              # (B, 2)
        q_pred = q_all[np.arange(len(actions)), actions]    # (B,)

        # 타깃 Q값 (타깃 네트워크)
        q_next = self.target_net.predict(next_states)        # (B, 2)
        q_target = (rewards
                    + self.gamma * np.max(q_next, axis=1) * (1.0 - dones))

        # MSE 손실 기울기
        td_error = q_pred - q_target                          # (B,)
        loss = float(np.mean(td_error ** 2))

        loss_grad = np.zeros_like(q_all)
        loss_grad[np.arange(len(actions)), actions] = (
            2.0 * td_error / len(actions)
        )
        self.online_net.backward(loss_grad)

        # ε 감쇠
        self.epsilon = max(self.epsilon_end,
                           self.epsilon * self.epsilon_decay)

        # 타깃 네트워크 주기적 동기화
        self.step_count += 1
        if self.step_count % self.target_update_freq == 0:
            self.target_net.copy_weights_from(self.online_net)

        self.total_loss += loss
        self.loss_count += 1
        if self.loss_count % 50 == 0:
            avg = self.total_loss / self.loss_count
            self.loss_history.append(avg)

        return loss


# ==============================================================================
# RL 컨트롤러 (Simulator.optimizer 인터페이스)
# ==============================================================================

class RLController:
    """
    DQN 기반 실시간 신호 제어기

    Simulator.step() 에서 optimizer.step(dt)로 호출됨.
    - DECISION_INTERVAL 마다 DQN 에이전트에게 행동 결정 요청
    - 최소 초록 시간 보장 (min-green constraint)
    - 행동: 0=현재 페이즈 유지, 1=다음 페이즈 전환
    """

    DECISION_INTERVAL: float = 5.0  # 행동 결정 주기 (초)

    def __init__(self, simulator, agent: DQNAgent, training: bool = True):
        """
        Args:
            simulator: Simulator 객체
            agent: 공유 DQNAgent 인스턴스
            training: True이면 경험을 쌓고 학습; False이면 추론만
        """
        self.simulator = simulator
        self.network = simulator.network
        self.signal_controllers = simulator.signal_controllers
        self.agent = agent
        self.training = training

        # 교차로별 상태
        self._timer: Dict[str, float] = {
            int_id: 0.0 for int_id in self.signal_controllers
        }
        self._prev_states: Dict[str, Optional[np.ndarray]] = {
            int_id: None for int_id in self.signal_controllers
        }
        self._prev_actions: Dict[str, Optional[int]] = {
            int_id: None for int_id in self.signal_controllers
        }
        self._prev_queue: Dict[str, float] = {
            int_id: 0.0 for int_id in self.signal_controllers
        }
        self._min_green_elapsed: Dict[str, float] = {
            int_id: 0.0 for int_id in self.signal_controllers
        }

        self.episode_reward: float = 0.0
        self.reward_history: List[float] = []

    # ── 메인 업데이트 (Simulator.step()에서 호출) ──────────────────────────────
    def step(self, dt: float):
        """
        신호 타이머 업데이트 + DQN 제어

        Args:
            dt: 시간 스텝 (초)
        """
        # 기본 신호 타이머 업데이트
        for ctrl in self.signal_controllers.values():
            ctrl.update(dt)

        # 교차로별 타이머 갱신 + 결정 주기 체크
        for int_id in self.signal_controllers:
            self._timer[int_id] += dt
            self._min_green_elapsed[int_id] += dt

            if self._timer[int_id] >= self.DECISION_INTERVAL:
                self._timer[int_id] = 0.0
                self._make_decision(int_id, done=False)

    # ── 교차로별 행동 결정 ────────────────────────────────────────────────────
    def _make_decision(self, int_id: str, done: bool):
        """
        DQN으로 단일 교차로의 신호 행동 결정 + 학습

        Args:
            int_id: 교차로 ID
            done: 에피소드 종료 여부
        """
        ctrl = self.signal_controllers[int_id]
        if not ctrl.traffic_lights:
            return

        tl = ctrl.traffic_lights[0]
        current_state = self._build_state(int_id, tl)

        # 이전 경험 저장 (학습용)
        if self.training and self._prev_states[int_id] is not None:
            reward = self._compute_reward(int_id)
            self.episode_reward += reward
            self.agent.store(
                self._prev_states[int_id],
                self._prev_actions[int_id],
                reward,
                current_state,
                done
            )
            self.agent.learn()

        # 행동 선택 + 적용
        action = self.agent.select_action(current_state)
        self._apply_action(int_id, tl, action)

        # 상태 저장
        self._prev_states[int_id] = current_state
        self._prev_actions[int_id] = action
        self._prev_queue[int_id] = self._total_queue(int_id)

    # ── 상태 벡터 구성 ────────────────────────────────────────────────────────
    def _build_state(self, int_id: str, tl) -> np.ndarray:
        """
        교차로 상태 벡터 구성 (6차원)

        Returns:
            [N/20, S/20, E/20, W/20, phase/(P-1), time/MAX_GREEN]
        """
        intersection = self.network.intersections.get(int_id)
        queue = {}
        if intersection is not None:
            for d in ['N', 'S', 'E', 'W']:
                road = intersection.incoming_roads.get(d)
                if road is not None:
                    queue[d] = sum(len(lane.vehicles) for lane in road.lanes)
                else:
                    queue[d] = 0

        n_phases = max(len(tl.phases), 1)
        phase_idx = tl.current_phase_index / (n_phases - 1) if n_phases > 1 else 0.0
        time_ratio = min(
            tl.time_in_current_phase / config.MAXIMUM_GREEN_TIME, 1.0
        )

        return np.array([
            queue.get('N', 0) / 20.0,
            queue.get('S', 0) / 20.0,
            queue.get('E', 0) / 20.0,
            queue.get('W', 0) / 20.0,
            phase_idx,
            time_ratio,
        ], dtype=np.float32)

    # ── 행동 실행 ─────────────────────────────────────────────────────────────
    def _apply_action(self, int_id: str, tl, action: int):
        """
        선택된 행동 실행

        Args:
            action: 0=유지, 1=다음 페이즈 전환
        """
        if action == 1:
            # 최소 초록 시간 미충족 시 전환 금지
            if self._min_green_elapsed[int_id] < config.MINIMUM_GREEN_TIME:
                return
            # 현재 페이즈의 지속시간을 현재 경과 시간으로 설정 → 다음 스텝에 전환
            tl.phases[tl.current_phase_index].duration = (
                tl.time_in_current_phase
            )
            self._min_green_elapsed[int_id] = 0.0

    # ── 보상 계산 ─────────────────────────────────────────────────────────────
    def _compute_reward(self, int_id: str) -> float:
        """
        보상 = -(현재 대기열 - 이전 대기열) + 완료 차량 보너스

        대기열이 줄면 양수, 늘어나면 음수 보상.
        """
        current_queue = self._total_queue(int_id)
        prev_queue = self._prev_queue.get(int_id, current_queue)
        queue_reward = -(current_queue - prev_queue)

        # 완료 차량 보너스 (1 스텝당 완료 수 비례)
        completed_bonus = len(self.simulator.completed_vehicles) * 0.1

        return queue_reward + completed_bonus

    def _total_queue(self, int_id: str) -> float:
        """교차로 접근로 전체 대기 차량 수"""
        intersection = self.network.intersections.get(int_id)
        if intersection is None:
            return 0.0
        total = 0
        for road in intersection.incoming_roads.values():
            for lane in road.lanes:
                total += sum(1 for v in lane.vehicles if v.speed < 0.5)
        return float(total)

    def finish_episode(self):
        """에피소드 종료 처리 (마지막 경험 저장)"""
        for int_id in self.signal_controllers:
            if self._prev_states[int_id] is not None:
                self._make_decision(int_id, done=True)
        self.reward_history.append(self.episode_reward)
        self.episode_reward = 0.0


# ==============================================================================
# RL 사전 훈련기
# ==============================================================================

class RLTrainer:
    """
    DQN 에이전트 멀티 에피소드 사전 훈련

    훈련 흐름:
        trainer = RLTrainer(network, episodes=10)
        trainer.train(verbose=True)
        controller = trainer.create_controller(simulator)  # 비교 시뮬에 적용
    """

    def __init__(self, network,
                 episodes: int = 10,
                 episode_duration: float = 180.0,
                 episode_vehicles: int = 300,
                 hidden_dim: int = 64,
                 seed: int = 42):
        """
        Args:
            network: RoadNetwork 객체
            episodes: 훈련 에피소드 수
            episode_duration: 에피소드당 시뮬레이션 시간 (초)
            episode_vehicles: 에피소드당 시간당 차량 수
            hidden_dim: DQN 은닉층 차원
            seed: 난수 시드
        """
        self.network = network
        self.episodes = episodes
        self.episode_duration = episode_duration
        self.episode_vehicles = episode_vehicles
        self.seed = seed

        self.agent = DQNAgent(
            hidden_dim=hidden_dim,
            seed=seed,
        )
        self.episode_rewards: List[float] = []
        self.is_trained: bool = False

    def train(self, pattern: str = 'uniform', verbose: bool = True):
        """
        멀티 에피소드 사전 훈련 실행

        Args:
            pattern: 교통 패턴
            verbose: 진행 상황 출력 여부
        """
        from simulation.simulator import Simulator

        if verbose:
            print(f"  [RL 훈련] {self.episodes}개 에피소드, "
                  f"각 {self.episode_duration:.0f}초")

        for ep in range(self.episodes):
            sim = Simulator(self.network, seed=self.seed + ep)
            controller = RLController(sim, self.agent, training=True)
            sim.set_optimizer(controller)

            sim.run(
                duration=self.episode_duration,
                base_vehicle_volume=self.episode_vehicles,
                traffic_pattern=pattern,
                verbose=False
            )
            controller.finish_episode()

            ep_reward = controller.reward_history[-1] if controller.reward_history else 0.0
            self.episode_rewards.append(ep_reward)

            completed = len(sim.completed_vehicles)
            stats = sim.get_simulation_stats()
            delay = stats['summary']['avg_delay']

            if verbose:
                print(f"  [RL 에피소드 {ep+1:2d}/{self.episodes}] "
                      f"ε={self.agent.epsilon:.3f}  "
                      f"완료={completed}대  "
                      f"지체={delay:.1f}s  "
                      f"보상={ep_reward:.1f}")

        self.is_trained = True
        if verbose:
            print("  [RL 훈련 완료]")

    def create_controller(self, simulator) -> 'RLController':
        """
        훈련된 에이전트를 새 시뮬레이터에 연결하는 추론 전용 컨트롤러 생성

        Args:
            simulator: Simulator 객체

        Returns:
            RLController (training=False, 추론 전용)
        """
        controller = RLController(simulator, self.agent, training=False)
        simulator.set_optimizer(controller)
        return controller

    def get_avg_reward_last_n(self, n: int = 3) -> float:
        """최근 n 에피소드의 평균 보상"""
        if not self.episode_rewards:
            return 0.0
        last = self.episode_rewards[-n:]
        return sum(last) / len(last)


def create_rl_controller(simulator, trainer: RLTrainer) -> RLController:
    """
    훈련된 RLTrainer로 컨트롤러를 생성하는 팩토리 함수

    Args:
        simulator: Simulator 객체
        trainer: train()이 완료된 RLTrainer

    Returns:
        RLController (simulator.optimizer에 자동 설정됨)
    """
    return trainer.create_controller(simulator)
