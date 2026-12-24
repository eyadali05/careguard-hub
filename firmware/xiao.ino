#include <ArduinoBLE.h>
#include <Wire.h>
#include <LSM6DS3.h>
#include "MAX30105.h"

#define SERVICE_UUID   "19B10000-E8F2-537E-4F6C-D104768A1214"
#define TELEMETRY_UUID "19B10001-E8F2-537E-4F6C-D104768A1214"

struct __attribute__((packed)) TelemetryPacket {
  uint8_t  hr;         // Heart rate in BPM
  uint16_t spo2_x10;   // SpO2 * 10
  int16_t  temp_x100;  // Skin temp * 100
  uint16_t acc_x100;   // Accel magnitude * 100
  uint8_t  flags;      // bit 0: fingerDetected, bit 1: fall spike
};

BLEService vitalsService(SERVICE_UUID);
BLECharacteristic telemetryChar(TELEMETRY_UUID, BLERead | BLENotify, sizeof(TelemetryPacket));

MAX30105 particleSensor;
LSM6DS3 myIMU(I2C_MODE, 0x6A);

uint8_t MAX30205_ADDR = 0x48;
const uint8_t MAX30205_REG_TEMP = 0x00;
const uint8_t MAX30205_REG_CONF = 0x01;

// Adaptive PPG heart rate detector (50 Hz effective rate)
const byte RATE_SIZE = 4;
byte rates[RATE_SIZE];
byte rateSpot = 0;
byte rateCount = 0;
unsigned long lastBeatMs = 0;
int beatAvg = 0;

bool ppgInitialized = false;
float dcIR = 0.0f;
float dcRed = 0.0f;
float acFilt = 0.0f;
float prevAc = 0.0f;
float prevPrevAc = 0.0f;
float acEnv = 0.0f;
int noFingerCount = 0;

// SpO2 & diagnostics
double sumRedRMS = 0.0, sumIRRMS = 0.0;
int spo2Samples = 0;
float spo2Est = 0.0f;
uint32_t lastIrValue = 0;
uint32_t lastRedValue = 0;
uint32_t irMinWin = 0xFFFFFFFF, irMaxWin = 0;
bool fingerDetected = false;

// IMU tracking
float peakAccG = 1.0f;
bool fallSpike = false;

bool max30102_ok = false;
bool max30205_ok = false;
bool imu_ok      = false;

unsigned long lastSendTime = 0;
const unsigned long SEND_INTERVAL_MS = 1000;

bool initMAX30205() {
  Wire.beginTransmission(MAX30205_ADDR);
  Wire.write(MAX30205_REG_CONF);
  Wire.write(0x00);
  return (Wire.endTransmission() == 0);
}

float readMAX30205Temp() {
  Wire.beginTransmission(MAX30205_ADDR);
  Wire.write(MAX30205_REG_TEMP);
  if (Wire.endTransmission(false) != 0) return -99.9f;
  Wire.requestFrom(MAX30205_ADDR, (uint8_t)2);
  if (Wire.available() < 2) return -99.9f;
  uint8_t msb = Wire.read();
  uint8_t lsb = Wire.read();
  int16_t raw = (int16_t)(((msb << 8) | lsb) & 0x3FFF);
  return raw * 0.00390625f;
}

void resetPPG() {
  fingerDetected = false;
  ppgInitialized = false;
  beatAvg = 0;
  rateCount = 0;
  rateSpot = 0;
  spo2Est = 0.0f;
  spo2Samples = 0;
  sumRedRMS = 0.0;
  sumIRRMS = 0.0;
  acFilt = 0.0f;
  prevAc = 0.0f;
  prevPrevAc = 0.0f;
  acEnv = 0.0f;
}

void setup() {
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && (millis() - t0 < 3000)) { delay(10); }

  Wire.begin();
  Wire.setClock(100000);

  // 200 sps / avg 4 = 50 Hz effective rate; adcRange 16384 prevents saturation
  if (particleSensor.begin(Wire, I2C_SPEED_STANDARD)) {
    max30102_ok = true;
    particleSensor.setup(0x1F, 4, 2, 200, 411, 16384);
    particleSensor.setPulseAmplitudeRed(0x1F);
    particleSensor.setPulseAmplitudeIR(0x1F);
    particleSensor.setPulseAmplitudeGreen(0);
  }

  max30205_ok = initMAX30205();
  imu_ok = (myIMU.begin() == 0);

  if (!BLE.begin()) {
    Serial.println("{\"error\":\"BLE init failed\"}");
    while (1);
  }

  BLE.setLocalName("SmartBand-XIAO");
  BLE.setDeviceName("SmartBand-XIAO");
  BLE.setAdvertisedService(vitalsService);
  vitalsService.addCharacteristic(telemetryChar);
  BLE.addService(vitalsService);

  TelemetryPacket emptyPkt = {0, 0, 0, 100, 0};
  telemetryChar.writeValue((const uint8_t*)&emptyPkt, sizeof(emptyPkt));
  BLE.advertise();

  Serial.print("{\"status\":\"ble_ready\",\"max30102\":");
  Serial.print(max30102_ok ? "true" : "false");
  Serial.print(",\"max30205\":");
  Serial.print(max30205_ok ? "true" : "false");
  Serial.print(",\"imu\":");
  Serial.print(imu_ok ? "true" : "false");
  Serial.println("}");
}

