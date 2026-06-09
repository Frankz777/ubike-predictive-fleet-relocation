// Simulation Sandbox App Logic
let map;
let markerClusterGroup;
let stationMarkers = {};
let truckMarkers = [];
let truckMarkersObj = {};
let activeRouteLines = {};
let lastFetchTime = {};
let cachedCoords = {};
let activeTruckTargets = {};
let autoPlayInterval = null;
let rawStationsData = [];
let currentSelectedDistrict = "ALL";
let lastSimulationState = null;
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
const mCo2SavedEl = document.getElementById("m-co2-saved");
const mCo2EmittedEl = document.getElementById("m-co2-emitted");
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
    // Initial center on New Taipei City (Sanchong/Banqiao core area)
    map = L.map('map', {
        zoomControl: true,
        attributionControl: false
    }).setView([25.06, 121.49], 12);

    // Dark Map Style (CartoDB Dark Matter)
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
        maxZoom: 20
    }).addTo(map);

    // Initialize Marker Cluster Group with custom icon function representing average occupancy
    markerClusterGroup = L.markerClusterGroup({
        maxClusterRadius: 45,
        showCoverageOnHover: false,
        zoomToBoundsOnClick: true,
        iconCreateFunction: function(cluster) {
            const markers = cluster.getAllChildMarkers();
            let totalBikes = 0;
            let totalCapacity = 0;
            
            markers.forEach(m => {
                const cap = m.options.capacity !== undefined ? m.options.capacity : 30;
                const bk = m.options.bikes !== undefined ? m.options.bikes : Math.round(cap * 0.5);
                totalCapacity += cap;
                totalBikes += bk;
            });
            
            const ratio = totalCapacity > 0 ? (totalBikes / totalCapacity) : 0.5;
            let clusterClass = 'cluster-balanced';
            if (ratio < 0.15) {
                clusterClass = 'cluster-deficit';
            } else if (ratio < 0.40) {
                clusterClass = 'cluster-warning';
            } else if (ratio > 0.90) {
                clusterClass = 'cluster-surplus';
            }
            
            return L.divIcon({
                html: `<div><span>${markers.length}</span></div>`,
                className: `marker-cluster ${clusterClass}`,
                iconSize: L.point(40, 40)
            });
        }
    });
}

// Fetch Stations metadata and draw placeholders
async function fetchAndRenderStations() {
    try {
        const res = await fetch("/api/stations");
        if (!res.ok) throw new Error("Failed to load stations list");
        rawStationsData = await res.json();
        
        // Dynamically populate district selector dropdown
        const districtSelect = document.getElementById("district-select");
        if (districtSelect) {
            districtSelect.innerHTML = `<option value="ALL">顯示全部新北市 (小站點標記)</option>`;
            const districts = [...new Set(rawStationsData.map(s => s.area))].filter(Boolean).sort();
            districts.forEach(d => {
                const opt = document.createElement("option");
                opt.value = d;
                opt.textContent = `${d} (${rawStationsData.filter(s => s.area === d).length} 站)`;
                districtSelect.appendChild(opt);
            });
        }
        
        drawStationMarkers();
    } catch (e) {
        console.error(e);
        alert("無法讀取站點配置資訊，請先生成歷史數據！");
    }
}

