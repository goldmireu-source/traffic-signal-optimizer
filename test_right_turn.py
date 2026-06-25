import sys, types
sys.path.insert(0, '.')
from simulation.simulator import Simulator
from simulation.road_network import RoadNetwork
import config

net = RoadNetwork()
net.add_intersection('I_0', 300, 300, '4way')
net.add_intersection('I_1', 600, 300, '4way')
net.add_intersection('I_2', 300, 600, '4way')
net.add_intersection('I_3', 600, 600, '4way')
net.add_road('I_0','I_1',3,50,'E'); net.add_road('I_1','I_0',3,50,'W')
net.add_road('I_2','I_3',3,50,'E'); net.add_road('I_3','I_2',3,50,'W')
net.add_road('I_0','I_2',3,50,'S'); net.add_road('I_2','I_0',3,50,'N')
net.add_road('I_1','I_3',3,50,'S'); net.add_road('I_3','I_1',3,50,'N')

sim = Simulator(net, seed=42)

right_total = 0
right_in_rightmost = 0
not_rightmost = 0
hidden_count = 0

orig_advance = sim._advance_to_next_road.__func__
def patched_advance(self_sim, vehicle):
    global right_total, right_in_rightmost, not_rightmost, hidden_count
    prev_road = vehicle.current_road
    prev_current_lane = vehicle.current_lane
    is_prev_rightmost = (
        prev_road is not None
        and prev_road.lanes
        and prev_current_lane is prev_road.lanes[-1]
    )
    orig_advance(self_sim, vehicle)
    new_road = vehicle.current_road
    if new_road and prev_road and new_road is not prev_road:
        turn = self_sim._get_turn_type(
            getattr(prev_road, 'direction', 'N'),
            getattr(new_road, 'direction', 'N')
        )
        if turn == 'right':
            right_total += 1
            if vehicle.lane_index == len(new_road.lanes) - 1:
                right_in_rightmost += 1
            if not is_prev_rightmost:
                not_rightmost += 1
            if getattr(vehicle, 'render_hidden', False):
                hidden_count += 1

sim._advance_to_next_road = types.MethodType(patched_advance, sim)
sim.setup_vehicle_generation(100, 'uniform')
for _ in range(5000):
    sim.step()

print(f'우회전 총 {right_total}건:')
print(f'  우측 차선 배정: {right_in_rightmost}건 ({100*right_in_rightmost/max(right_total,1):.0f}%)')
print(f'  비우측 차선에서 우회전 (이상): {not_rightmost}건')
print(f'  render_hidden 설정 (텔레포트): {hidden_count}건')

# 겹침 검사
cnt = 0
for r in net.roads.values():
    rlen = r.length / config.WORLD_SCALE
    for lane in r.lanes:
        on = sorted([v for v in lane.vehicles if v.current_road is r], key=lambda v: v.road_progress)
        for i in range(len(on)-1):
            gap = (on[i+1].road_progress - on[i].road_progress)*rlen - (on[i].length+on[i+1].length)/2
            if gap < 0: cnt += 1
print(f'겹침: {cnt}건')
print(f'완료: done={len(sim.completed_vehicles)}, active={len(sim.all_vehicles)}')
