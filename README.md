# EcoHelix 風光互補發電監控系統（智慧農業）｜Wind–Solar Hybrid IoT Monitor

為智慧農業場域設計的風光互補發電監控系統。ESP32 量測風力發電機與太陽能板的電壓、電流，以及轉速、風速、溫溼度、氣壓，透過 HTTPS 上傳雲端；後端以 Server-Sent Events 即時推播到網頁儀表板，手機、電腦都能看到即時發電功率與歷史曲線，裝置斷線會自動標示離線。

An IoT monitoring system for a wind–solar hybrid power setup on a smart-farming site. ESP32 nodes measure generator/solar voltage and current plus RPM, wind speed, temperature, humidity and pressure, upload over HTTPS, and a Flask backend streams live readings to a React dashboard via Server-Sent Events.

![儀表板（電腦版） Dashboard](docs/images/dashboard-desktop.png)

<p align="center"><img src="docs/images/dashboard-mobile.png" width="280" alt="儀表板（手機版） Mobile dashboard"></p>

> 截圖為本機以 24 小時模擬資料執行的畫面。Screenshots show the app running locally with 24 h of simulated data.

### 實體裝置 Hardware

<p align="center">
  <img src="docs/images/device-exhibit.jpg" height="420" alt="EcoHelix 展場">
  <img src="docs/images/device-overview.jpg" height="420" alt="EcoHelix 實體">
</p>

EcoHelix 實體：螺旋形垂直軸風機（低風速可啟動、不受風向影響）加上太陽能板，供電給感測與無線模組；監控資料由本 repo 的後端與儀表板處理。
EcoHelix prototype: a helical vertical-axis wind turbine plus a solar panel powering low-energy sensors and wireless modules; this repo is its cloud backend and dashboard.

**分工 Credits**：外觀與結構由朝陽科大工業設計系團隊設計；整套智慧農業資訊系統（太陽能追日控制、感測與上傳、雲端後端、儀表板）由 [@changyen26](https://github.com/changyen26) 開發。
The product and structural design is by an industrial design student team at CYUT; the smart-farming information system (solar tracking control, sensing and upload, cloud backend, dashboard) was built by [@changyen26](https://github.com/changyen26).

## 架構 Architecture

```mermaid
flowchart LR
  subgraph Field[田間 Field]
    W[風力發電機<br/>Wind turbine] --> E[ESP32]
    S[太陽能板<br/>Solar panel] --> E
    N[溫溼度・氣壓・風速<br/>Env sensors] --> E
  end
  E -- "HTTPS POST /api/v1/ingest<br/>x-api-key" --> B[Flask REST API]
  B --> D[(SQLite / PostgreSQL)]
  B -- "Server-Sent Events" --> F[React + TypeScript<br/>儀表板 Dashboard]
  F -- "REST: devices / latest / history" --> B
```

## 功能 Features

- **即時監控**：SSE 由伺服器主動推送，前端不必輪詢；連線每 15 秒送 keepalive
- **功率計算**：後端自動算 P = V × I，並分別記錄風機電壓與太陽能電壓
- **歷史曲線**：5 分鐘／1 小時／24 小時區間切換
- **多裝置**：以 `device_id` 分流，超過 5 分鐘沒資料自動標示離線
- **資料模擬器**：`simulator.py` 沒有硬體也能測整條流程
- **手機版排版**：儀表板支援手機、平板、電腦

## 技術 Tech Stack

| 層 | 技術 |
|---|---|
| 裝置 Device | ESP32、INA219、BME280、光敏電阻＋伺服馬達雙軸追日（[firmware/](firmware/README.md)，重寫版） |
| 後端 Backend | Python 3.11、Flask 3、Flask-SQLAlchemy、gunicorn＋gevent（SSE 長連線） |
| 資料庫 DB | SQLite（預設）／PostgreSQL |
| 前端 Frontend | React 18、TypeScript、Vite、Recharts |
| 部署 Deploy | Docker（前端 nginx 映像）、gunicorn |
| 測試 Test | pytest（上傳、金鑰驗證、輸入檢查、查詢、開發端點） |

## 安全設計 Security

- 上傳端點需要 `x-api-key`，用固定時間比對；**沒設定 `API_KEY` 時拒收所有上傳**（不使用預設金鑰）
- 輸入檢查：JSON 格式、`device_id` 長度、時間戳、數值型別，查詢欄位用白名單、單次最多 5,000 筆
- 開發用端點（產生模擬資料、清空資料）預設關閉，需設 `ENABLE_DEV_ENDPOINTS=1` **且**帶金鑰才可用
- 伺服器錯誤只回通用訊息，細節寫進日誌

## 韌體 Firmware

`firmware/ecohelix_node/`：ESP32 雙軸太陽能追日、量測風機與太陽能電壓電流、環境感測、每 5 秒上傳（PlatformIO）。
**這是 2026-12 依原系統功能重新撰寫的版本，不是展場當時燒錄的原始程式**，說明見 [firmware/README.md](firmware/README.md)。

## 本機執行 Quick Start

```bash
# 後端 Backend
cd backend
pip install -r requirements-dev.txt
API_KEY=change-me python app.py            # http://localhost:5000

# 前端 Frontend
cd frontend
npm install && npm run dev                 # http://localhost:5173

# 模擬裝置 Simulator（另開終端機）
API_KEY=change-me python simulator.py

# 測試 Tests
cd backend && python -m pytest -q
```

## 環境變數 Environment

| 變數 | 說明 | 必填 |
|---|---|---|
| `API_KEY` | 裝置上傳用金鑰；沒設就拒收上傳 | 是 |
| `DATABASE_URL` | 空白＝SQLite；或 PostgreSQL 連線字串 | 否 |
| `CORS_ORIGINS` | 允許的前端網域，逗號分隔；預設 `*`（只讀資料） | 否 |
| `OFFLINE_THRESHOLD_SECONDS` | 幾秒沒資料算離線，預設 300 | 否 |
| `ENABLE_DEV_ENDPOINTS` | 設 `1` 才開模擬／清空端點，正式環境不要開 | 否 |
| `VITE_API_BASE_URL` | 前端呼叫的後端網址（建置時設定） | 否 |

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/api/v1/ingest` | 裝置上傳資料（需 `x-api-key`） |
| GET | `/api/v1/stream?device_id=` | SSE 即時資料 |
| GET | `/api/v1/devices` | 裝置清單與上線狀態 |
| GET | `/api/v1/latest?device_id=` | 某裝置最新一筆 |
| GET | `/api/v1/history?device_id=&from=&to=&metric=&limit=` | 歷史資料（時間為毫秒） |
| GET | `/api/v1/health` | 健康檢查 |

上傳範例 Ingest example：

```json
{
  "device_id": "esp32-001",
  "ts": 1730000000000,
  "voltage_v": 12.34, "current_a": 1.23, "rpm": 3450,
  "pressure_hpa": 1013.25, "temp_c": 25.6, "humidity_pct": 55.2, "wind_mps": 3.4,
  "wind_voltage_v": 5.1, "solar_voltage_v": 18.2
}
```

## 其他文件

`SIMULATOR_GUIDE.md`（模擬器）、`TESTING.md`／`LOCAL_TESTING.md`（測試）、`MOBILE_GUIDE.md`（手機版）、`POWER_MONITOR_GUIDE.md`（介面）
