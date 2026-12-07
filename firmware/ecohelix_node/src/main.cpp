// EcoHelix 感測節點（重寫版）
// 功能：雙軸太陽能追日、量測風機與太陽能電壓電流、環境感測、定時上傳到後端 /api/v1/ingest
// 說明見 ../README.md
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <Wire.h>
#include <time.h>
#include <ESP32Servo.h>
#include <Adafruit_INA219.h>
#include <Adafruit_BME280.h>
#include <ArduinoJson.h>

#include "config.h"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "請先把 src/secrets.example.h 複製成 src/secrets.h 並填入 Wi-Fi 與 API 設定"
#endif

// ---------------- 感測器 ----------------
Adafruit_INA219 inaWind(INA219_WIND_ADDR);
Adafruit_INA219 inaSolar(INA219_SOLAR_ADDR);
Adafruit_BME280 bme;
bool hasInaWind = false, hasInaSolar = false, hasBme = false;

// 脈衝計數（中斷裡只加數字）
volatile uint32_t anemometerPulses = 0;
volatile uint32_t rotorPulses = 0;
void IRAM_ATTR onAnemometer() { anemometerPulses++; }
void IRAM_ATTR onRotor() { rotorPulses++; }
uint32_t lastSampleMs = 0;  // 上一次結算脈衝的時間

// ---------------- 追日 ----------------
Servo servoAz, servoEl;
int azAngle = AZ_PARK, elAngle = EL_PARK;
bool parked = false;

int readLdr(int pin) {
  // 取 4 次平均，降低雜訊
  uint32_t sum = 0;
  for (int i = 0; i < 4; i++) sum += analogRead(pin);
  return sum / 4;
}

void trackSun() {
  int tl = readLdr(PIN_LDR_TOP_LEFT);
  int tr = readLdr(PIN_LDR_TOP_RIGHT);
  int bl = readLdr(PIN_LDR_BOTTOM_LEFT);
  int br = readLdr(PIN_LDR_BOTTOM_RIGHT);
  int avg = (tl + tr + bl + br) / 4;

  if (avg < DARK_THRESHOLD) {
    // 天黑：回到停放位置，等天亮
    if (!parked) {
      azAngle = AZ_PARK;
      elAngle = EL_PARK;
      servoAz.write(azAngle);
      servoEl.write(elAngle);
      parked = true;
      Serial.println("[追日] 光線不足，回到停放位置");
    }
    return;
  }
  parked = false;

  int diffHorizontal = (tl + bl) - (tr + br);  // 左邊比較亮 → 往左轉
  int diffVertical = (tl + tr) - (bl + br);    // 上面比較亮 → 往上抬

  if (abs(diffHorizontal) > TRACK_DEADBAND * 2) {
    azAngle += (diffHorizontal > 0) ? -TRACK_STEP : TRACK_STEP;
    azAngle = constrain(azAngle, AZ_MIN, AZ_MAX);
    servoAz.write(azAngle);
  }
  if (abs(diffVertical) > TRACK_DEADBAND * 2) {
    elAngle += (diffVertical > 0) ? TRACK_STEP : -TRACK_STEP;
    elAngle = constrain(elAngle, EL_MIN, EL_MAX);
    servoEl.write(elAngle);
  }
}

// ---------------- 網路 ----------------
void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.printf("[Wi-Fi] 連線到 %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
    delay(500);
    Serial.print(".");
    trackSun();  // 連線中也繼續追日
  }
  Serial.println(WiFi.status() == WL_CONNECTED ? " 成功" : " 失敗，稍後重試");
}

bool timeReady() {
  return time(nullptr) > 1700000000;  // NTP 對時完成才有正確時間
}

uint64_t nowMs() {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (uint64_t)tv.tv_sec * 1000ULL + tv.tv_usec / 1000;
}

