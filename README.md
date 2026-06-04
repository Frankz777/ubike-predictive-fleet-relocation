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

### 2. 處理資料並生成模擬歷史數據
將您下載的 YouBike 站點快照 `data.json` 放入專案根目錄，並運行數據生成器以合成 21 天的通勤歷史車流：
```bash
python src/data_generator.py data.json
```

### 3. 訓練預測模型
這會使用合成的歷史資料，特徵工程化後訓練 LightGBM 預測模型，並存檔為 `data/predictor.pkl`：
```bash
python src/predictor.py
```

### 4. 啟動 FastAPI 模擬伺服器
```bash
python -m src.server
```
啟動後，在瀏覽器中打開：**[http://127.0.0.1:8000](http://127.0.0.1:8000)**。

---

## 📊 沙盒操作說明
1. 進入網頁後，點擊左側控制面板的 **「🔄 初始化模擬」**。
2. 點擊 **「▶️ 自動播放」**（或點擊「單步前進」）。
3. 觀察早上 **07:00 - 09:00** 的通勤尖峰：
   - 捷運科技大樓站等工作商圈會迅速湧入還車，站點變**藍色 (爆滿)**。
   - 住宅區/學區車子被借光，站點變**紅色 (缺車)**。
   - 紫色圓點（發財車）會主動移動，載走藍色站點的車送往紅色站點。
4. 點擊地圖上的圓點，可以查詢該站點的實時預測流量、租車費率與還車回饋金額。