function drawStationMarkers() {
    // Clear previous markers & cluster layers
    if (markerClusterGroup) {
        markerClusterGroup.clearLayers();
        map.removeLayer(markerClusterGroup);
    }
    Object.values(stationMarkers).forEach(m => map.removeLayer(m));
    stationMarkers = {};

    const isAll = currentSelectedDistrict === "ALL";
    const clusterToggle = document.getElementById("cluster-toggle");
    const isClusterEnabled = clusterToggle ? clusterToggle.checked : true;
    const filtered = isAll ? rawStationsData : rawStationsData.filter(s => s.area === currentSelectedDistrict);
    const markersToAdd = [];

    filtered.forEach(s => {
        // Use tiny markers when showing all stations to prevent clutter, and normal sized markers when zoomed to a district
        const rad = isAll ? 2.5 : Math.max(4, s.capacity * 0.15 + 1);
        
        // Lookup last simulated status if available
        let lastBikes = Math.round(s.capacity * 0.5);
        if (lastSimulationState) {
            const stState = lastSimulationState.stations.find(item => item.sno === s.sno);
            if (stState) lastBikes = stState.bikes;
        }

        const marker = L.circleMarker([s.lat, s.lng], {
            radius: rad,
            fillColor: getOccupancyColor(lastBikes, s.capacity),
            color: "#1e293b",
            weight: isAll ? 0.5 : 1,
            opacity: isAll ? 0.6 : 0.8,
            fillOpacity: isAll ? 0.5 : 0.7,
            // Custom properties for clustering and search
            sno: s.sno,
            capacity: s.capacity,
            bikes: lastBikes
        });

        // Set rich popup contents initially
        const predictedFlowText = "0.0";
        marker.bindPopup(`
            <div class="popup-content">
                <h3>${s.name}</h3>
                <p><b>現有車輛:</b> ${lastBikes} / ${s.capacity} 台</p>
                <p><b>行政區:</b> ${s.area || '未分類'}</p>
                <p><b>站點編號:</b> ${s.sno}</p>
            </div>
        `);

        stationMarkers[s.sno] = marker;
        markersToAdd.push(marker);
    });

    if (isAll && isClusterEnabled) {
        markerClusterGroup.addLayers(markersToAdd);
        map.addLayer(markerClusterGroup);
    } else {
        markersToAdd.forEach(m => m.addTo(map));
    }

    // Fit map view to the filtered bounds
    if (filtered.length > 0) {
        const group = L.featureGroup(markersToAdd);
        map.fitBounds(group.getBounds().pad(0.05));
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
    lastSimulationState = state;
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
    if (mCo2SavedEl) mCo2SavedEl.textContent = `${state.metrics.co2_saved.toFixed(1)} kg`;
    if (mCo2EmittedEl) mCo2EmittedEl.textContent = `${state.metrics.co2_emitted.toFixed(1)} kg`;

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
            
            // Update custom option values so cluster icon gets correct data on refresh
            marker.options.bikes = s.bikes;
            marker.options.capacity = s.capacity;
            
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

    // If marker clustering is active, refresh the clusters to recalculate colors
    const clusterToggle = document.getElementById("cluster-toggle");
    const isClusterEnabled = clusterToggle ? clusterToggle.checked : true;
    if (currentSelectedDistrict === "ALL" && isClusterEnabled && markerClusterGroup) {
        markerClusterGroup.refreshClusters();
    }

    // Clear previous active route polylines
    Object.values(activeRouteLines).forEach(layers => {
        if (Array.isArray(layers)) {
            layers.forEach(layer => map.removeLayer(layer));
        } else if (layers) {
            map.removeLayer(layers);
        }
    });
    activeRouteLines = {};

    // 6. Update Truck markers
    // Clear previous truck markers
    truckMarkers.forEach(m => map.removeLayer(m));
    truckMarkers = [];
    truckMarkersObj = {};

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
        truckMarkersObj[t.id] = marker;

        // Fetch and draw road route for moving trucks
        const targetStation = rawStationsData.find(s => s.sno === t.target_sno);
        if (t.state !== "IDLE" && t.target_sno && targetStation) {
            const targetLatLng = { lat: targetStation.lat, lng: targetStation.lng };
            const startLatLng = [t.lat, t.lng];
            const truckId = t.id;
            
            // Check if target changed to invalidate cache
            if (activeTruckTargets[truckId] !== t.target_sno) {
                activeTruckTargets[truckId] = t.target_sno;
                delete cachedCoords[truckId];
            }
            
            const now = Date.now();
            const shouldFetch = !cachedCoords[truckId] || !lastFetchTime[truckId] || (now - lastFetchTime[truckId] > 4000);
            
            if (shouldFetch) {
                // Instantly draw straight line synchronously as placeholder to prevent flickering
                const placeholderCoords = [startLatLng, [targetLatLng.lat, targetLatLng.lng]];
                drawRouteLine(truckId, placeholderCoords, t.state, targetLatLng);

                lastFetchTime[truckId] = now;
                fetch(`https://router.project-osrm.org/route/v1/driving/${t.lng},${t.lat};${targetLatLng.lng},${targetLatLng.lat}?overview=full&geometries=geojson`)
                    .then(res => res.json())
                    .then(data => {
                        if (data.routes && data.routes.length > 0) {
                            const routeCoords = data.routes[0].geometry.coordinates.map(c => [c[1], c[0]]);
                            cachedCoords[truckId] = routeCoords;
                            drawRouteLine(truckId, routeCoords, t.state, targetLatLng);
                        } else {
                            throw new Error("No route");
                        }
                    })
                    .catch(err => {
                        const lineCoords = [startLatLng, [targetLatLng.lat, targetLatLng.lng]];
                        cachedCoords[truckId] = lineCoords;
                        drawRouteLine(truckId, lineCoords, t.state, targetLatLng);
                    });
            } else if (cachedCoords[truckId]) {
                const coords = [[t.lat, t.lng], ...cachedCoords[truckId].slice(1)];
                drawRouteLine(truckId, coords, t.state, targetLatLng);
            } else {
                drawRouteLine(truckId, [startLatLng, [targetLatLng.lat, targetLatLng.lng]], t.state, targetLatLng);
            }
        } else {
            // Reset target if truck becomes idle
            delete activeTruckTargets[t.id];
            delete cachedCoords[t.id];
        }
    });

    // 7. Update Truck Dynamic Mission Board
    const trucksBoard = document.getElementById("trucks-board");
    if (trucksBoard) {
        if (!state.trucks || state.trucks.length === 0) {
            trucksBoard.innerHTML = `<div class="truck-card-idle">等待初始化...</div>`;
        } else {
            trucksBoard.innerHTML = state.trucks.map(t => {
                let badgeText = "閒置中";
                let badgeClass = "idle";
                let destText = "無";
                
                if (t.state === "MOVING_TO_PICK") {
                    badgeText = "前往載車";
                    badgeClass = "pick";
                    const targetStation = rawStationsData.find(s => s.sno === t.target_sno);
                    destText = targetStation ? `${targetStation.name} (${t.target_sno})` : t.target_sno;
                } else if (t.state === "MOVING_TO_DROP") {
                    badgeText = "前往投放";
                    badgeClass = "drop";
                    const targetStation = rawStationsData.find(s => s.sno === t.target_sno);
                    destText = targetStation ? `${targetStation.name} (${t.target_sno})` : t.target_sno;
                }
                
                return `
                    <div class="truck-mission-card" onclick="focusOnTruck(${t.id}, ${t.lat}, ${t.lng})">
                        <div class="truck-card-header">
                            <span class="truck-card-title">🚚 調度車隊 #${t.id}</span>
                            <span class="truck-badge ${badgeClass}">${badgeText}</span>
                        </div>
                        <div class="truck-card-detail">
                            <span>車上載運: <b>${t.bikes}</b> 輛</span>
                            <span>任務量: <b>${t.action_count}</b> 輛</span>
                        </div>
                        <div class="truck-card-destination" title="${destText}">
                            目的地: <span>${destText}</span>
                        </div>
                    </div>
                `;
            }).join('');
        }
    }

    // 8. Render Alerts
    renderAlerts(state.alerts);
}