void uploadReading() {
  if (WiFi.status() != WL_CONNECTED || !timeReady()) return;

  // 取出這段時間的脈衝數並歸零
  uint32_t elapsedMs = millis() - lastSampleMs;
  lastSampleMs = millis();
  noInterrupts();
  uint32_t windPulses = anemometerPulses;
  uint32_t rotor = rotorPulses;
  anemometerPulses = 0;
  rotorPulses = 0;
  interrupts();
  float seconds = elapsedMs / 1000.0f;

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["ts"] = nowMs();

  if (hasInaWind) {
    float v = inaWind.getBusVoltage_V() + inaWind.getShuntVoltage_mV() / 1000.0f;
    float a = inaWind.getCurrent_mA() / 1000.0f;
    // 後端用 voltage_v × current_a 算功率，這裡放風機的值
    doc["voltage_v"] = v;
    doc["current_a"] = a;
    doc["wind_voltage_v"] = v;
  }
  if (hasInaSolar) {
    doc["solar_voltage_v"] = inaSolar.getBusVoltage_V() + inaSolar.getShuntVoltage_mV() / 1000.0f;
  }
  if (hasBme) {
    doc["temp_c"] = bme.readTemperature();
    doc["humidity_pct"] = bme.readHumidity();
    doc["pressure_hpa"] = bme.readPressure() / 100.0f;
  }
  if (seconds > 0) {
    doc["wind_mps"] = windPulses / seconds * ANEMOMETER_MPS_PER_HZ;
    doc["rpm"] = (int)(rotor / seconds * 60.0f / ROTOR_PULSES_PER_REV);
  }

  String body;
  serializeJson(doc, body);

  WiFiClientSecure client;
#ifdef ROOT_CA
  client.setCACert(ROOT_CA);  // 在 secrets.h 定義 ROOT_CA 就會驗證伺服器憑證
#else
  client.setInsecure();       // 沒給根憑證時不驗證（實驗用；正式部署建議定義 ROOT_CA）
#endif
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(client, API_URL)) {
    Serial.println("[上傳] 網址設定錯誤");
    return;
  }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("x-api-key", API_KEY);
  int code = http.POST(body);
  Serial.printf("[上傳] HTTP %d %s\n", code, code == 201 ? "成功" : http.getString().c_str());
  http.end();
}

// ---------------- 主程式 ----------------
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\nEcoHelix 感測節點啟動");

  Wire.begin(21, 22);
  hasInaWind = inaWind.begin();
  hasInaSolar = inaSolar.begin();
  hasBme = bme.begin(BME280_ADDR);
  Serial.printf("INA219 風機:%s 太陽能:%s  BME280:%s\n",
                hasInaWind ? "OK" : "沒偵測到", hasInaSolar ? "OK" : "沒偵測到", hasBme ? "OK" : "沒偵測到");

  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);  // 讀 0–3.3V

  pinMode(PIN_ANEMOMETER, INPUT_PULLUP);
  pinMode(PIN_ROTOR_HALL, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_ANEMOMETER), onAnemometer, FALLING);
  attachInterrupt(digitalPinToInterrupt(PIN_ROTOR_HALL), onRotor, FALLING);
  lastSampleMs = millis();

  servoAz.setPeriodHertz(50);
  servoEl.setPeriodHertz(50);
  servoAz.attach(PIN_SERVO_AZIMUTH, 500, 2400);
  servoEl.attach(PIN_SERVO_ELEVATION, 500, 2400);
  servoAz.write(azAngle);
  servoEl.write(elAngle);

  connectWiFi();
  configTime(8 * 3600, 0, "pool.ntp.org", "time.google.com");  // 台灣時區；上傳的 ts 一律是 UTC 毫秒
}

void loop() {
  static uint32_t lastTrack = 0, lastUpload = 0, lastWifiCheck = 0;
  uint32_t now = millis();

  if (now - lastTrack >= TRACK_INTERVAL_MS) {
    lastTrack = now;
    trackSun();
  }
  if (now - lastWifiCheck >= 30000) {
    lastWifiCheck = now;
    connectWiFi();
  }
  if (now - lastUpload >= UPLOAD_INTERVAL_MS) {
    lastUpload = now;
    uploadReading();
  }
}
