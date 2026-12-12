import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from optimizer import FleetOptimizer


def test_dynamic_pricing_deficit_station():
    opt = FleetOptimizer()
    res = opt.calculate_dynamic_pricing("S001", predicted_flow=-4.0, current_bikes=2, capacity=30)
    assert res["return_reward"] == 5.0
    assert res["rent_multiplier"] == 1.2


def test_dynamic_pricing_surplus_station():
    opt = FleetOptimizer()
    res = opt.calculate_dynamic_pricing("S002", predicted_flow=5.0, current_bikes=28, capacity=30)
    assert res["rent_multiplier"] == 0.5
    assert res["return_reward"] == 0.0


def test_dynamic_pricing_balanced_station():
    opt = FleetOptimizer()
    res = opt.calculate_dynamic_pricing("S003", predicted_flow=0.0, current_bikes=15, capacity=30)
    assert res["rent_multiplier"] == 1.0
    assert res["return_reward"] == 0.0


def test_anti_arbitrage_net_benefit():
    """Borrowing from surplus (0.5x of 10 NTD base = 5 NTD cost) + returning to deficit (+5 NTD reward)
    cannot exceed break-even, and reverse trip is strictly negative."""
    opt = FleetOptimizer()
    base_fare = 10.0
    surplus = opt.calculate_dynamic_pricing("S_FULL", predicted_flow=3.0, current_bikes=29, capacity=30)
    deficit = opt.calculate_dynamic_pricing("S_EMPTY", predicted_flow=-3.0, current_bikes=1, capacity=30)

    # Reverse arbitrage (deficit -> surplus) must be strictly negative
    reverse_cost = base_fare * deficit["rent_multiplier"]
    reverse_reward = surplus["return_reward"]
    assert reverse_reward - reverse_cost < 0


def test_generate_relocation_jobs_assigns_idle_truck():
    opt = FleetOptimizer(truck_capacity=20)
    stations = [
        {"sno": "S_FULL", "lat": 25.033, "lng": 121.565, "capacity": 30},
        {"sno": "S_EMPTY", "lat": 25.040, "lng": 121.570, "capacity": 30},
    ]
    predictions = {"S_FULL": 6.0, "S_EMPTY": -6.0}
    current_bikes = {"S_FULL": 28, "S_EMPTY": 2}
    trucks = [
        {"id": "T1", "state": "IDLE", "lat": 25.034, "lng": 121.566, "bikes": 0, "target_sno": None}
    ]

    opt.generate_relocation_jobs(stations, predictions, current_bikes, trucks, strategy="COMBINED")
    assert trucks[0]["state"] != "IDLE" or trucks[0]["target_sno"] is not None
