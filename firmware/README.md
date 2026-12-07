# EcoHelix 感測節點韌體（重寫版）

> ⚠ 這是 2026-12 依照原系統功能**重新撰寫**的版本，不是展場當時實際燒錄的程式（原始程式待找回）。
> 接腳與感測器型號依常見做法設定，實際接線請改 `ecohelix_node/src/config.h`。

## 做什麼
1. **雙軸追日**：4 顆光敏電阻比較左右、上下亮度，兩顆伺服馬達調整太陽能板方位與仰角；天黑自動回停放位置。
2. **量測**：兩顆 INA219 量風機與太陽能板的電壓電流，BME280 量溫度、濕度、氣壓，風速計與霍爾感測器算風速與轉速。
3. **上傳**：每 5 秒以 HTTPS POST 到後端 `/api/v1/ingest`（帶 `x-api-key`），時間戳用 NTP 對時後的 UTC 毫秒。

```mermaid
flowchart LR
  LDR[4 顆光敏電阻] --> ESP[ESP32]
  ESP --> SV[伺服馬達 ×2<br/>方位・仰角]
  INA[INA219 ×2<br/>風機・太陽能] -- I2C --> ESP
  BME[BME280] -- I2C --> ESP
  ANE[風速計・轉速] -- 中斷 --> ESP
  ESP -- "HTTPS JSON" --> API["/api/v1/ingest"]
```

## 接線（預設，可在 config.h 改）
| 元件 | ESP32 腳位 |
|---|---|
| 光敏電阻 左上／右上／左下／右下 | 32／33／34／35（ADC1） |
| 伺服馬達 方位／仰角 | 18／19 |
| I2C（INA219 ×2、BME280） | SDA 21、SCL 22；INA219 位址 0x40（風機）、0x41（太陽能）；BME280 0x76 |
| 風速計 | 27 |
| 風機轉速霍爾感測器 | 26 |

## 編譯與燒錄（PlatformIO）
```bash
cd firmware/ecohelix_node
cp src/secrets.example.h src/secrets.h   # 填 Wi-Fi、API_URL、API_KEY、DEVICE_ID
pio run -t upload
pio device monitor                       # 115200，會印出感測器狀態與上傳結果
```
用 Arduino IDE 也可以：把 `src/` 裡的檔案放進同名資料夾、`main.cpp` 改名成 `ecohelix_node.ino`，並安裝 platformio.ini 列的四個函式庫。

## 調整
- 追日太敏感或抖動：調大 `TRACK_DEADBAND`；轉太慢：調大 `TRACK_STEP` 或縮短 `TRACK_INTERVAL_MS`
- 風速計換型號：改 `ANEMOMETER_MPS_PER_HZ`
- 正式部署建議在 `secrets.h` 定義 `ROOT_CA`（伺服器根憑證），開啟 HTTPS 憑證驗證
