import os
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from src.simulator import YouBikeSimulator

app = FastAPI(title="YouBike Predictive Fleet Relocation & Pricing Sandbox")

# CORS middleware to allow local testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Active simulator instance
simulator_instance = None

class SimConfig(BaseModel):
    strategy: str = "BASELINE"
    fleet_size: int = 3
    is_rainy: int = 0
    temp: float = 28.0

class StepConfig(BaseModel):
    minutes: int = 15

@app.post("/api/simulation/start")
def start_simulation(config: SimConfig):
    global simulator_instance
    try:
        stations_path = os.path.join("data", "stations.json")
        predictor_path = os.path.join("data", "predictor.pkl")
        
        # Check if stations metadata exists
        if not os.path.exists(stations_path):
            raise HTTPException(status_code=400, detail="Stations metadata not found. Please generate the synthetic data first.")
            
        # Initialize simulation
        simulator_instance = YouBikeSimulator(
            stations_json_path=stations_path,
            predictor_path=predictor_path,
            strategy=config.strategy,
            fleet_size=config.fleet_size
        )
        simulator_instance.set_weather(config.is_rainy, config.temp)
        
        return {"status": "success", "message": "Simulation started", "current_time": simulator_instance.current_time.strftime("%Y-%m-%d %H:%M:%S")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/simulation/step")
def step_simulation(config: StepConfig):
    global simulator_instance
    if not simulator_instance:
        raise HTTPException(status_code=400, detail="No active simulation. Please call /api/simulation/start first.")
        
    try:
        # Step simulation forward
        simulator_instance.run_step(step_minutes=config.minutes)
        
        # Gather current state
        stations_data = []
        for sno, s in simulator_instance.stations.items():
            stations_data.append({
                "sno": s["sno"],
                "name": s["name"],
                "bikes": s["bikes"],
                "capacity": s["capacity"],
                "lat": s["lat"],
                "lng": s["lng"],
                "rent_multiplier": s["rent_multiplier"],
                "return_reward": s["return_reward"],
                "predicted_flow": simulator_instance.predictions.get(sno, 0.0)
            })
            
        trucks_data = []
        for t in simulator_instance.trucks:
            trucks_data.append({
                "id": t["id"],
                "lat": t["lat"],
                "lng": t["lng"],
                "bikes": t["bikes"],
                "state": t["state"],
                "target_sno": t["target_sno"],
                "action_count": t["action_count"]
            })
            
        # Format metrics nicely
        net_revenue = simulator_instance.metrics["revenue"] - simulator_instance.metrics["relocation_cost"] - simulator_instance.metrics["rewards_paid"]
        co2_emitted = simulator_instance.metrics["distance_traveled"] * 0.25
        
        return {
            "current_time": simulator_instance.current_time.strftime("%Y-%m-%d %H:%M:%S"),
            "is_weekend": 1 if simulator_instance.current_time.weekday() >= 5 else 0,
            "weather": simulator_instance.weather,
            "metrics": {
                "total_borrows": simulator_instance.metrics["total_borrows"],
                "stockouts": simulator_instance.metrics["stockouts"],
                "overflows": simulator_instance.metrics["overflows"],
                "revenue": round(simulator_instance.metrics["revenue"], 1),
                "relocation_cost": round(simulator_instance.metrics["relocation_cost"], 1),
                "rewards_paid": round(simulator_instance.metrics["rewards_paid"], 1),
                "net_revenue": round(net_revenue, 1),
                "distance_traveled": round(simulator_instance.metrics["distance_traveled"], 1),
                "co2_saved": round(simulator_instance.metrics["co2_saved"], 1),
                "co2_emitted": round(co2_emitted, 1)
            },
            "stations": stations_data,
            "trucks": trucks_data,
            "alerts": simulator_instance.alerts
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/stations")
def get_stations():
    stations_path = os.path.join("data", "stations.json")
    if not os.path.exists(stations_path):
        raise HTTPException(status_code=400, detail="Stations metadata not found. Please run the data generator script first.")
    
    import json
    with open(stations_path, 'r', encoding='utf-8') as f:
        return json.load(f)

# Mount static web directory
web_dir = os.path.join("src", "web")
if os.path.exists(web_dir):
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.server:app", host="127.0.0.1", port=8000, reload=True)
