import numpy as np

class FleetOptimizer:
    def __init__(self, truck_capacity=20, speed_kmh=40.0):
        self.truck_capacity = truck_capacity
        self.speed_degrees_per_min = (speed_kmh / 111.0) / 60.0  # Approx degree conversion (1 deg lat = 111km)
        
    def calculate_dynamic_pricing(self, sno, predicted_flow, current_bikes, capacity):
        """
        Returns dynamic rent multiplier and return rewards.
        - Rent Multiplier: discount for borrowing from surplus stations
        - Return Reward: credits/discounts for returning to deficit stations
        """
        occupancy_ratio = current_bikes / max(1, capacity)
        
        # Default rates
        rent_multiplier = 1.0
        return_reward = 0.0
        
        # Deficit station (near empty, and outflow predicted to be high)
        if occupancy_ratio < 0.15 or (predicted_flow < -2 and occupancy_ratio < 0.3):
            # Encourage returns (rewards)
            return_reward = 5.0  # 5 NTD credit back to user
            # Discourage borrows (normal or slightly higher price, but here we just keep it normal to avoid user anger, or increase slightly)
            rent_multiplier = 1.2
            
        # Surplus station (near full, and inflow predicted to be high)
        elif occupancy_ratio > 0.85 or (predicted_flow > 2 and occupancy_ratio > 0.7):
            # Encourage borrows (discount)
            rent_multiplier = 0.5  # 50% discount
            return_reward = 0.0
            
        return {
            "rent_multiplier": rent_multiplier,
            "return_reward": return_reward
        }

    def generate_relocation_jobs(self, stations, predictions, current_bikes_dict, trucks, strategy="RELOCATION"):
        """
        Generates relocation routes for idle trucks.
        stations: list of station dicts with lat, lng, capacity, etc.
        predictions: dict of predicted flows (sno -> float)
        current_bikes_dict: dict of current bikes (sno -> int)
        trucks: list of active truck dicts
        strategy: simulation strategy ("RELOCATION" or "COMBINED")
        
        Returns:
            list of jobs assigned to trucks.
        """
        # 1. Identify source (surplus) and sink (deficit) stations
        surplus_stations = []
        deficit_stations = []
        
        # If COMBINED, we assume dynamic pricing absorbs 30% of the predicted flow gap
        pricing_absorption = 0.7 if strategy == "COMBINED" else 1.0
        
        for s in stations:
            sno = s["sno"]
            capacity = s["capacity"]
            curr = current_bikes_dict.get(sno, capacity // 2)
            pred_flow = predictions.get(sno, 0.0)
            
            # Proactive prediction: remaining gap after pricing mitigation
            projected = curr + (pred_flow * pricing_absorption)
            occupancy_proj = projected / max(1, capacity)
            
            # If the remaining gap is still out of safety bounds, VRP handles it (Hard Compensation)
            if occupancy_proj < 0.2:
                # Needs bikes
                needed = int(capacity * 0.5 - projected)
                if needed > 0:
                    deficit_stations.append({
                        "sno": sno,
                        "lat": s["lat"],
                        "lng": s["lng"],
                        "deficit": needed,
                        "urgency": 0.2 - occupancy_proj
                    })
            elif occupancy_proj > 0.8:
                # Excess bikes
                excess = int(projected - capacity * 0.5)
                if excess > 0:
                    surplus_stations.append({
                        "sno": sno,
                        "lat": s["lat"],
                        "lng": s["lng"],
                        "surplus": excess,
                        "excess_ratio": occupancy_proj - 0.8
                    })
                    
        # Sort by urgency/excess
        deficit_stations.sort(key=lambda x: x["urgency"], reverse=True)
        surplus_stations.sort(key=lambda x: x["excess_ratio"], reverse=True)
        
        # 2. Assign tasks to idle trucks
        for truck in trucks:
            if truck["state"] != "IDLE":
                continue
                
            # If truck has bikes, it needs to drop them off at a deficit station first
            if truck["bikes"] > 0 and len(deficit_stations) > 0:
                # Find closest deficit station
                best_station = None
                best_dist = float('inf')
                for d_station in deficit_stations:
                    dist = np.sqrt((truck["lat"] - d_station["lat"])**2 + (truck["lng"] - d_station["lng"])**2)
                    if dist < best_dist:
                        best_dist = dist
                        best_station = d_station
                
                if best_station:
                    drop_count = min(truck["bikes"], best_station["deficit"])
                    truck["state"] = "MOVING_TO_DROP"
                    truck["target_sno"] = best_station["sno"]
                    truck["target_lat"] = best_station["lat"]
                    truck["target_lng"] = best_station["lng"]
                    truck["action_count"] = drop_count
                    
                    # Update simulated deficit
                    best_station["deficit"] -= drop_count
                    if best_station["deficit"] <= 0:
                        deficit_stations.remove(best_station)
                        
            # If truck is empty, find a surplus station to load bikes
            elif truck["bikes"] < self.truck_capacity and len(surplus_stations) > 0:
                # Find closest surplus station
                best_station = None
                best_dist = float('inf')
                for s_station in surplus_stations:
                    dist = np.sqrt((truck["lat"] - s_station["lat"])**2 + (truck["lng"] - s_station["lng"])**2)
                    if dist < best_dist:
                        best_dist = dist
                        best_station = s_station
                
                if best_station:
                    pickup_count = min(self.truck_capacity - truck["bikes"], best_station["surplus"])
                    truck["state"] = "MOVING_TO_PICK"
                    truck["target_sno"] = best_station["sno"]
                    truck["target_lat"] = best_station["lat"]
                    truck["target_lng"] = best_station["lng"]
                    truck["action_count"] = pickup_count
                    
                    # Update simulated surplus
                    best_station["surplus"] -= pickup_count
                    if best_station["surplus"] <= 0:
                        surplus_stations.remove(best_station)
                        
        return trucks
