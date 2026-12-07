// 接腳與參數：照實際接線改這裡就好
#pragma once

// ---- 追日：4 顆光敏電阻（分壓接 ADC1，Wi-Fi 開著時 ADC2 不能用）----
#define PIN_LDR_TOP_LEFT     32
#define PIN_LDR_TOP_RIGHT    33
#define PIN_LDR_BOTTOM_LEFT  34
#define PIN_LDR_BOTTOM_RIGHT 35

// ---- 追日：兩顆伺服馬達（水平方位、仰角）----
#define PIN_SERVO_AZIMUTH    18
#define PIN_SERVO_ELEVATION  19
#define AZ_MIN 10
#define AZ_MAX 170
#define EL_MIN 15
#define EL_MAX 165
#define AZ_PARK 90      // 天黑回到的位置（朝東請自行調整）
#define EL_PARK 45

#define TRACK_INTERVAL_MS 200   // 多久調整一次
#define TRACK_DEADBAND     60   // 左右／上下亮度差小於這個不動（ADC 0–4095）
#define TRACK_STEP          1   // 每次轉幾度
#define DARK_THRESHOLD    300   // 四顆平均低於這個視為天黑，停止追日

// ---- 電壓電流：兩顆 INA219（I2C：SDA 21、SCL 22）----
#define INA219_WIND_ADDR  0x40  // 風機
#define INA219_SOLAR_ADDR 0x41  // 太陽能板（A0 接 VCC）

// ---- 環境：BME280（溫度、濕度、氣壓，同一條 I2C）----
#define BME280_ADDR 0x76

// ---- 風速計、風機轉速（脈衝輸入）----
#define PIN_ANEMOMETER 27
#define ANEMOMETER_MPS_PER_HZ 0.667f   // 常見杯式風速計：每秒 1 個脈衝 ≈ 0.667 m/s
#define PIN_ROTOR_HALL 26
#define ROTOR_PULSES_PER_REV 1

// ---- 上傳 ----
#define UPLOAD_INTERVAL_MS 5000
#define HTTP_TIMEOUT_MS    8000
