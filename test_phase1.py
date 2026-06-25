"""
프로젝트 검증 스크립트
Project Validation & Testing Script
"""

import sys
import os
from pathlib import Path

# 경로 설정
project_dir = Path(__file__).parent
sys.path.insert(0, str(project_dir))

def test_imports():
    """모든 모듈 임포트 테스트"""
    print("🧪 모듈 임포트 테스트 중...")
    
    try:
        import config
        print("  ✓ config.py")
    except Exception as e:
        print(f"  ✗ config.py - {e}")
        return False
    
    try:
        from simulation.road_network import RoadNetwork, Intersection, Road, Lane
        print("  ✓ simulation/road_network.py")
    except Exception as e:
        print(f"  ✗ simulation/road_network.py - {e}")
        return False
    
    try:
        from simulation.vehicle import Vehicle, VehicleGenerator, find_shortest_path
        print("  ✓ simulation/vehicle.py")
    except Exception as e:
        print(f"  ✗ simulation/vehicle.py - {e}")
        return False
    
    try:
        from simulation.traffic_light import TrafficLight, SignalController
        print("  ✓ simulation/traffic_light.py")
    except Exception as e:
        print(f"  ✗ simulation/traffic_light.py - {e}")
        return False
    
    try:
        from simulation.simulator import Simulator
        print("  ✓ simulation/simulator.py")
    except Exception as e:
        print(f"  ✗ simulation/simulator.py - {e}")
        return False
    
    try:
        from optimization.fixed_time import FixedTimeController, create_fixed_time_controller
        print("  ✓ optimization/fixed_time.py")
    except Exception as e:
        print(f"  ✗ optimization/fixed_time.py - {e}")
        return False
    
    try:
        from visualization.renderer import TrafficRenderer, create_renderer
        print("  ✓ visualization/renderer.py")
    except Exception as e:
        print(f"  ✗ visualization/renderer.py - {e}")
        return False
    
    return True


def test_basic_network():
    """기본 네트워크 생성 테스트"""
    print("\n🌐 기본 네트워크 생성 테스트 중...")
    
    try:
        from simulation.road_network import RoadNetwork
        
        network = RoadNetwork()
        
        # 교차로 생성
        network.add_intersection("A", 100, 100)
        network.add_intersection("B", 300, 100)
        network.add_intersection("C", 100, 300)
        network.add_intersection("D", 300, 300)
        
        # 도로 생성
        network.add_road("A", "B", num_lanes=2, direction="E")
        network.add_road("B", "A", num_lanes=2, direction="W")
        network.add_road("A", "C", num_lanes=2, direction="S")
        network.add_road("C", "A", num_lanes=2, direction="N")
        
        stats = network.get_network_stats()
        print(f"  ✓ 교차로: {stats['num_intersections']}, 도로: {stats['num_roads']}, 차선: {stats['total_lanes']}")
        
        return True
    except Exception as e:
        print(f"  ✗ 네트워크 생성 실패 - {e}")
        return False


def test_simulator():
    """시뮬레이터 생성 테스트"""
    print("\n⚙️  시뮬레이터 테스트 중...")
    
    try:
        from simulation.road_network import RoadNetwork
        from simulation.simulator import Simulator
        import config
        
        network = RoadNetwork()
        network.add_intersection("A", 100, 100)
        network.add_intersection("B", 300, 100)
        network.add_road("A", "B", direction="E")
        network.add_road("B", "A", direction="W")
        
        simulator = Simulator(network, seed=config.RANDOM_SEED)
        simulator.setup_vehicle_generation(50, 'uniform')
        
        # 10 스텝 실행
        for i in range(10):
            simulator.step()
        
        stats = simulator.get_simulation_stats()
        print(f"  ✓ 시뮬레이션: {simulator.current_step} 스텝, "
              f"차량: {stats['active_vehicles']}, 완료: {stats['completed_vehicles']}")
        
        return True
    except Exception as e:
        print(f"  ✗ 시뮬레이터 테스트 실패 - {e}")
        import traceback
        traceback.print_exc()
        return False


def test_fixed_time_controller():
    """Fixed-Time 제어기 테스트"""
    print("\n🚦 Fixed-Time 제어기 테스트 중...")
    
    try:
        from simulation.road_network import RoadNetwork
        from simulation.simulator import Simulator
        from optimization.fixed_time import create_fixed_time_controller
        import config
        
        network = RoadNetwork()
        network.add_intersection("A", 100, 100)
        network.add_intersection("B", 300, 100)
        network.add_road("A", "B", direction="E")
        network.add_road("B", "A", direction="W")
        
        simulator = Simulator(network, seed=config.RANDOM_SEED)
        controller = create_fixed_time_controller(simulator, 'uniform_60')
        
        plan = controller.get_current_plan()
        print(f"  ✓ Fixed-Time 계획: {len(plan)} 교차로")
        
        return True
    except Exception as e:
        print(f"  ✗ Fixed-Time 제어기 테스트 실패 - {e}")
        import traceback
        traceback.print_exc()
        return False


def run_all_tests():
    """모든 테스트 실행"""
    print("=" * 60)
    print("🧪 교통신호 최적화 시스템 - Phase 1 검증")
    print("=" * 60)
    
    results = []
    
    # 테스트 실행
    results.append(("모듈 임포트", test_imports()))
    results.append(("기본 네트워크", test_basic_network()))
    results.append(("시뮬레이터", test_simulator()))
    results.append(("Fixed-Time 제어", test_fixed_time_controller()))
    
    # 결과 출력
    print("\n" + "=" * 60)
    print("📊 테스트 결과")
    print("=" * 60)
    
    for name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status}: {name}")
    
    # 종합 결과
    all_passed = all(result for _, result in results)
    print("\n" + "=" * 60)
    
    if all_passed:
        print("✅ Phase 1 모든 테스트 통과!")
        print("\n다음 단계:")
        print("1. 다음 명령어로 대화형 시뮬레이션 실행:")
        print("   python main.py")
        print("\n2. 또는 배치 모드로 실행:")
        print("   python main.py --batch --scenario simple_4way --duration 300")
    else:
        print("❌ 일부 테스트 실패. 위의 오류를 확인하세요.")
    
    print("=" * 60)
    
    return all_passed


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
