// Simulation Sandbox App Logic
let map;
let stationMarkers = {};
let truckMarkers = [];
let autoPlayInterval = null;
let currentConfig = {
    strategy: "COMBINED",
    fleet_size: 3,
    is_rainy: 0,
    temp: 28.0
};

// UI Elements
const btnStart = document.getElementById("btn-start");
const btnStep = document.getElementById("btn-step");
const btnAuto = document.getElementById("btn-auto");
const strategySelect = document.getElementById("strategy-select");
const fleetSizeRange = document.getElementById("fleet-size-range");
const fleetSizeVal = document.getElementById("fleet-size-val");
const rainyToggle = document.getElementById("rainy-toggle");
const tempRange = document.getElementById("temp-range");
const tempVal = document.getElementById("temp-val");
const speedSelect = document.getElementById("speed-select");

const simTimeEl = document.getElementById("sim-time");
const simWeatherEl = document.getElementById("sim-weather");
const simDayTypeEl = document.getElementById("sim-day-type");

const mNetRevEl = document.getElementById("m-net-rev");
const mBorrowsEl = document.getElementById("m-borrows");
const mStockoutsEl = document.getElementById("m-stockouts");
const mOverflowsEl = document.getElementById("m-overflows");
const serviceLevelRing = document.getElementById("service-level-ring");
const serviceLevelVal = document.getElementById("service-level-val");

const finIncomeEl = document.getElementById("fin-income");
const finDispatchEl = document.getElementById("fin-dispatch");
const finRewardEl = document.getElementById("fin-reward");

// Radial Progress Ring Setup
const radius = serviceLevelRing.r.baseVal.value;
const circumference = radius * 2 * Math.PI;
serviceLevelRing.style.strokeDasharray = `${circumference} ${circumference}`;
serviceLevelRing.style.strokeDashoffset = circumference;

function setServiceLevel(percent) {
    const offset = circumference - (percent / 100 * circumference);
    serviceLevelRing.style.strokeDashoffset = offset;
    serviceLevelVal.textContent = `${Math.round(percent)}%`;
}

// Map Initialization
function initMap() {
    // Initial center on Daan District (roughly around NTU / Technology Building station)
    map = L.map('map', {
        zoomControl: true,
        attributionControl: false
    }).setView([25.022, 121.540], 15);

    // Dark Map Style (CartoDB Dark Matter)
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
        maxZoom: 20
    }).addTo(map);
}

// Fetch Stations metadata and draw placeholders
async function fetchAndRenderStations() {
    try {
        const res = await fetch("/api/stations");
        if (!res.ok) throw new Error("Failed to load stations list");
        const stations = await res.json();
        
        // Clear previous markers
        Object.values(stationMarkers).forEach(m => map.removeLayer(m));
        stationMarkers = {};

        stations.forEach(s => {
            // Choose color based on initial capacity
            const marker = L.circleMarker([s.lat, s.lng], {
                radius: Math.max(5, s.capacity * 0.4),
                fillColor: "#10b981", // default green
                color: "#1e293b",
                weight: 1,
                opacity: 0.8,
                fillOpacity: 0.7
            }).addTo(map);

            marker.bindPopup(`
                <div class="popup-content">
                    <h3>${s.name}</h3>
                    <p>編號: ${s.sno}</p>
                    <p>容量: ${s.capacity}</p>
                </div>
            `);

            stationMarkers[s.sno] = marker;
        });

        // Center map to stations bounds
        if (stations.length > 0) {
            const group = L.featureGroup(Object.values(stationMarkers));
            map.fitBounds(group.getBounds().pad(0.05));
        }
    } catch (e) {
        console.error(e);
        alert("無法讀取站點配置資訊，請先生成歷史數據！");
    }
}

// Occupancy Color Helper
function getOccupancyColor(bikes, capacity) {
    const ratio = bikes / capacity;
    if (ratio < 0.15) return "#ef4444"; // Red (Empty)
    if (ratio < 0.40) return "#f97316"; // Orange (Low)
    if (ratio < 0.70) return "#10b981"; // Green (Normal)
    if (ratio < 0.90) return "#06b6d4"; // Cyan (High)
    return "#3b82f6"; // Blue (Full)
}

// Start simulation
async function startSim() {
    // Read parameters from side controls
    currentConfig.strategy = strategySelect.value;
    currentConfig.fleet_size = parseInt(fleetSizeRange.value);
    currentConfig.is_rainy = rainyToggle.checked ? 1 : 0;
    currentConfig.temp = parseFloat(tempRange.value);

    btnStart.textContent = "⚙️ 初始化中...";
    btnStart.disabled = true;

    try {
        const res = await fetch("/api/simulation/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(currentConfig)
        });
        
        if (!res.ok) throw new Error("Failed to start simulation");
        const data = await res.json();
        
        simTimeEl.textContent = data.current_time;
        btnStep.disabled = false;
        btnAuto.disabled = false;
        
        // Run single step to fetch current station status and draw
        await stepSim(0);
        
    } catch (e) {
        alert(e.message);
    } finally {
        btnStart.textContent = "🔄 初始化模擬";
        btnStart.disabled = false;
    }
}

// Step simulation forward
async function stepSim(minutes = 15) {
    try {
        const isRainy = rainyToggle.checked ? 1 : 0;
        const temp = parseFloat(tempRange.value);
        
        const res = await fetch("/api/simulation/step", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ 
                minutes, 
                is_rainy: isRainy, 
                temp: temp 
            })
        });
        if (!res.ok) throw new Error("Step simulation failed");
        const state = await res.json();
        
        updateUI(state);
    } catch (e) {
        console.error(e);
        stopAutoPlay();
    }
}