void loop() {
  BLE.poll();

  if (max30102_ok) {
    particleSensor.check();

    while (particleSensor.available()) {
      uint32_t redValue = particleSensor.getFIFORed();
      uint32_t irValue  = particleSensor.getFIFOIR();
      particleSensor.nextSample();

      lastRedValue = redValue;
      lastIrValue  = irValue;

      if (irValue < irMinWin) irMinWin = irValue;
      if (irValue > irMaxWin) irMaxWin = irValue;

      // Use 25000 threshold since adcRange=16384 produces lower raw counts
      if (irValue > 25000) {
        noFingerCount = 0;
        fingerDetected = true;

        if (!ppgInitialized) {
          dcIR = (float)irValue;
          dcRed = (float)redValue;
          acFilt = prevAc = prevPrevAc = 0.0f;
          acEnv = 0.0f;
          lastBeatMs = millis();
          ppgInitialized = true;
        } else {
          // High-pass (DC removal) + light low-pass smoothing
          dcIR  = 0.95f * dcIR  + 0.05f * (float)irValue;
          dcRed = 0.95f * dcRed + 0.05f * (float)redValue;
          float acIR  = (float)irValue  - dcIR;
          float acRed = (float)redValue - dcRed;

          prevPrevAc = prevAc;
          prevAc = acFilt;
          acFilt = 0.60f * acFilt + 0.40f * acIR;

          // Self-scaling envelope & local-peak beat detection
          acEnv = 0.98f * acEnv + 0.02f * fabsf(acFilt);
          float thresh = (acEnv * 0.85f > 15.0f) ? (acEnv * 0.85f) : 15.0f;

          if (prevAc > prevPrevAc && prevAc >= acFilt && prevAc > thresh) {
            unsigned long nowMs = millis();
            unsigned long delta = nowMs - lastBeatMs;
            if (delta > 350) { // Refractory period (max ~171 BPM, ignores dicrotic notch)
              lastBeatMs = nowMs;
              if (delta < 1500) { // Min 40 BPM
                float bpm = 60000.0f / (float)delta;
                rates[rateSpot++] = (byte)bpm;
                rateSpot %= RATE_SIZE;
                if (rateCount < RATE_SIZE) rateCount++;
                int total = 0;
                for (byte x = 0; x < rateCount; x++) total += rates[x];
                beatAvg = total / rateCount;
              }
            }
          }

          // SpO2 AC/DC ratio over 2-second window (100 samples @ 50 Hz)
          sumRedRMS += (double)acRed * (double)acRed;
          sumIRRMS  += (double)acIR  * (double)acIR;
          spo2Samples++;

          if (spo2Samples >= 100) {
            if (dcRed > 0 && dcIR > 0 && sumIRRMS > 0) {
              double r = (sqrt(sumRedRMS / spo2Samples) / dcRed) /
                         (sqrt(sumIRRMS / spo2Samples) / dcIR);
              float calcSpO2 = -45.060f * (float)(r * r) + 30.354f * (float)r + 94.845f;
              calcSpO2 = constrain(calcSpO2, 70.0f, 100.0f);
              spo2Est = (spo2Est == 0.0f) ? calcSpO2 : (spo2Est * 0.7f + calcSpO2 * 0.3f);
            }
            sumRedRMS = 0.0;
            sumIRRMS  = 0.0;
            spo2Samples = 0;
          }
        }
      } else {
        // Require 15 consecutive low samples (~300ms) before resetting
        noFingerCount++;
        if (noFingerCount >= 15) resetPPG();
      }
    }
  }

  if (imu_ok) {
    float ax = myIMU.readFloatAccelX();
    float ay = myIMU.readFloatAccelY();
    float az = myIMU.readFloatAccelZ();
    float mag = sqrt(ax * ax + ay * ay + az * az);
    if (mag > peakAccG) peakAccG = mag;
    if (mag > 2.5f) fallSpike = true;
  }

  if (millis() - lastSendTime >= SEND_INTERVAL_MS) {
    lastSendTime = millis();
    float tempC = max30205_ok ? readMAX30205Temp() : -99.9f;
    uint32_t acPP = (irMaxWin >= irMinWin) ? (irMaxWin - irMinWin) : 0;

    TelemetryPacket pkt;
    pkt.hr        = (uint8_t)constrain(beatAvg, 0, 255);
    pkt.spo2_x10  = (uint16_t)constrain((int)(spo2Est * 10.0f), 0, 1000);
    pkt.temp_x100 = (int16_t)(tempC * 100.0f);
    pkt.acc_x100  = (uint16_t)constrain((int)(peakAccG * 100.0f), 0, 1600);
    pkt.flags     = (fingerDetected ? 1 : 0) | (fallSpike ? 2 : 0);

    telemetryChar.writeValue((const uint8_t*)&pkt, sizeof(pkt));

    Serial.print("{\"hr\":");       Serial.print(pkt.hr);
    Serial.print(",\"spo2\":");     Serial.print(spo2Est, 1);
    Serial.print(",\"temp_c\":");   Serial.print(tempC, 2);
    Serial.print(",\"acc_g\":");    Serial.print(peakAccG, 2);
    Serial.print(",\"ir\":");       Serial.print(lastIrValue);
    Serial.print(",\"red\":");      Serial.print(lastRedValue);
    Serial.print(",\"ac_pp\":");    Serial.print(acPP);
    Serial.print(",\"finger\":");   Serial.print(fingerDetected ? "true" : "false");
    Serial.print(",\"ble_conn\":"); Serial.print(BLE.connected() ? "true" : "false");
    Serial.println("}");

    irMinWin = 0xFFFFFFFF;
    irMaxWin = 0;
    peakAccG = 0.0f;
    fallSpike = false;
  }
}
