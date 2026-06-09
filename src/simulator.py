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
            "distance_traveled": 0.0,
            "co2_saved": 0.0
        }
        
        # Net flow recording history for lags (hourly interval aggregation)
        # sno -> date_hour -> outflow/inflow
        self.hourly_history = {}
        
        # Cached predictions
        self.predictions = {s["sno"]: 0.0 for s in self.stations_meta}
        self.alerts = []
        
        # Precompute station structures for high performance simulation
        self.is_work = {s["sno"]: any(kw in s["name"] for kw in ["捷運", "科大", "大學", "科技", "學校", "國中", "國小", "高中"]) for s in self.stations_meta}
        
        lats = np.array([s["lat"] for s in self.stations_meta])
        lngs = np.array([s["lng"] for s in self.stations_meta])
        self.station_capacities = np.array([s["capacity"] for s in self.stations_meta])
        
        # Distance matrix
        lat_diff = lats[:, np.newaxis] - lats[np.newaxis, :]
        lng_diff = lngs[:, np.newaxis] - lngs[np.newaxis, :]
        dist_matrix = np.sqrt(lat_diff**2 + lng_diff**2)
        self.dist_factors = np.exp(-dist_matrix * 100)
        np.fill_diagonal(self.dist_factors, 0.0)
        
        # Precompute static destination probabilities matrix
        dest_probs_matrix = self.station_capacities[np.newaxis, :] * self.dist_factors
        row_sums = dest_probs_matrix.sum(axis=1, keepdims=True)
        self.dest_probs_matrix = np.where(row_sums > 0, dest_probs_matrix / row_sums, 0.0)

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
                
            # Accumulate CO2 saved from self-relocation incentives
            if trip.get("return_reward", 0.0) > 0.0:
                self.metrics["co2_saved"] += 0.3  # 300g CO2 saved per rewarded return
            if trip.get("rent_multiplier", 1.0) < 1.0:
                self.metrics["co2_saved"] += 0.15 # 150g CO2 saved per discounted rent
                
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
            self.predictions = self.predictor.predict_all_stations(
                self.stations_meta, self.current_time, self.weather,
                recent_1h, recent_2h, recent_24h
            )
                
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
                self.stations_meta, self.predictions, current_bikes_dict, self.trucks, self.strategy
            )

        # C. Generate Alerts for predicted shortages/overflows
        time_str = self.current_time.strftime("%H:%M")
        new_alerts = []
        for sno, station in self.stations.items():
            pred_flow = self.predictions.get(sno, 0.0)
            capacity = station["capacity"]
            curr = station["bikes"]
            projected = curr + pred_flow
            occupancy_proj = projected / max(1, capacity)
            
            if occupancy_proj < 0.15:
                msg = f"預估 1 小時後無車可借（剩餘 {max(0, int(projected))} 輛）。"
                if self.strategy in ["PRICING", "COMBINED"]:
                    msg += "已啟動借車 50% 折扣。"
                if self.strategy in ["RELOCATION", "COMBINED"]:
                    is_dispatched = any(t["target_sno"] == sno for t in self.trucks)
                    if is_dispatched:
                        msg += "已派遣調度車隊前往補給。"
                new_alerts.append({
                    "time": time_str,
                    "station": station["name"],
                    "msg": msg,
                    "type": "danger"
                })
            elif occupancy_proj > 0.90:
                msg = f"預估 1 小時後車位爆滿（剩餘 {max(0, int(capacity - projected))} 個空位）。"
                if self.strategy in ["PRICING", "COMBINED"]:
                    msg += "已啟用還車 $5 返利獎勵。"
                if self.strategy in ["RELOCATION", "COMBINED"]:
                    is_dispatched = any(t["target_sno"] == sno for t in self.trucks)
                    if is_dispatched:
                        msg += "已派遣調度車隊前往載運。"
                new_alerts.append({
                    "time": time_str,
                    "station": station["name"],
                    "msg": msg,
                    "type": "warning"
                })
                
        # Append and limit to last 50 alerts
        self.alerts.extend(new_alerts)
        self.alerts = self.alerts[-50:]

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
        if num_borrows <= 0:
            return
            
        # Select start stations in bulk
        start_probs = self.station_capacities.copy().astype(float)
        if not is_weekend:
            is_work_arr = np.array([self.is_work[s["sno"]] for s in self.stations_meta])
            if 17 <= hour <= 19:
                start_probs = np.where(is_work_arr, start_probs * 4.0, start_probs)
            elif 7 <= hour <= 9:
                start_probs = np.where(~is_work_arr, start_probs * 4.0, start_probs)
                
        start_probs /= start_probs.sum()
        start_indices = np.random.choice(len(self.stations_meta), size=num_borrows, p=start_probs)
        
        # Group by starting station using bincount
        start_counts = np.bincount(start_indices, minlength=len(self.stations_meta))
        
        for start_idx, count_val in enumerate(start_counts):
            count = int(count_val)
            if count <= 0:
                continue
                
            start_sno = self.stations_meta[start_idx]["sno"]
            start_station = self.stations[start_sno]
            
            # Limit borrows by available bikes at this station
            actual_borrows = int(min(count, start_station["bikes"]))
            stockouts = int(count - actual_borrows)
            self.metrics["stockouts"] += stockouts
            
            if actual_borrows <= 0:
                continue
                
            start_station["bikes"] -= actual_borrows
            self.metrics["total_borrows"] += actual_borrows
            
            # Draw destinations in bulk for actual borrows from this station
            p = self.dest_probs_matrix[start_idx]
            if p.sum() <= 0:
                p = np.ones(len(self.stations_meta))
                p[start_idx] = 0.0
                p /= p.sum()
                
            dest_indices = np.random.choice(len(self.stations_meta), size=actual_borrows, p=p)
            
            for j in range(actual_borrows):
                dest_idx = dest_indices[j]
                dest_sno = self.stations_meta[dest_idx]["sno"]
                
                duration = int(np.random.lognormal(mean=2.4, sigma=0.5))
                duration = max(2, min(duration, 90))
                
                # Fares
                base_fare = 10.0
                multiplier = start_station["rent_multiplier"]
                revenue = base_fare * multiplier
                reward = self.stations[dest_sno]["return_reward"]
                
                trip_time_offset = random.randint(0, minutes)
                end_time = self.current_time + timedelta(minutes=trip_time_offset + duration)
                
                self.trips_in_transit.append({
                    "end_time": end_time,
                    "end_sno": dest_sno,
                    "revenue": revenue,
                    "return_reward": reward,
                    "rent_multiplier": multiplier
                })
                
            # Log outflow history
            hour_key = self.current_time.hour
            sno_hist = self.hourly_history.setdefault(start_sno, {})
            sno_hist[hour_key] = sno_hist.get(hour_key, 0) - actual_borrows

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
                
                # Accumulate travel distance and cost for the final segment
                travel_km = total_dist * 111.0
                self.metrics["distance_traveled"] += travel_km
                self.metrics["relocation_cost"] += travel_km * 5.0
                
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
