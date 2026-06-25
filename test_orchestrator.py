"""오케스트레이터 통합 테스트."""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, '.')

from simulation.road_network import RoadNetwork
from simulation.simulator import Simulator

net = RoadNetwork()
net.generate_grid(3, 3, spacing=200)
sim = Simulator(net, seed=42)
sim.setup_vehicle_generation(600, 'uniform', initial_density=0.7)
sim.enable_multi_agent_orchestration()

for i in range(1000):
    sim.step()

events = sim.network_orchestrator.get_events(last_n=10)
print(f'이벤트 수: {len(events)}')
for ev in events:
    print(f'  [{ev.event_type}] {ev.description[:60]}')

bots = sim.network_orchestrator.get_bottlenecks()
print(f'병목 교차로: {bots}')

summary = sim.network_orchestrator.get_agent_summary()
print('교차로 요약 (상위 5):')
for r in summary[:5]:
    print(f"  id={r['id']} q={r['queue']} action={r['action']} bot={r['is_bottleneck']}")

# 에이전트별 로그
for int_id, agent in list(sim.intersection_agents.items())[:3]:
    logs = [l for l in agent.get_log() if '지시수행' in l or '자율' in l][-3:]
    if logs:
        print(f'  [{int_id}] {logs}')

# 겹침 검사
import config
overlap = 0
for r in net.roads.values():
    rlen = r.length / config.WORLD_SCALE
    for lane in r.lanes:
        on = sorted([v for v in lane.vehicles if v.current_road is r], key=lambda v: v.road_progress)
        for i in range(len(on)-1):
            gap = (on[i+1].road_progress - on[i].road_progress) * rlen - (on[i].length + on[i+1].length) / 2
            if gap < 0:
                overlap += 1

print(f'겹침: {overlap}건')
print(f'완료: done={len(sim.completed_vehicles)}, active={len(sim.all_vehicles)}')
print('DONE')
