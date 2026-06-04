import os
import random
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from src.optimizer import FleetOptimizer
from src.predictor import YouBikePredictor

class YouBikeSimulator:
    def __init__(self, stations_json_path, predictor_path=None, strategy="BASELINE", fleet_size=3):
        """
        strategy: "BASELINE" (no action), "RELOCATION" (trucks only), "PRICING" (dynamic pricing only), "COMBINED" (both)
        """
        import json
        with open(stations_json_path, 'r', encoding='utf-8') as f:
            self.stations_meta = json.load(f)
            
        self.strategy = strategy
        self.current_time = datetime(2026, 6, 1, 7, 0, 0) # Start simulation on June 1, 2026 (Monday 7:00 AM)
        
        # Station runtime status
        self.stations = {}
        for s in self.stations_meta:
            self.stations[s["sno"]] = {
                "sno": s["sno"],
                "name": s["name"],
                "lat": s["lat"],
                "lng": s["lng"],
                "capacity": s["capacity"],
                "bikes": s["initial_bikes"],
                # Pricing rates
                "rent_multiplier": 1.0,
                "return_reward": 0.0
            }
            
        # Truck fleet
        self.optimizer = FleetOptimizer(truck_capacity=20, speed_kmh=40.0)
        self.trucks = []
        for i in range(fleet_size):
            # Start trucks at coordinates of the first station
            first_station = self.stations_meta[0]
            self.trucks.append({
                "id": i + 1,
                "lat": first_station["lat"],
                "lng": first_station["lng"],
                "bikes": 0,
                "state": "IDLE", # IDLE, MOVING_TO_PICK, MOVING_TO_DROP
                "target_sno": None,
                "target_lat": None,
                "target_lng": None,
                "action_count": 0
            })
            
        # ML Predictor
        self.predictor = None
        if predictor_path and os.path.exists(predictor_path):
            self.predictor = YouBikePredictor()
            self.predictor.load(predictor_path)
            
        # Weather
        self.weather = {"is_rainy": 0, "temp": 28.0}
        
        # Ongoing trips in transit: list of dicts {"end_time": datetime, "end_sno": str, "revenue": float, "return_reward": float}
        self.trips_in_transit = []
        
        # Statistical counters
        self.metrics = {
            "total_borrows": 0,
            "stockouts": 0,
            "overflows": 0,
            "revenue": 0.0,
            "relocation_cost": 0.0,
            "rewards_paid": 0.0,
            "distance_traveled": 0.0
        }
        
        # Net flow recording history for lags (hourly interval aggregation)
        # sno -> date_hour -> outflow/inflow
        self.hourly_history = {}
        
        # Cached predictions
        self.predictions = {s["sno"]: 0.0 for s in self.stations_meta}

    def set_weather(self, is_rainy, temp):
        self.weather = {"is_rainy": is_rainy, "temp": temp}

    def get_recent_lags(self):
        # Compute real recent flow lags (1h, 2h, 24h) for each station
        recent_1h = {}
        recent_2h = {}
        recent_24h = {}
        
        now = self.current_time
        time_1h_ago = now - timedelta(hours=1)
        time_2h_ago = now - timedelta(hours=2)
        time_24h_ago = now - timedelta(hours=24)
        
        for sno in self.stations:
            hist = self.hourly_history.get(sno, {})
            recent_1h[sno] = hist.get(time_1h_ago.hour, 0.0)
            recent_2h[sno] = hist.get(time_2h_ago.hour, 0.0)
            recent_24h[sno] = hist.get(time_24h_ago.hour, 0.0)
            
        return recent_1h, recent_2h, recent_24h

    def run_step(self, step_minutes=5):
        """
        Step the simulation forward by N minutes.
        """
        end_step_time = self.current_time + timedelta(minutes=step_minutes)
        
        # 1. Periodically run Predictions and Optimizations (every hour/30 minutes)
        if self.current_time.minute == 0:
            self._update_predictions_and_decisions()
            
        # 2. Process Return Events that complete during this step
        completed_trips = [t for t in self.trips_in_transit if t["end_time"] <= end_step_time]
        self.trips_in_transit = [t for t in self.trips_in_transit if t["end_time"] > end_step_time]
        
        # Sort by end time to process sequentially
        completed_trips.sort(key=lambda x: x["end_time"])
        for trip in completed_trips:
            sno = trip["end_sno"]
            station = self.stations[sno]
            
            # Check if there is space to return
            if station["bikes"] >= station["capacity"]:
                # Station Overflow! User redirected to nearest station with space
                self.metrics["overflows"] += 1
                alternative_sno = self._find_nearest_station_with_space(sno)
                if alternative_sno:
                    # Redirect with a small delay
                    alt_station = self.stations[alternative_sno]
                    alt_station["bikes"] += 1
                    # Collect discounted revenue due to inconvenience
                    self.metrics["revenue"] += trip["revenue"] * 0.8
                    self.metrics["rewards_paid"] += trip["return_reward"]
                else:
                    # System failure (entire region full)
                    pass
            else:
                station["bikes"] += 1
                self.metrics["revenue"] += trip["revenue"]
                self.metrics["rewards_paid"] += trip["return_reward"]
                
            # Log inflow history
            hour_key = trip["end_time"].hour
            sno_hist = self.hourly_history.setdefault(sno, {})
            sno_hist[hour_key] = sno_hist.get(hour_key, 0) + 1

        # 3. Simulate customer arrivals / borrow requests during this interval
        self._simulate_customer_borrows(step_minutes)
        
        # 4. Simulate Truck Movements
        self._simulate_truck_actions(step_minutes)
        
        self.current_time = end_step_time

    def _update_predictions_and_decisions(self):
        # A. Predict
        if self.predictor:
            recent_1h, recent_2h, recent_24h = self.get_recent_lags()
            for s in self.stations_meta:
                sno = s["sno"]
                pred = self.predictor.predict_next_hours(
                    s, self.current_time, self.weather,
                    recent_1h, recent_2h, recent_24h
                )
                self.predictions[sno] = pred
                
        # B. Apply Decisions based on strategies
        # Dynamic Pricing
        if self.strategy in ["PRICING", "COMBINED"]:
            for sno, station in self.stations.items():
                pricing = self.optimizer.calculate_dynamic_pricing(
                    sno, self.predictions[sno], station["bikes"], station["capacity"]
                )
                station["rent_multiplier"] = pricing["rent_multiplier"]
                station["return_reward"] = pricing["return_reward"]
        else:
            # Reset default pricing
            for station in self.stations.values():
                station["rent_multiplier"] = 1.0
                station["return_reward"] = 0.0
                
        # Vehicle Relocation
        if self.strategy in ["RELOCATION", "COMBINED"]:
            current_bikes_dict = {sno: s["bikes"] for sno, s in self.stations.items()}
            self.trucks = self.optimizer.generate_relocation_jobs(
                self.stations_meta, self.predictions, current_bikes_dict, self.trucks
            )

    def _simulate_customer_borrows(self, minutes):
        is_weekend = 1 if self.current_time.weekday() >= 5 else 0
        hour = self.current_time.hour
        
        # Estimate overall borrow rate scaling factors
        weather_mult = 0.25 if self.weather["is_rainy"] else 1.0
        weekend_mult = 0.7 if is_weekend else 1.0
        
        # Rush hour multipliers
        rush_mult = 1.0
        if not is_weekend:
            if 7 <= hour <= 9 or 17 <= hour <= 19:
                rush_mult = 3.0
                
        # Average interval borrows (scaled by number of stations)
        avg_borrows_per_min = (len(self.stations) * 0.05) * weather_mult * weekend_mult * rush_mult
        expected_borrows = avg_borrows_per_min * minutes
        
        # Poisson distribution for number of arrivals
        num_borrows = np.random.poisson(expected_borrows)
        
        for _ in range(num_borrows):
            # Select start station based on capacity and rush hours
            start_probs = []
            for s in self.stations_meta:
                sno = s["sno"]
                station = self.stations[sno]
                prob = station["capacity"]
                
                # Boost probability based on rush hour profiles
                is_work = any(kw in s["name"] for kw in ["捷運", "科大", "大學", "科技"])
                if not is_weekend:
                    if is_work and 17 <= hour <= 19:
                        prob *= 4.0
                    elif not is_work and 7 <= hour <= 9:
                        prob *= 4.0
                start_probs.append(prob)
                
            start_probs = np.array(start_probs) / sum(start_probs)
            start_idx = np.random.choice(len(self.stations_meta), p=start_probs)
            start_sno = self.stations_meta[start_idx]["sno"]
            start_station = self.stations[start_sno]
            
            # Check availability
            if start_station["bikes"] <= 0:
                self.metrics["stockouts"] += 1
                continue
                
            # Perform borrow
            start_station["bikes"] -= 1
            self.metrics["total_borrows"] += 1
            
            # Calculate destination
            dest_probs = []
            for idx, s in enumerate(self.stations_meta):
                if s["sno"] == start_sno:
                    dest_probs.append(0.0)
                    continue
                dist = np.sqrt((s["lat"] - start_station["lat"])**2 + (s["lng"] - start_station["lng"])**2)
                dist_factor = np.exp(-dist * 100)
                dest_probs.append(s["capacity"] * dist_factor)
                
            dest_probs = np.array(dest_probs) / sum(dest_probs)
            dest_idx = np.random.choice(len(self.stations_meta), p=dest_probs)
            dest_sno = self.stations_meta[dest_idx]["sno"]
            
            # Ride duration
            duration = int(np.random.lognormal(mean=2.4, sigma=0.5))
            duration = max(2, min(duration, 90))
            
            # Calculate fares
            base_fare = 10.0 # base 10 NTD
            multiplier = start_station["rent_multiplier"]
            revenue = base_fare * multiplier
            reward = self.stations[dest_sno]["return_reward"] # reward for returning to target station
            
            # Schedule return
            trip_time_offset = random.randint(0, minutes)
            end_time = self.current_time + timedelta(minutes=trip_time_offset + duration)
            
            self.trips_in_transit.append({
                "end_time": end_time,
                "end_sno": dest_sno,
                "revenue": revenue,
                "return_reward": reward
            })
            
            # Log outflow history
            hour_key = self.current_time.hour
            sno_hist = self.hourly_history.setdefault(start_sno, {})
            sno_hist[hour_key] = sno_hist.get(hour_key, 0) - 1

    def _simulate_truck_actions(self, minutes):
        for truck in self.trucks:
            if truck["state"] == "IDLE":
                continue
                
            # Calculate distance to target
            dist_lat = truck["target_lat"] - truck["lat"]
            dist_lng = truck["target_lng"] - truck["lng"]
            total_dist = np.sqrt(dist_lat**2 + dist_lng**2)
            
            # Move truck
            speed = self.optimizer.speed_degrees_per_min * minutes
            if total_dist <= speed:
                # Truck arrived
                truck["lat"] = truck["target_lat"]
                truck["lng"] = truck["target_lng"]
                
                # Perform loading/unloading
                station = self.stations[truck["target_sno"]]
                action_count = truck["action_count"]
                
                if truck["state"] == "MOVING_TO_PICK":
                    # Load bikes from station onto truck
                    actual_load = min(action_count, station["bikes"])
                    station["bikes"] -= actual_load
                    truck["bikes"] += actual_load
                    self.metrics["relocation_cost"] += actual_load * 10.0 # 10 NTD labor cost per bike
                elif truck["state"] == "MOVING_TO_DROP":
                    # Unload bikes to station
                    actual_drop = min(action_count, station["capacity"] - station["bikes"])
                    station["bikes"] += actual_drop
                    truck["bikes"] -= actual_drop
                    self.metrics["relocation_cost"] += actual_drop * 10.0
                    
                # Reset truck state
                truck["state"] = "IDLE"
                truck["target_sno"] = None
                truck["target_lat"] = None
                truck["target_lng"] = None
                truck["action_count"] = 0
            else:
                # Interpolate move
                move_ratio = speed / total_dist
                truck["lat"] += dist_lat * move_ratio
                truck["lng"] += dist_lng * move_ratio
                
                travel_km = speed * 111.0
                self.metrics["distance_traveled"] += travel_km
                self.metrics["relocation_cost"] += travel_km * 5.0 # 5 NTD fuel/wear cost per km

    def _find_nearest_station_with_space(self, base_sno):
        base_station = self.stations[base_sno]
        best_station_sno = None
        best_dist = float('inf')
        
        for sno, station in self.stations.items():
            if sno == base_sno:
                continue
            if station["bikes"] < station["capacity"]:
                dist = np.sqrt((station["lat"] - base_station["lat"])**2 + (station["lng"] - base_station["lng"])**2)
                if dist < best_dist:
                    best_dist = dist
                    best_station_sno = sno
        return best_station_sno
