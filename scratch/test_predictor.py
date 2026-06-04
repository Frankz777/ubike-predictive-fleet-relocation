import json
from datetime import datetime
from src.predictor import YouBikePredictor

predictor = YouBikePredictor()
predictor.load("data/predictor.pkl")

with open("data/stations.json", "r", encoding="utf-8") as f:
    stations = json.load(f)

s = stations[0]
weather = {"is_rainy": 0, "temp": 28.0}
current_time = datetime(2026, 6, 1, 7, 0, 0)
recent_1h = {}
recent_2h = {}
recent_24h = {}

print("Station meta:", s)
print("Keys of station_stats (first 3):", list(predictor.station_stats.keys())[:3])

try:
    pred = predictor.predict_next_hours(s, current_time, weather, recent_1h, recent_2h, recent_24h)
    print("Prediction:", pred)
except Exception as e:
    import traceback
    traceback.print_exc()
