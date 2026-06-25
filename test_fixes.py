import sys
sys.path.insert(0,'.')
from simulation.simulator import Simulator
from simulation.road_network import RoadNetwork
import config

net = RoadNetwork()
net.add_intersection('I_0', 300, 300, '4way')
net.add_intersection('I_1', 600, 300, '4way')
net.add_intersection('I_2', 300, 600, '4way')
net.add_intersection('I_3', 600, 600, '4way')
net.add_road('I_0','I_1',2,50,'E'); net.add_road('I_1','I_0',2,50,'W')
net.add_road('I_2','I_3',2,50,'E'); net.add_road('I_3','I_2',2,50,'W')
net.add_road('I_0','I_2',2,50,'S'); net.add_road('I_2','I_0',2,50,'N')
net.add_road('I_1','I_3',2,50,'S'); net.add_road('I_3','I_1',2,50,'N')

sim = Simulator(net, seed=config.RANDOM_SEED)
# create_fixed_time_controller 제거됨 (main.py와 동일)
sim.setup_vehicle_generation(150, 'uniform')

def count_overlaps():
    cnt = 0; worst = 0.0
    for road in net.roads.values():
        rlen = road.length / config.WORLD_SCALE
        for lane in road.lanes:
            on_road = sorted([v for v in lane.vehicles if v.current_road is road], key=lambda v: v.road_progress)
            for i in range(len(on_road)-1):
                gap = (on_road[i+1].road_progress - on_road[i].road_progress)*rlen \
                      - (on_road[i].length+on_road[i+1].length)/2
                if gap < 0:
                    cnt += 1
                    if gap < worst: worst = gap
    return cnt, worst

print('초기 신호 상태 (위상 오프셋 확인):')
for iid, ctrl in sim.signal_controllers.items():
    tl = ctrl.traffic_lights[0]
    ns = tl.get_signal('N').value[0]
    ew = tl.get_signal('E').value[0]
    print(f'  {iid}: phase={tl.current_phase_index} t={tl.time_in_current_phase:.1f}s NS={ns} EW={ew}')

prev_phases = {k:-1 for k in sim.signal_controllers}
phase_changes = {k:0 for k in sim.signal_controllers}

for target_t in [5, 10, 20, 30, 60, 120]:
    while sim.current_time < target_t:
        sim.step()
        for iid,ctrl in sim.signal_controllers.items():
            tl = ctrl.traffic_lights[0]
            if tl.current_phase_index != prev_phases[iid]:
                phase_changes[iid] += 1
                prev_phases[iid] = tl.current_phase_index
    ov, w = count_overlaps()
    zero = sum(1 for v in sim.all_vehicles if v.speed < 0.1)
    print(f't={sim.current_time:.0f}s active={len(sim.all_vehicles)} zero={zero} overlaps={ov} worst={w:.2f}m done={len(sim.completed_vehicles)}')
    for iid, ctrl in sim.signal_controllers.items():
        tl = ctrl.traffic_lights[0]
        ns = tl.get_signal('N').value[0]
        ew = tl.get_signal('E').value[0]
        print(f'  {iid}: phase={tl.current_phase_index} t={tl.time_in_current_phase:.1f}s NS={ns} EW={ew}')

print(f'위상전환 횟수: {phase_changes}')
