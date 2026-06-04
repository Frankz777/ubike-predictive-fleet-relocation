import traceback
from src.simulator import YouBikeSimulator

try:
    sim = YouBikeSimulator(
        stations_json_path="data/stations.json",
        predictor_path="data/predictor.pkl",
        strategy="COMBINED",
        fleet_size=3
    )
    print("Initial time:", sim.current_time)
    print("Stepping forward 15 mins...")
    sim.run_step(15)
    print("Step 1 complete. Time now:", sim.current_time)
    print("Stepping forward another 15 mins...")
    sim.run_step(15)
    print("Step 2 complete. Time now:", sim.current_time)
except Exception as e:
    traceback.print_exc()
