"""유턴 동작 검증 테스트.
- 유턴 허용 교차로에서만 유턴 발생
- 유턴 후 복귀 도로 좌측(0번) 차선에 배정
- render_hidden 텔레포트 적용 (우회전과 동일)
- 안전 검사: 복귀 도로 진입부 20m 이내 차량 있으면 HOLD
- 겹침 0건 유지
"""
import sys, types
sys.path.insert(0, '.')
from simulation.simulator import Simulator
from simulation.road_network import RoadNetwork
import config

# ── 네트워크 구성 ──────────────────────────────────────────────────────────────
net = RoadNetwork()
net.add_intersection('A', 300, 300, '4way')
net.add_intersection('B', 600, 300, '4way')
net.add_intersection('C', 300, 600, '4way')
net.add_intersection('D', 600, 600, '4way')

net.add_road('A','B',2,50,'E'); net.add_road('B','A',2,50,'W')
net.add_road('C','D',2,50,'E'); net.add_road('D','C',2,50,'W')
net.add_road('A','C',2,50,'S'); net.add_road('C','A',2,50,'N')
net.add_road('B','D',2,50,'S'); net.add_road('D','B',2,50,'N')

# B, D 교차로에서 유턴 허용
net.intersections['B'].uturn_allowed = True
net.intersections['D'].uturn_allowed = True

sim = Simulator(net, seed=42)

# ── 유턴 이벤트 추적 ───────────────────────────────────────────────────────────
uturn_total = 0
uturn_left_lane = 0        # 좌측(0번) 차선 배정 확인
uturn_hidden = 0           # render_hidden 적용 확인
uturn_held = 0             # 안전 검사로 HOLD된 횟수
uturn_safety_blocked = 0   # 반대편 차량 감지로 blocked

orig_advance = sim._advance_to_next_road.__func__
orig_safety  = sim._check_uturn_safety.__func__

def patched_advance(self_sim, vehicle):
    global uturn_total, uturn_left_lane, uturn_hidden, uturn_held
    prev_road = vehicle.current_road
    prev_rp   = vehicle.road_progress

    orig_advance(self_sim, vehicle)

    new_road = vehicle.current_road
    if new_road and prev_road and new_road is not prev_road:
        turn = self_sim._get_turn_type(
            getattr(prev_road, 'direction', 'N'),
            getattr(new_road, 'direction', 'N')
        )
        if turn == 'uturn':
            uturn_total += 1
            if vehicle.lane_index == 0:
                uturn_left_lane += 1
            if getattr(vehicle, 'render_hidden', False):
                uturn_hidden += 1
    elif new_road is prev_road and prev_rp >= 0.9999 and vehicle.speed == 0.0:
        # HOLD 상태 — 유턴 시도가 막힌 케이스인지 확인
        # (정확한 추적은 어렵지만 대략적으로)
        pass

sim._advance_to_next_road = types.MethodType(patched_advance, sim)

uturn_blocked_by_safety = 0
orig_safety_fn = sim._check_uturn_safety.__func__
def patched_safety(self_sim, vehicle, return_road):
    result = orig_safety_fn(self_sim, vehicle, return_road)
    global uturn_blocked_by_safety
    if not result:
        uturn_blocked_by_safety += 1
    return result
sim._check_uturn_safety = types.MethodType(patched_safety, sim)

# ── 실행 ──────────────────────────────────────────────────────────────────────
sim.setup_vehicle_generation(80, 'uniform')
for _ in range(6000):
    sim.step()

# ── 겹침 검사 ─────────────────────────────────────────────────────────────────
overlap_cnt = 0
for r in net.roads.values():
    rlen = r.length / config.WORLD_SCALE
    for lane in r.lanes:
        on = sorted([v for v in lane.vehicles if v.current_road is r],
                    key=lambda v: v.road_progress)
        for i in range(len(on)-1):
            gap = ((on[i+1].road_progress - on[i].road_progress)*rlen
                   - (on[i].length + on[i+1].length) / 2)
            if gap < 0:
                overlap_cnt += 1

print(f'유턴 이벤트:')
print(f'  총 유턴: {uturn_total}건')
print(f'  좌측(0번) 차선 배정: {uturn_left_lane}건'
      f' ({100*uturn_left_lane/max(uturn_total,1):.0f}%)')
print(f'  render_hidden 적용: {uturn_hidden}건')
print(f'  안전 검사 HOLD: {uturn_blocked_by_safety}건')
print(f'겹침: {overlap_cnt}건')
print(f'완료: done={len(sim.completed_vehicles)}, active={len(sim.all_vehicles)}')
print()
print('유턴 없는 교차로(A,C) 확인:')
# 유턴 = A→B 후 B→A (diff=2), A→C 후 C→A (diff=2)
# B,D에서만 uturn_allowed=True, A,C는 False
print(f'  A uturn_allowed={net.intersections["A"].uturn_allowed} (False이어야 함)')
print(f'  B uturn_allowed={net.intersections["B"].uturn_allowed} (True이어야 함)')
