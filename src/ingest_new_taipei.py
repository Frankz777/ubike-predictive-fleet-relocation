import os
import csv
import json

def ingest_stations():
    csv_filename = "010e5b15-3823-4b20-b401-b1cf000550c5-新北市公共自行車租賃系統(YouBike2.0)-0513895181207460143.csv"
    
    if not os.path.exists(csv_filename):
        print(f"Error: {csv_filename} not found.")
        return
    
    stations = []
    print(f"Reading {csv_filename}...")
    with open(csv_filename, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                # Filter inactive stations (act == 0)
                act = int(row.get('act', 1))
                if act == 0:
                    continue
                
                sno = row.get('sno', '').strip()
                name = row.get('sna', '').strip()
                if name.startswith("YouBike2.0_"):
                    name = name[11:]
                
                area = row.get('sarea', '').strip()
                lat = float(row.get('lat', 0.0))
                lng = float(row.get('lng', 0.0))
                capacity = int(row.get('tot_quantity', 20))
                initial_bikes = int(row.get('sbi_quantity', capacity // 2))
                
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
                # Skip rows with format errors
                continue
                
    print(f"Successfully processed {len(stations)} active stations.")
    
    # Save to data directory
    os.makedirs("data", exist_ok=True)
    
    # Save json
    json_path = os.path.join("data", "stations.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(stations, f, ensure_ascii=False, indent=4)
    print(f"Saved stations to {json_path}")
    
    # Save csv
    csv_path = os.path.join("data", "stations.csv")
    with open(csv_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['sno', 'name', 'area', 'lat', 'lng', 'capacity', 'initial_bikes'])
        for s in stations:
            writer.writerow([
                s['sno'], s['name'], s['area'], s['lat'], s['lng'], s['capacity'], s['initial_bikes']
            ])
    print(f"Saved stations to {csv_path}")

if __name__ == "__main__":
    ingest_stations()