window.focusOnTruck = function(truckId, lat, lng) {
    if (!map) return;
    map.setView([lat, lng], 15);
    const marker = truckMarkersObj[truckId];
    if (marker) {
        marker.openPopup();
    }
};

function renderAlerts(alerts) {
    const board = document.getElementById("alerts-board");
    if (!board) return;
    
    if (!alerts || alerts.length === 0) {
        board.innerHTML = `<div class="alert-item system">運行良好，尚無警示事件...</div>`;
        return;
    }
    
    board.innerHTML = alerts.map(alert => `
        <div class="alert-item ${alert.type}">
            <strong>[${alert.time}] ${alert.station}</strong><br/>
            ${alert.msg}
        </div>
    `).join('');
    
    // Auto scroll to bottom
    board.scrollTop = board.scrollHeight;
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

const districtSelect = document.getElementById("district-select");
districtSelect.addEventListener("change", (e) => {
    currentSelectedDistrict = e.target.value;
    drawStationMarkers();
    if (lastSimulationState) {
        updateUI(lastSimulationState);
    }
});

// Cluster toggle listener
const clusterToggleEl = document.getElementById("cluster-toggle");
if (clusterToggleEl) {
    clusterToggleEl.addEventListener("change", () => {
        drawStationMarkers();
        if (lastSimulationState) {
            updateUI(lastSimulationState);
        }
    });
}

// Station Search implementation
const stationSearchInput = document.getElementById("station-search");
const btnClearSearch = document.getElementById("btn-clear-search");
const searchSuggestions = document.getElementById("search-suggestions");

if (stationSearchInput) {
    stationSearchInput.addEventListener("input", (e) => {
        const val = e.target.value.trim().toLowerCase();
        if (!val) {
            btnClearSearch.style.display = "none";
            searchSuggestions.style.display = "none";
            searchSuggestions.innerHTML = "";
            return;
        }

        btnClearSearch.style.display = "flex";

        // Filter stations matching name or sno
        const matches = rawStationsData.filter(s => 
            (s.name && s.name.toLowerCase().includes(val)) || 
            (s.sno && s.sno.includes(val))
        ).slice(0, 10); // Limit to top 10 results

        if (matches.length === 0) {
            searchSuggestions.innerHTML = `<div class="suggestion-item" style="cursor:default; justify-content:center; color:var(--text-secondary);">無符合的站點</div>`;
        } else {
            searchSuggestions.innerHTML = matches.map(s => `
                <div class="suggestion-item" data-sno="${s.sno}">
                    <span>${s.name}</span>
                    <span class="sub">${s.sno} (${s.area || '未知'})</span>
                </div>
            `).join('');

            // Bind click to suggestion items
            searchSuggestions.querySelectorAll(".suggestion-item").forEach(item => {
                item.addEventListener("click", () => {
                    const sno = item.getAttribute("data-sno");
                    selectAndFocusStation(sno);
                });
            });
        }

        searchSuggestions.style.display = "block";
    });

    // Close suggestions when clicking outside
    document.addEventListener("click", (e) => {
        if (!stationSearchInput.contains(e.target) && !searchSuggestions.contains(e.target)) {
            searchSuggestions.style.display = "none";
        }
    });
}

if (btnClearSearch) {
    btnClearSearch.addEventListener("click", () => {
        stationSearchInput.value = "";
        btnClearSearch.style.display = "none";
        searchSuggestions.style.display = "none";
        searchSuggestions.innerHTML = "";
        map.closePopup();
    });
}

function selectAndFocusStation(sno) {
    const marker = stationMarkers[sno];
    const sData = rawStationsData.find(s => s.sno === sno);
    if (!marker || !sData) return;

    stationSearchInput.value = sData.name;
    searchSuggestions.style.display = "none";

    const clusterToggle = document.getElementById("cluster-toggle");
    const isClusterEnabled = clusterToggle ? clusterToggle.checked : true;

    if (currentSelectedDistrict === "ALL" && isClusterEnabled && markerClusterGroup) {
        // Zoom and show layer inside Marker Cluster Group
        markerClusterGroup.zoomToShowLayer(marker, () => {
            marker.openPopup();
        });
    } else {
        // Direct map positioning
        map.setView([sData.lat, sData.lng], 16);
        marker.openPopup();
    }
}

function drawRouteLine(truckId, coords, state, targetLatLng) {
    if (activeRouteLines[truckId]) {
        // Remove all layers
        activeRouteLines[truckId].forEach(layer => map.removeLayer(layer));
    }
    
    const color = state === "MOVING_TO_PICK" ? "#f97316" : "#06b6d4";
    
    // 1. Draw bottom glow line
    const glowLine = L.polyline(coords, {
        color: color,
        weight: 7,
        opacity: 0.25
    }).addTo(map);

    // 2. Draw top dashed line
    const routeLine = L.polyline(coords, {
        color: color,
        weight: 3,
        opacity: 0.95,
        dashArray: '6, 6'
    }).addTo(map);
    
    const layers = [glowLine, routeLine];
    
    // 3. Draw destination target marker highlight
    if (targetLatLng) {
        const destHighlight = L.circleMarker([targetLatLng.lat, targetLatLng.lng], {
            radius: 8,
            color: color,
            fillColor: color,
            fillOpacity: 0.5,
            weight: 2,
            className: 'pulsing-target'
        }).addTo(map);
        
        destHighlight.bindTooltip(`🚚 車隊 #${truckId} 任務站點`, { permanent: false, direction: 'top' });
        layers.push(destHighlight);
    }
    
    // Store all layers to clear them later
    activeRouteLines[truckId] = layers;
}

// Initialize on Load
window.addEventListener("DOMContentLoaded", async () => {
    initMap();
    await fetchAndRenderStations();
});
