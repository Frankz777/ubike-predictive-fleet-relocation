import os
import pandas as pd
import numpy as np
import pickle
from datetime import datetime
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_squared_error, r2_score
import lightgbm as lgb

class YouBikePredictor:
    def __init__(self):
        self.model = None
        self.station_stats = {}
        
    def prepare_features(self, trips_path, stations_path, weather_path):
        print("Loading files for predictor training...")
        trips = pd.read_csv(trips_path)
        stations = pd.read_csv(stations_path)
        weather = pd.read_csv(weather_path)
        
        # Convert times
        trips['start_time'] = pd.to_datetime(trips['start_time'])
        trips['end_time'] = pd.to_datetime(trips['end_time'])
        
        # We aggregate trips into hourly bins
        trips['start_hour'] = trips['start_time'].dt.floor('h')
        trips['end_hour'] = trips['end_time'].dt.floor('h')
        
        # Calculate outflows and inflows per station per hour
        outflows = trips.groupby(['start_hour', 'start_sno']).size().reset_index(name='outflow')
        outflows.columns = ['time', 'sno', 'outflow']
        
        inflows = trips.groupby(['end_hour', 'end_sno']).size().reset_index(name='inflow')
        inflows.columns = ['time', 'sno', 'inflow']
        
        # Create a full grid of time and sno to ensure no missing hours
        min_time = min(trips['start_hour'].min(), trips['end_hour'].min())
        max_time = max(trips['start_hour'].max(), trips['end_hour'].max())
        all_hours = pd.date_range(start=min_time, end=max_time, freq='h')
        
        # Grid construction
        snos = stations['sno'].unique()
        grid = pd.MultiIndex.from_product([all_hours, snos], names=['time', 'sno']).to_frame().reset_index(drop=True)
        
        # Merge outflows and inflows
        df = grid.merge(outflows, on=['time', 'sno'], how='left').fillna(0)
        df = df.merge(inflows, on=['time', 'sno'], how='left').fillna(0)
        df['net_flow'] = df['inflow'] - df['outflow']
        
        # Add weather features
        df['date'] = df['time'].dt.strftime('%Y-%m-%d')
        df = df.merge(weather, on='date', how='left')
        
        # Add station features including name and area (district)
        df = df.merge(stations[['sno', 'name', 'area', 'lat', 'lng', 'capacity']], on='sno', how='left')
        
        # Time-based features
        df['hour'] = df['time'].dt.hour
        df['day_of_week'] = df['time'].dt.dayofweek
        df['is_weekend'] = (df['day_of_week'] >= 5).astype(int)
        
        # Extra ML features
        df['is_rush_hour'] = (((df['hour'] >= 7) & (df['hour'] <= 9)) | ((df['hour'] >= 17) & (df['hour'] <= 19))) & (df['is_weekend'] == 0)
        df['is_rush_hour'] = df['is_rush_hour'].astype(int)
        
        df['is_near_mrt'] = df['name'].fillna('').str.contains('捷運').astype(int)
        df['is_near_school'] = df['name'].fillna('').str.contains('國小|國中|高中|大學|科大|學校').astype(int)
        
        df['area'] = df['area'].fillna('未知').astype(str)
        unique_areas = sorted(df['area'].unique())
        self.area_mapping = {area: idx for idx, area in enumerate(unique_areas)}
        df['area_code'] = df['area'].map(self.area_mapping)
        
        # Compute historical baseline stats (target encoding) for each station by hour & weekday/weekend
        print("Computing station historical averages...")
        stats_group = df.groupby(['sno', 'hour', 'is_weekend'])['net_flow'].agg(['mean', 'std']).reset_index()
        stats_group.rename(columns={'mean': 'hist_mean_flow', 'std': 'hist_std_flow'}, inplace=True)
        
        # Store for real-time inference lookup
        for _, row in stats_group.iterrows():
            sno_str = str(row['sno'])
            if sno_str.endswith('.0'):
                sno_str = sno_str[:-2]
            key = (sno_str, int(row['hour']), int(row['is_weekend']))
            self.station_stats[key] = {
                'mean': row['hist_mean_flow'],
                'std': row['hist_std_flow'] if not pd.isna(row['hist_std_flow']) else 0.0
            }
            
        df = df.merge(stats_group, on=['sno', 'hour', 'is_weekend'], how='left')
        
        # Lag features
        print("Generating lag features...")
        df.sort_values(by=['sno', 'time'], inplace=True)
        df['lag_1h'] = df.groupby('sno')['net_flow'].shift(1)
        df['lag_2h'] = df.groupby('sno')['net_flow'].shift(2)
        df['lag_24h'] = df.groupby('sno')['net_flow'].shift(24)
        
        # Fill missing lags with historical averages
        df['lag_1h'] = df['lag_1h'].fillna(df['hist_mean_flow'])
        df['lag_2h'] = df['lag_2h'].fillna(df['hist_mean_flow'])
        df['lag_24h'] = df['lag_24h'].fillna(df['hist_mean_flow'])
        
        return df.dropna()

    def train(self, data_dir="data"):
        trips_path = os.path.join(data_dir, "historical_trips.csv")
        stations_path = os.path.join(data_dir, "stations.csv")
        weather_path = os.path.join(data_dir, "weather.csv")
        
        df = self.prepare_features(trips_path, stations_path, weather_path)
        
        # Define features and target
        feature_cols = [
            'lat', 'lng', 'capacity', 'hour', 'day_of_week', 'is_weekend',
            'is_rush_hour', 'is_near_mrt', 'is_near_school', 'area_code',
            'is_rainy', 'temp', 'hist_mean_flow', 'hist_std_flow',
            'lag_1h', 'lag_2h', 'lag_24h'
        ]
        X = df[feature_cols]
        y = df['net_flow']
        
        # Train/Test split chronologically
        train_size = int(len(df) * 0.8)
        X_train, X_test = X.iloc[:train_size], X.iloc[train_size:]
        y_train, y_test = y.iloc[:train_size], y.iloc[train_size:]
        
        print(f"Training LightGBM model with {len(X_train)} samples...")
        self.model = lgb.LGBMRegressor(
            n_estimators=150,
            learning_rate=0.08,
            num_leaves=31,
            random_state=42,
            verbose=-1
        )
        self.model.fit(X_train, y_train)
        
        # Evaluate
        preds = self.model.predict(X_test)
        rmse = np.sqrt(mean_squared_error(y_test, preds))
        r2 = r2_score(y_test, preds)
        print(f"Model Training Completed. Test RMSE: {rmse:.4f}, R2 Score: {r2:.4f}")
        
        # Save model and stats
        self.save(os.path.join(data_dir, "predictor.pkl"))
        
    def save(self, filepath):
        with open(filepath, 'wb') as f:
            pickle.dump({
                'model': self.model,
                'station_stats': self.station_stats,
                'area_mapping': self.area_mapping
            }, f)
        print(f"Saved predictor object to {filepath}")
        
    def load(self, filepath):
        with open(filepath, 'rb') as f:
            data = pickle.load(f)
            self.model = data['model']
            self.station_stats = data['station_stats']
            self.area_mapping = data.get('area_mapping', {})
        print(f"Loaded predictor object from {filepath}")
        
    def predict_next_hours(self, station_meta, current_time, weather_info, recent_flows_1h, recent_flows_2h, recent_flows_24h):
        """
        Predict net flow for a single station for the next hour.
        """
        hour = current_time.hour
        day_of_week = current_time.weekday()
        is_weekend = 1 if day_of_week >= 5 else 0
        sno = str(station_meta['sno'])
        
        # Retrieve historical stats
        stats = self.station_stats.get((sno, hour, is_weekend), {'mean': 0.0, 'std': 0.0})
        hist_mean = stats['mean']
        hist_std = stats['std']
        
        # Area code mapping
        area = station_meta.get('area', '未知')
        area_code = self.area_mapping.get(area, -1)
        
        # Proximity features
        name = station_meta.get('name', '')
        is_near_mrt = 1 if '捷運' in name else 0
        is_near_school = 1 if any(kw in name for kw in ['國小', '國中', '高中', '大學', '科大', '學校']) else 0
        
        # Rush hour
        is_rush_hour = 1 if (((hour >= 7 and hour <= 9) or (hour >= 17 and hour <= 19)) and is_weekend == 0) else 0
        
        # Construct single feature vector
        features = pd.DataFrame([{
            'lat': station_meta['lat'],
            'lng': station_meta['lng'],
            'capacity': station_meta['capacity'],
            'hour': hour,
            'day_of_week': day_of_week,
            'is_weekend': is_weekend,
            'is_rush_hour': is_rush_hour,
            'is_near_mrt': is_near_mrt,
            'is_near_school': is_near_school,
            'area_code': area_code,
            'is_rainy': weather_info['is_rainy'],
            'temp': weather_info['temp'],
            'hist_mean_flow': hist_mean,
            'hist_std_flow': hist_std,
            'lag_1h': recent_flows_1h.get(sno, hist_mean),
            'lag_2h': recent_flows_2h.get(sno, hist_mean),
            'lag_24h': recent_flows_24h.get(sno, hist_mean)
        }])
        
        return self.model.predict(features)[0]

    def predict_all_stations(self, stations_meta, current_time, weather_info, recent_flows_1h, recent_flows_2h, recent_flows_24h):
        """
        Predict net flow for all stations in batch.
        """
        hour = current_time.hour
        day_of_week = current_time.weekday()
        is_weekend = 1 if day_of_week >= 5 else 0
        is_rush_hour = 1 if (((hour >= 7 and hour <= 9) or (hour >= 17 and hour <= 19)) and is_weekend == 0) else 0
        
        rows = []
        for s in stations_meta:
            sno = str(s['sno'])
            stats = self.station_stats.get((sno, hour, is_weekend), {'mean': 0.0, 'std': 0.0})
            hist_mean = stats['mean']
            hist_std = stats['std']
            
            area = s.get('area', '未知')
            area_code = self.area_mapping.get(area, -1)
            
            name = s.get('name', '')
            is_near_mrt = 1 if '捷運' in name else 0
            is_near_school = 1 if any(kw in name for kw in ['國小', '國中', '高中', '大學', '科大', '學校']) else 0
            
            rows.append({
                'lat': s['lat'],
                'lng': s['lng'],
                'capacity': s['capacity'],
                'hour': hour,
                'day_of_week': day_of_week,
                'is_weekend': is_weekend,
                'is_rush_hour': is_rush_hour,
                'is_near_mrt': is_near_mrt,
                'is_near_school': is_near_school,
                'area_code': area_code,
                'is_rainy': weather_info['is_rainy'],
                'temp': weather_info['temp'],
                'hist_mean_flow': hist_mean,
                'hist_std_flow': hist_std,
                'lag_1h': recent_flows_1h.get(sno, hist_mean),
                'lag_2h': recent_flows_2h.get(sno, hist_mean),
                'lag_24h': recent_flows_24h.get(sno, hist_mean)
            })
            
        features = pd.DataFrame(rows)
        preds = self.model.predict(features)
        return {str(s['sno']): preds[i] for i, s in enumerate(stations_meta)}

if __name__ == "__main__":
    predictor = YouBikePredictor()
    predictor.train()
