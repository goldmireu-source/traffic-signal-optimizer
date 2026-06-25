"""신규 규칙 검증: 강남역 OSM 장시간 실행 및 분포 확인"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from simulation.osm_importer import load_osm_preset
from simulation.simulator import Simulator
import config

net = load_osm_preset('강남역')
sim = Simulator(net, seed=42)
sim.setup_vehicle_generation(1200, 'uniform', initial_density=0.0)

# 3000스텝 = 300초 실행
for i in range(3000):
    sim.step()

print(f't={sim.current_time:.0f}s  활성:{len(sim.all_vehicles)}  완료:{len(sim.completed_vehicles)}')

# ── 1. next_turn 분포 (목표: 20/20/60) ──────────────────────────────────
turns = {'left': 0, 'right': 0, 'straight': 0}
for v in sim.all_vehicles:
    nt = getattr(v, 'next_turn', 'straight')
    if nt in turns:
        turns[nt] += 1
total = sum(turns.values())
if total > 0:
    L = turns['left'] / total
    R = turns['right'] / total
    S = turns['straight'] / total
    print(f'\n[회전의도 분포]')
    print(f'  left   : {L:.1%}  (목표 20%)')
    print(f'  right  : {R:.1%}  (목표 20%)')
    print(f'  straight: {S:.1%}  (목표 60%)')

# ── 2. 속도 통계 ──────────────────────────────────────────────────────────
if sim.all_vehicles:
    speeds = [v.speed for v in sim.all_vehicles]
    avg_speed = sum(speeds) / len(speeds)
    stopped = sum(1 for s in speeds if s < 0.3)
    print(f'\n[속도 현황]')
    print(f'  평균속도: {avg_speed:.1f} m/s ({avg_speed*3.6:.1f} km/h)')
    print(f'  정차차량: {stopped}/{len(sim.all_vehicles)} ({stopped/len(sim.all_vehicles):.0%})')

# ── 3. U턴 관련 참조 제거 확인 ───────────────────────────────────────────
has_uturn_turn = any(
    getattr(v, 'next_turn', '') == 'uturn'
    for v in sim.all_vehicles + sim.completed_vehicles
)
print(f'\n[U턴 제거 확인] next_turn==uturn 차량: {"있음 ❌" if has_uturn_turn else "없음 ✅"}')

print('\nALL CHECKS DONE')