// Update Dashboard UI
function updateUI(state) {
    // 1. Time & Weather
    simTimeEl.textContent = state.current_time;
    simWeatherEl.textContent = `${state.weather.is_rainy ? '🌧️ 雨天' : '☀️ 晴天'} ${state.weather.temp}°C`;
    
    if (state.is_weekend) {
        simDayTypeEl.textContent = "週末假日";
        simDayTypeEl.className = "value badge-weekend";
    } else {
        simDayTypeEl.textContent = "工作日";
        simDayTypeEl.className = "value badge-workday";
    }

    // 2. Metrics Cards
    mNetRevEl.textContent = `$${state.metrics.net_revenue.toLocaleString()}`;
    mBorrowsEl.textContent = state.metrics.total_borrows.toLocaleString();
    mStockoutsEl.textContent = state.metrics.stockouts.toLocaleString();
    mOverflowsEl.textContent = state.metrics.overflows.toLocaleString();

    // 3. Service Level Ring
    const totalRequests = state.metrics.total_borrows + state.metrics.stockouts + state.metrics.overflows;
    const serviceLevel = totalRequests > 0 ? (state.metrics.total_borrows / totalRequests) * 100 : 100;
    setServiceLevel(serviceLevel);

    // 4. Financial Table
    finIncomeEl.textContent = `$${state.metrics.revenue.toLocaleString()}`;
    finDispatchEl.textContent = `-$${state.metrics.relocation_cost.toLocaleString()}`;
    finRewardEl.textContent = `-$${state.metrics.rewards_paid.toLocaleString()}`;

    // 5. Update Station markers
    state.stations.forEach(s => {
        const marker = stationMarkers[s.sno];
        if (marker) {
            const color = getOccupancyColor(s.bikes, s.capacity);
            marker.setStyle({ fillColor: color });
            
            // Pulse effects for empty/full stations
            if (s.bikes === 0 || s.bikes === s.capacity) {
                marker.setStyle({ weight: 2, color: color });
            } else {
                marker.setStyle({ weight: 1, color: "#1e293b" });
            }

            // Update Popup contents with rich stats
            const predictedFlowText = s.predicted_flow >= 0 ? `+${s.predicted_flow.toFixed(1)}` : s.predicted_flow.toFixed(1);
            marker.getPopup().setContent(`
                <div class="popup-content">
                    <h3 style="color:${color}">${s.name}</h3>
                    <p><b>現有車輛:</b> ${s.bikes} / ${s.capacity} 台</p>
                    <p><b>時序預測(2h淨流):</b> <span style="color:${s.predicted_flow >= 0 ? '#10b981' : '#ef4444'}">${predictedFlowText}</span></p>
                    <p><b>費率折價:</b> ${s.rent_multiplier.toFixed(1)}x</p>
                    <p><b>還車返利獎勵:</b> <span style="color:#fbbf24">$${s.return_reward} NTD</span></p>
                </div>
            `);
        }
    });

    // 6. Update Truck markers
    // Clear previous truck markers
    truckMarkers.forEach(m => map.removeLayer(m));
    truckMarkers = [];

    state.trucks.forEach(t => {
        let stateClass = "truck-dot";
        if (t.state === "MOVING_TO_PICK") stateClass += " moving-pick";
        if (t.state === "MOVING_TO_DROP") stateClass += " moving-drop";

        const icon = L.divIcon({
            className: 'truck-marker',
            html: `<div class="${stateClass}" title="Truck ${t.id} (${t.state}): ${t.bikes} bikes"></div>`,
            iconSize: [14, 14]
        });

        const marker = L.marker([t.lat, t.lng], { icon: icon }).addTo(map);
        
        let targetText = t.target_sno ? `前往站點 ${t.target_sno}` : "無";
        marker.bindPopup(`
            <div class="popup-content">
                <h3>🚚 調度車隊 #${t.id}</h3>
                <p><b>狀態:</b> ${t.state}</p>
                <p><b>車上載運:</b> ${t.bikes} 輛單車</p>
                <p><b>任務目標:</b> ${targetText}</p>
                <p><b>預估搬運量:</b> ${t.action_count} 輛</p>
            </div>
        `);
        
        truckMarkers.push(marker);
    });
}

// Auto Play handlers
function startAutoPlay() {
    const delay = parseInt(speedSelect.value);
    btnAuto.textContent = "⏸️ 暫停播放";
    btnAuto.classList.remove("btn-accent");
    btnAuto.classList.add("btn-secondary");
    
    autoPlayInterval = setInterval(() => {
        stepSim(15);
    }, delay);
}

function stopAutoPlay() {
    if (autoPlayInterval) {
        clearInterval(autoPlayInterval);
        autoPlayInterval = null;
    }
    btnAuto.textContent = "▶️ 自動播放";
    btnAuto.classList.remove("btn-secondary");
    btnAuto.classList.add("btn-accent");
}

// Event Listeners
btnStart.addEventListener("click", startSim);
btnStep.addEventListener("click", () => stepSim(15));

btnAuto.addEventListener("click", () => {
    if (autoPlayInterval) {
        stopAutoPlay();
    } else {
        startAutoPlay();
    }
});

speedSelect.addEventListener("change", () => {
    if (autoPlayInterval) {
        stopAutoPlay();
        startAutoPlay();
    }
});

fleetSizeRange.addEventListener("input", (e) => {
    fleetSizeVal.textContent = e.target.value;
});

tempRange.addEventListener("input", (e) => {
    tempVal.textContent = e.target.value;
});

// Initialize on Load
window.addEventListener("DOMContentLoaded", async () => {
    initMap();
    await fetchAndRenderStations();
});
