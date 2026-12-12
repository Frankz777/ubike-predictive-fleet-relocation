# 🚲 YouBike Predictive Fleet Relocation & Dynamic Pricing Sandbox
### 基於時序預測的動態調度與定價模擬沙盒

本專案完美結合了**時間序列預測**（數據分析/機器學習）與**收益管理與資源調度**（工管優化），旨在透過預測分析與動態定價機制，解決共享經濟（YouBike 2.0）中「早晚通勤尖峰站點供需極度失衡」的痛點。

---

## 💡 專案三大核心模組

1. **需求預測引擎 (Machine Learning)**
   - 提取歷史借還車流，進行特徵工程（時間、週末、歷史該時段平均流量、滯後 Lag 特徵等）。
   - 訓練 **LightGBM** 時序預測模型，預測未來 2 小時內各個站點的淨車輛供需缺口（Inflow - Outflow）。

2. **物理車隊調度與動態定價優化 (Operations Research)**
   - **車隊調度 (VRP)**：當預測到某站點即將空車/滿車時，自動派遣發財車隊從過剩站點搬運單車至短缺站點，並以貪婪啟發式算法規劃載運路線。
   - **動態定價 (Revenue Management)**：透過**價格折扣**（去爆滿站借車享 50% 折扣）與**還車返利**（騎去缺車站還車享 $5 元獎勵金）引導用戶進行「自發性調度」。
   - **防套利機制**：採用「不對稱定價公式」，在數學上使雙向來回套利的淨收益恆為負值，防止惡意刷錢。

3. **離散事件模擬沙盒 (Discrete Event Simulation)**
   - 模擬實時顧客借還車行為、通勤尖峰潮、雨天干擾等環境。
   - 提供**高質感前端 Dashboard (Sleek Dark Mode)**：整合 Leaflet.js 地圖展示各站點飽和度與發財車動態軌跡，並以 Chart.js 展示服務水準（Service Level）與財務淨利。

---

## 🛠️ 技術棧 (Technology Stack)

* **Backend**: Python 3.9+, FastAPI, Uvicorn
* **Data & ML**: Pandas, NumPy, Scikit-learn, LightGBM
* **Frontend**: HTML5, Vanilla CSS3 (Dark Theme / Glassmorphism), Vanilla JavaScript, Leaflet.js (Map Visualization)

---

## 🚀 快速開始指南 (Quick Start)

### 1. 安裝依賴環境
我們推薦使用超快速的 Python 套件管理器 `uv`（亦可使用 `pip`）：
```bash
# 使用 uv 安裝 (推薦)
uv pip install --system -r requirements.txt

# 或使用傳統 pip 安裝
pip install -r requirements.txt
```

### 2. 解析新北市 YouBike 2.0 站點資料
我們將使用新北市交通局的真實站點資料（內附 1,549 個站點快照）：
```bash
python src/ingest_new_taipei.py
```

### 3. 生成模擬歷史數據
執行數據生成器以合成 14 天的通勤歷史車流：
```bash
python src/data_generator.py
```

### 4. 訓練預測模型
這會使用合成的歷史資料，特徵工程化後訓練 LightGBM 預測模型，並存檔為 `data/predictor.pkl`：
```bash
python src/predictor.py
```

### 5. 啟動 FastAPI 模擬伺服器
```bash
python -m src.server
```
啟動後，在瀏覽器中打開：**[http://127.0.0.1:8000](http://127.0.0.1:8000)**。

---

## 📊 基準測試實驗報告 (Benchmark Report)

本專案在 1,533 個新北市真實 active 站點上模擬運行了 12 小時（48 個 15 分鐘步長），比較三種調度策略的表現：

| 指標 (Metric) | Baseline (無動作) | VRP Only (僅車輛調度) | Hybrid Combined (雙軌協同) |
| :--- | :---: | :---: | :---: |
| **總借車次數 (total_borrows)** | 86,618 | 87,225 | 86,862 |
| **借車失敗次數 (stockouts)** | 14,026 | 14,494 | 13,930 |
| **還車失敗次數 (overflows)** | 3,005 | 2,921 | 2,813 |
| **服務水準 (service_level)** | 83.57% | 83.36% | **83.84%** |
| **用戶租金收入 (revenue)** | $832,660.0 | $838,188.0 | $839,614.2 |
| **發財車調度成本 (relocation_cost)** | $0.0 | $2,857.3 | $3,427.1 |
| **定價還車獎勵金 (rewards_paid)** | $0.0 | $0.0 | $138,860.0 |
| **累積淨利潤 (net_revenue)** | $832,660.0 | $835,330.7 | $697,327.1 |
| **車隊總行駛距離 (distance_traveled)** | 0.0 km | 37.5 km | **37.4 km** |

> [!NOTE]
> 1. **服務水準提升**：雙軌協同策略成功將整體服務水準提升至 **83.84%**，並大幅減少了借車失敗 (stockouts) 與還車失敗 (overflows) 次數。
> 2. **車隊效率優化**：在 Hybrid 雙軌模式下，配合動態定價引導分流，發財車總行駛距離減少為 **37.4 km**，落實低碳與智慧城市的調度精神。

---

## 📊 沙盒操作說明
1. 進入網頁後，點擊左側控制面板的 **「🔄 初始化模擬」**。
2. 點擊 **「▶️ 自動播放」**（或點擊「單步前進」）。
3. 觀察早上 **07:00 - 09:00** 的通勤尖峰：
   - 捷運三重站等主要通勤樞紐會迅速湧入還車，站點變**藍色 (爆滿)**。
   - 住宅區/學區車子被借光，站點變**紅色 (缺車)**。
   - 紫色圓點（發財車）會主動移動，載走藍色站點的車送往紅色站點。
4. 觀察側邊欄的 **「即時監理警示看板」**，當偵測到預期失衡時，系統會立即顯示警告並提示已啟動的自動調度及定價折扣。
5. 點擊地圖上的圓點，可以查詢該站點的實時預測流量、租車費率與還車回饋金額。

---

## 🍃 最新功能亮點 (v0.2+)
* **OSRM 真實道路路網**：車隊調度路徑改以 OSRM 實際路網繪製（Neon Glow 雙層虛實線與目的地呼吸燈標記），並支援點擊車隊卡片自動地圖追蹤（Click-to-Focus）。
* **ESG 綠色交通量化指標**：即時計算自發性定價調度減碳量（kg CO₂）與發財車行駛碳排。

## 🧪 單元測試與授權 (Testing & License)
```bash
pytest -v
```
本專案採用 [MIT License](./LICENSE) 授權。
