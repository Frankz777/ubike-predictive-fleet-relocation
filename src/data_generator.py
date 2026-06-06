import os
import json
import random
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

def clean_station_name(name):
    # Remove 'YouBike2.0_' prefix if it exists
    if name.startswith("YouBike2.0_"):
        return name[11:]
    return name

import re

def load_and_parse_stations(json_path):
    print(f"Parsing stations from {json_path} using regex...")
    with open(json_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Split content by station objects
    # YouBike data items start with {"sno":...} or similar
    raw_objects = re.findall(r'\{[^{}]*?"sno"\s*:\s*".*?"\}', content, re.DOTALL)
    if not raw_objects:
        # Fallback split if formatting is very broken
        raw_objects = content.split("},{")
        
    stations = []
    for obj_text in raw_objects:
        try:
            # Extract fields using regex
            sno_match = re.search(r'"sno"\s*:\s*"([^"]+)"', obj_text)
            sna_match = re.search(r'"sna"\s*:\s*"([^"]+)"', obj_text)
            sarea_match = re.search(r'"sarea"\s*:\s*"([^"]+)"', obj_text)
            
            # Match lat, lng, capacity, bikes (support both Chinese and English keys)
            lat_match = re.search(r'"(?:緯度|lat)"\s*:\s*([0-9.]+)', obj_text)
            lng_match = re.search(r'"(?:經度|lng)"\s*:\s*([0-9. ]+)', obj_text) # Allow space in coordinates
            tot_match = re.search(r'"(?:數量|tot)"\s*:\s*([0-9]+)', obj_text)
            bikes_match = re.search(r'"(?:available_rent_bikes|sbi)"\s*:\s*([0-9]+)', obj_text)
            
            if sno_match and sna_match:
                sno = sno_match.group(1)
                name = clean_station_name(sna_match.group(1))
                area = sarea_match.group(1) if sarea_match else ""
                
                lat = float(lat_match.group(1)) if lat_match else 0.0
                # Clean up any potential spaces in coordinates
                lng_str = lng_match.group(1).replace(" ", "") if lng_match else "0.0"
                lng = float(lng_str)
                
                capacity = int(tot_match.group(1)) if tot_match else 20
                initial_bikes = int(bikes_match.group(1)) if bikes_match else capacity // 2
                
                if lat == 0.0 or lng == 0.0:
                    continue
                    
                stations.append({
                    "sno": sno,
                    "name": name,
                    "area": area,
                    "lat": lat,
                    "lng": lng,
                    "capacity": capacity,
                    "initial_bikes": min(initial_bikes, capacity)
                })
        except Exception as e:
            # Silently skip bad matches
            continue
            
    print(f"Successfully parsed {len(stations)} stations using regex.")
    return stations

def generate_synthetic_data(stations, days=14, output_dir="data"):
    os.makedirs(output_dir, exist_ok=True)
    
    # Save processed stations
    stations_df = pd.DataFrame(stations)
    stations_df.to_csv(os.path.join(output_dir, "stations.csv"), index=False, encoding='utf-8')
    with open(os.path.join(output_dir, "stations.json"), "w", encoding="utf-8") as f:
        json.dump(stations, f, ensure_ascii=False, indent=4)
        
    print(f"Saved stations metadata to {output_dir}")
    
    # 1. Define station types for interesting demand patterns
    # Residential vs. Commercial/Work vs. General
    station_types = {}
    for s in stations:
        name = s["name"]
        # Classification heuristics based on names
        if any(keyword in name for keyword in ["捷運", "科技大學", "國北教大", "師範大學", "體育館", "科大"]):
            station_types[s["sno"]] = "Work"
        elif any(keyword in name for keyword in ["公園", "市場", "社區", "住宅", "宿舍"]):
            station_types[s["sno"]] = "Residential"
        else:
            station_types[s["sno"]] = "General"
            
    # Precompute arrays for speed
    lat = np.array([s["lat"] for s in stations])
    lng = np.array([s["lng"] for s in stations])
    capacity = np.array([s["capacity"] for s in stations])
    
    # Calculate distance matrix (1533 x 1533)
    print("Precomputing distance matrix...")
    lat_diff = lat[:, np.newaxis] - lat[np.newaxis, :]
    lng_diff = lng[:, np.newaxis] - lng[np.newaxis, :]
    dist_matrix = np.sqrt(lat_diff**2 + lng_diff**2)
    dist_factor = np.exp(-dist_matrix * 100)
    np.fill_diagonal(dist_factor, 0.0) # No self-loops
    
    # Destination classification indicators
    dest_is_work = np.array([1 if station_types[s["sno"]] == "Work" else 0 for s in stations])
    dest_is_residential = np.array([1 if station_types[s["sno"]] == "Residential" else 0 for s in stations])
            
    # 2. Generate Weather calendar
    start_date = datetime(2026, 5, 1) # Generate historical data from May 1, 2026
    weather_records = []
    for d in range(days):
        current_date = start_date + timedelta(days=d)
        date_str = current_date.strftime("%Y-%m-%d")
        
        # Weather simulation: 25% chance of rain
        is_rainy = 1 if random.random() < 0.25 else 0
        temp = round(random.normalvariate(28.0, 3.0), 1)
        weather_records.append({
            "date": date_str,
            "is_rainy": is_rainy,
            "temp": temp
        })
        
    weather_df = pd.DataFrame(weather_records)
    weather_df.to_csv(os.path.join(output_dir, "weather.csv"), index=False)
    print("Saved weather logs.")
    
    # 3. Generate Trip Events
    trips = []
    
    print(f"Generating synthetic trips for {days} days...")
    for d in range(days):
        current_date = start_date + timedelta(days=d)
        is_weekend = 1 if current_date.weekday() >= 5 else 0
        day_weather = weather_records[d]
        is_rainy = day_weather["is_rainy"]
        
        # Base multiplier for trips: lower on weekends and significantly lower when rainy
        base_multiplier = 1.0
        if is_weekend:
            base_multiplier *= 0.7
        if is_rainy:
            base_multiplier *= 0.25
            
        # Hourly activity weights
        hourly_weights = []
        for hour in range(24):
            if is_weekend:
                weight = np.exp(-((hour - 15) ** 2) / 18)
            else:
                weight = 0.15 + np.exp(-((hour - 8.5) ** 2) / 1.5) + np.exp(-((hour - 18) ** 2) / 2.0)
            hourly_weights.append(weight)
            
        hourly_weights = np.array(hourly_weights) / sum(hourly_weights)
        
        # Scale daily target trips
        daily_target_trips = int(len(stations) * 30 * base_multiplier)
        
        for hour in range(24):
            hour_trips_count = int(daily_target_trips * hourly_weights[hour])
            if hour_trips_count <= 0:
                continue
                
            # Compute start probabilities
            start_probs = capacity.copy().astype(float)
            if not is_weekend:
                if 7 <= hour <= 9:
                    for idx, s in enumerate(stations):
                        stype = station_types[s["sno"]]
                        if stype == "Residential":
                            start_probs[idx] *= 4.0
                        elif stype == "Work":
                            start_probs[idx] *= 0.3
                elif 17 <= hour <= 19:
                    for idx, s in enumerate(stations):
                        stype = station_types[s["sno"]]
                        if stype == "Residential":
                            start_probs[idx] *= 0.3
                        elif stype == "Work":
                            start_probs[idx] *= 4.0
            
            start_probs /= start_probs.sum()
            
            # Select start station indices in bulk
            start_indices = np.random.choice(len(stations), size=hour_trips_count, p=start_probs)
            
            # Compute direction matching factors for destinations
            direction_factor = np.ones(len(stations))
            if not is_weekend:
                if 7 <= hour <= 9:
                    direction_factor = np.where(dest_is_work == 1, 3.0, 1.0)
                elif 17 <= hour <= 19:
                    direction_factor = np.where(dest_is_residential == 1, 3.0, 1.0)
            
            # Precompute destination probability matrix for this hour (shape: 1533 x 1533)
            dest_probs_matrix = (capacity * direction_factor)[np.newaxis, :] * dist_factor
            row_sums = dest_probs_matrix.sum(axis=1, keepdims=True)
            dest_probs_matrix = np.where(row_sums > 0, dest_probs_matrix / row_sums, 0.0)
            
            # Group by start index to select destinations in bulk per starting station
            start_counts = np.bincount(start_indices, minlength=len(stations))
            
            for start_idx, count in enumerate(start_counts):
                if count <= 0:
                    continue
                    
                p = dest_probs_matrix[start_idx]
                if p.sum() <= 0:
                    p = np.ones(len(stations))
                    p[start_idx] = 0.0
                    p /= p.sum()
                    
                dest_indices = np.random.choice(len(stations), size=count, p=p)
                start_station = stations[start_idx]
                
                for j in range(count):
                    dest_station = stations[dest_indices[j]]
                    minutes_offset = random.randint(0, 59)
                    seconds_offset = random.randint(0, 59)
                    start_time = current_date.replace(hour=hour, minute=minutes_offset, second=seconds_offset)
                    
                    duration = int(np.random.lognormal(mean=2.4, sigma=0.5))
                    duration = max(2, min(duration, 90))
                    end_time = start_time + timedelta(minutes=duration)
                    
                    trips.append({
                        "start_time": start_time.strftime("%Y-%m-%d %H:%M:%S"),
                        "end_time": end_time.strftime("%Y-%m-%d %H:%M:%S"),
                        "start_sno": start_station["sno"],
                        "end_sno": dest_station["sno"],
                        "duration": duration
                    })
                    
        print(f"Generated day {d+1}/{days}...")
                
    trips_df = pd.DataFrame(trips)
    trips_df.to_csv(os.path.join(output_dir, "historical_trips.csv"), index=False)
    print(f"Generated {len(trips_df)} trips. Saved to {output_dir}/historical_trips.csv")
    
if __name__ == "__main__":
    import sys
    stations_json = os.path.join("data", "stations.json")
    if os.path.exists(stations_json):
        print(f"Loading stations directly from {stations_json}")
        with open(stations_json, "r", encoding="utf-8") as f:
            stations = json.load(f)
    else:
        json_file = "data.json"
        if len(sys.argv) > 1:
            json_file = sys.argv[1]
        
        if not os.path.exists(json_file):
            print(f"Error: {json_file} does not exist.")
            sys.exit(1)
            
        stations = load_and_parse_stations(json_file)
        
    # Generate 14 days of historical training data to keep it efficient but comprehensive
    generate_synthetic_data(stations, days=14)
