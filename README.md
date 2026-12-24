# CareGuard — IoT Home-Care Telemetry Hub & Smart Band

**CareGuard** is a local-first home-care monitoring prototype built around a wearable **Smart Band** (Seeed XIAO nRF52840 Sense) and a **Raspberry Pi Hub** hosting a real-time scientific web dashboard. It continuously tracks heart rate, blood oxygen ($\text{SpO}_2$), skin temperature, and motion/fall events over **Bluetooth Low Energy (BLE)**, and includes modular integration slots for an **Arduino-controlled Smart Pill Dispenser** and an upcoming local AI virtual nurse (**Nurse Shifa**).

> **Team Handoff Note:** The Raspberry Pi SD card and the XIAO nRF52840 breadboard circuit already have working firmware and software installed. However, the Pi is currently configured for a home Wi-Fi network—start at **[Quick Start: Switching the Existing Pi to Your Hotspot](#quick-start-switching-the-existing-pi-to-your-hotspot)** before trying to SSH in.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Band["Smart Band (Already Flashed)"]
        S1["MAX30102<br/>HR & SpO2 (0x57)"]
        S2["CJMCU-30205<br/>Skin Temp (0x48)"]
        S3["Onboard LSM6DS3<br/>6-Axis IMU"]
        MCU["Seeed XIAO<br/>nRF52840 Sense"]
        S1 & S2 -->|I2C D4/D5| MCU
        S3 -->|Internal I2C| MCU
    end

    subgraph Pi["Raspberry Pi Hub"]
        BLE["ble_worker.py<br/>(Bleak BLE Daemon)"]
        DB[("careguard.db<br/>SQLite WAL")]
        UI["app.py<br/>(Streamlit Dashboard :8501)"]
        ARD["Arduino Pill Dispenser<br/>(USB Serial — Team Slot)"]
        LLM["Nurse Shifa AI<br/>(Ollama Qwen 2.5 0.5B — Planned)"]

        BLE -->|"1 Hz writes +<br/>clinical risk alerts"| DB
        DB <-->|"Live charts, trends<br/>& BLE scan commands"| UI
        ARD -.->|"db.log_pill_event()"| DB
        DB -.->|"Telemetry + Patient Context"| LLM
        LLM -.-> UI
    end

    MCU -->|"BLE 5.0 Notify (8-byte struct)<br/>SmartBand-XIAO"| BLE
    UI -->|"Local Wi-Fi / Hotspot<br/>http://<PI_IP>:8501"| Client["Phone / Laptop Browser"]
```

### How the Pieces Work Together
1. **Wearable Acquisition (`firmware/xiao.ino`):** Samples the MAX30102 (50 Hz effective PPG rate), CJMCU-30205 skin temperature sensor, and internal 6-axis IMU. Every 1 second, it packs the readings into an **8-byte binary BLE payload** (format `<BHhHB`) to avoid the 20-byte default BLE MTU truncation limit and broadcasts it under the device name **`SmartBand-XIAO`**.
2. **Background Ingestion (`careguard_hub/ble_worker.py`):** Runs independently from the web UI (so Streamlit page reloads never drop the Bluetooth link). It scans for `SmartBand-XIAO`, subscribes to BLE notifications, unpacks the binary struct, and stores readings into SQLite.
3. **Shared State & Clinical Engine (`careguard_hub/db.py`):** Manages `careguard.db` in SQLite WAL mode so the BLE daemon and web app can read/write concurrently without locking. It evaluates deterministic clinical thresholds (early warning risk score, tachycardia/bradycardia, low $\text{SpO}_2$, elevated skin temp, high-G fall spikes) and computes damped EWMA short-term trend projections with 95% confidence bands.
4. **Web Dashboard (`careguard_hub/app.py`):** A multi-page Streamlit interface accessible from any browser on the same Wi-Fi/hotspot. Includes a phone-style patient onboarding wizard, live 2-second auto-refreshing Plotly telemetry, BLE scanner/pairing controls, historical analytics with exportable HTML/PDF doctor reports, and pre-wired slots for the Pill Dispenser and Nurse Shifa.

---

## Repository Structure

```text
idp/
├── careguard_hub/
│   ├── app.py          # Streamlit multipage web UI (onboarding, telemetry, analytics, BLE, slots)
│   ├── ble_worker.py   # Async Bleak background daemon that connects to SmartBand-XIAO & logs data
│   ├── db.py           # SQLite schema, clinical risk rules, short-term forecaster & dispenser API
│   └── run.sh          # Launcher script that starts ble_worker.py and Streamlit together
├── firmware/
│   └── xiao.ino        # Arduino sketch for Seeed XIAO nRF52840 Sense (already flashed on board)
```

### File Breakdown

| File | Role | Key Details |
| :--- | :--- | :--- |
| `firmware/xiao.ino` | Smart band firmware | Uses `ArduinoBLE`, `Seeed Arduino LSM6DS3`, and `SparkFun MAX3010x`. Applies a `& 0x3FFF` bitmask to fix the CJMCU-30205 `-64°C` offset quirk and uses an adaptive PPG peak detector. Prints debug JSON at `115200` baud over USB while streaming BLE. |
| `careguard_hub/db.py` | Database & analytics core | Creates `careguard.db` automatically on first run (`patients`, `telemetry`, `alerts`, `ble_state`, `pill_slots`, `pill_logs`). Exposes `log_pill_event()` for the Arduino dispenser team. |
| `careguard_hub/ble_worker.py` | Bluetooth ingestion worker | Listens for UI scan/disconnect commands via `ble_state` in SQLite. Connects to Service `19B10000-E8F2-537E-4F6C-D104768A1214` / Characteristic `19B10001-E8F2-537E-4F6C-D104768A1214`. |
| `careguard_hub/app.py` | Clinical web interface | Serves on `0.0.0.0:8501`. Uses `@st.fragment(run_every=2)` for smooth live updates without full-page flicker. |
| `careguard_hub/run.sh` | Process launcher | Activates `venv`, launches `ble_worker.py` in the background (with an `EXIT` trap so `Ctrl+C` kills both processes cleanly), and runs Streamlit. |
| `data.md` | Notes & reference data | Supplementary project notes and metadata. |

---

## Hardware Wiring Reference (Breadboard)

If any jumper wire comes loose during transport, reconnect using this exact pinout. Both external I2C sensors share `D4`/`D5` in parallel without address conflicts (`0x57` vs `0x48`).

> **Voltage Warning:** The **CJMCU-30205** maxes out at **3.6V**. Power both sensors strictly from **`3V3`**, never `5V`.

| XIAO nRF52840 Sense | MH-ET LIVE (MAX30102) | CJMCU-30205 (MAX30205) | Notes |
| :--- | :--- | :--- | :--- |
| **`3V3`** | `VIN` | `VCC` | Shared 3.3V power rail |
| **`GND`** | `GND` | `GND`, `A0`, `A1`, `A2` | Tie `A0–A2` to `GND` to lock I2C address `0x48` |
| **`D4` (SDA)** | `SDA` | `SDA` | Shared external I2C Data |
| **`D5` (SCL)** | `SCL` | `SCL` | Shared external I2C Clock |

> **Hardware Tip:** The XIAO nRF52840 has **no power-on LED** when plugged into USB without a battery—an unlit board is normal. For heart rate/$\text{SpO}_2$ testing, rest a fingertip **lightly** over the MAX30102 LEDs (pressing hard restricts capillary blood flow and flattens the pulse wave).

---

## Quick Start: Switching the Existing Pi to Your Hotspot

### 1. Flash Raspberry Pi OS & Configure Hotspot Wi-Fi
1. Install **Raspberry Pi Imager v2.0.6 or newer** *(older v1.8.x versions fail to write `cloud-init` settings on Raspberry Pi OS Trixie)*.
2. Select your Raspberry Pi model, **Raspberry Pi OS Lite (64-bit)**, and your microSD card.
3. Click **Edit Settings** and configure:
   * **Hostname:** `raspberrypi`
   * **Username & Password:** e.g., `idp` and your chosen password
   * **Wireless LAN:** Your **2.4 GHz** phone hotspot SSID & password *(avoid campus/guest Wi-Fi with captive portals; on iPhone enable **Maximize Compatibility**)*
   * **Country:** `MY` | **Timezone:** `Asia/Kuala_Lumpur`
   * **Services:** Enable **SSH** with password authentication
4. Click **Save** → click **Yes** to apply OS customisation → write and verify the card.

> **Fallback (if Imager leaves `bootfs/network-config` commented out):** Before first boot, manually edit `network-config` and `user-data` on the `bootfs` partition with your 2.4 GHz SSID, password, and a password hash generated via `openssl passwd -6`, plus an empty `ssh` file in `bootfs`.

### 2. Boot & Connect via SSH
1. Insert the SD card into the unplugged Pi, connect a **5V/3A** power supply, and wait **1–2 minutes** for first-boot setup (the green ACT LED flickers heavily during boot, then settles).
2. Connect your laptop to the **same hotspot**, then find the Pi:
   ```bash
   ping -c 3 raspberrypi.local

   # Or check your phone hotspot's connected devices list / scan subnet:
   sudo nmap -sn 192.168.0.0/24   # Adjust subnet to match your hotspot (e.g., 172.20.10.0/24 or 192.168.43.0/24)
   ```
3. SSH into the Pi:
   ```bash
   ssh idp@raspberrypi.local
   # Or use the IP directly: ssh idp@<PI_IP>
   ```
4. Verify internet access and disk expansion:
   ```bash
   hostname -I && ping -c 3 google.com && df -h /
   ```

### 3. Update the Pi & Install Base Packages
```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-pip python3-venv python3-serial minicom bluetooth bluez libbluetooth-dev
```

### 4. Set Up Bluetooth on the Pi (Required for SmartBand-XIAO)
Headless Raspberry Pi OS often leaves the Bluetooth radio soft-blocked or powered off on boot. Run these commands to enable it permanently:

```bash
# Unblock Bluetooth radio and restart BlueZ
sudo rfkill unblock bluetooth
sudo systemctl enable --now bluetooth
sudo systemctl restart bluetooth

# Power on the adapter
bluetoothctl power on

# Keep Bluetooth enabled automatically across reboots
sudo sed -i 's/^#\?AutoEnable=.*/AutoEnable=true/' /etc/bluetooth/main.conf

# Grant your user Bluetooth permissions
sudo usermod -aG bluetooth $USER
```
*Verification:*
```bash
rfkill list                              # Bluetooth Soft & Hard blocked must both be "no"
bluetoothctl show | grep -E "Controller|Powered"   # Must show "Powered: yes"
```
With the XIAO powered on, confirm the Pi can see it:
```bash
bluetoothctl --timeout 6 scan on | grep -i SmartBand
```

### 5. Set Up Serial Connectivity (For Arduino Pill Dispenser & USB Debugging)
Grant your user access to USB serial ports (`/dev/ttyACM*` and `/dev/ttyUSB*`) without needing `sudo`:

```bash
sudo usermod -aG dialout $USER
```
> **Important:** Log out (`exit`) and SSH back in (or run `sudo reboot`) so both the `bluetooth` and `dialout` group changes take effect.

Verify serial permissions and test when plugging in an Arduino or the XIAO over USB:
```bash
groups                                   # Confirm both "bluetooth" and "dialout" are listed
ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null
python3 -c "import serial; print('pyserial ready')"
```

### 6. Add Project Files & Set Up the Python Virtual Environment
Clone this repository onto the Pi and create the isolated `venv` inside `careguard_hub`:

```bash
git clone https://github.com/eyadali05/careguard-hub.git ~/idp
cp -r ~/idp/careguard_hub ~/careguard_hub
cd ~/careguard_hub

python3 -m venv venv
source venv/bin/activate

pip install --upgrade pip
pip install bleak streamlit plotly pandas numpy pyserial
chmod +x run.sh
```

### 7. Launch the CareGuard Hub
```bash
cd ~/careguard_hub
chmod +x run.sh
./run.sh
```
Open **`http://<PI_IP>:8501`** (printed under `Network URL`) from any phone or laptop on the same hotspot.

### 8. Optional: Auto-Start on Boot (`systemd`)
If you want the hub to start automatically whenever the Pi gets power (without SSHing in to run `./run.sh`), create a `systemd` service:

```bash
sudo tee /etc/systemd/system/careguard.service << 'EOF'
[Unit]
Description=CareGuard BLE Worker and Streamlit Hub
After=network-online.target bluetooth.target
Wants=network-online.target

[Service]
Type=simple
User=idp
WorkingDirectory=/home/idp/careguard_hub
ExecStart=/bin/bash /home/idp/careguard_hub/run.sh
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now careguard.service
```
Check logs anytime with `journalctl -u careguard.service -f`.

---

## XIAO Firmware Note

The **Seeed XIAO nRF52840 Sense** is **already flashed** with `firmware/xiao.ino`. You only need to power it via USB-C (or a 3.7V LiPo battery) and it will immediately advertise as `SmartBand-XIAO`.

If you ever need to reflash it in Arduino IDE:
1. Install board package **`Seeed nRF52 mbed-enabled Boards`** (not the non-mbed package) and select **Seeed XIAO BLE Sense - nRF52840**. *(On Linux, also install `adafruit-nrfutil` via `pipx` and symlink it to `/usr/local/bin/adafruit-nrfutil`.)*
2. Install libraries: `ArduinoBLE`, `Seeed Arduino LSM6DS3`, and `SparkFun MAX3010x Pulse and Proximity Sensor Library`.
3. Open `firmware/xiao.ino`, select the XIAO port, and upload.

---

## Arduino Pill Dispenser Integration (Team Slot)

The Pill Dispenser UI page and SQLite tables (`pill_slots`, `pill_logs`) are already built and waiting for the Arduino hardware. Once the Arduino is connected to the Pi over USB Serial (`/dev/ttyUSB0` or `/dev/ttyACM0`), your serial handler script only needs to call:

```python
import db

patient = db.get_active_patient()
db.log_pill_event(
    patient_id=patient["id"],
    slot_number=1,                # Dispenser level (1, 2, or 3)
    medication_name="Metformin 500mg",
    quantity=1,
    status="DISPENSED",
)
```
Then enable the interactive controls in `page_dispenser()` inside `careguard_hub/app.py`.

---

## Remaining Features

The core wearable telemetry pipeline, database, patient onboarding, short-term trend forecasting, and clinical report export are complete. The next implementation phase focuses on bringing **Nurse Shifa** and the physical **Pill Dispenser** online:

1. **Local LLM Engine (`Qwen 2.5 0.5B` via Ollama):**
   * Install Ollama on the Raspberry Pi and pull `qwen2.5:0.5b` (chosen for low RAM footprint and fast CPU inference on a Pi compared to heavier models).
   * Connect `page_shifa()` in `app.py` to query the local Ollama API, dynamically injecting the active patient's profile, recent `telemetry` statistics, and active `alerts` from `careguard.db` into Shifa's system prompt so she can explain vitals in plain, warm, nurse-like language.
2. **Mental Health & Motivational RAG Context:**
   * Build a lightweight document/resource bank (breathing exercises, positive recovery affirmations, daily hydration/adherence tips, mental-health support prompts) so Nurse Shifa can retrieve empathetic, grounded guidance tailored to how the patient is feeling.
3. **Rule-Based Automated Doctor Alerts & Email Reports:**
   * **Clinical Safety Rule:** Never let a 0.5B LLM autonomously decide when to email a physician. Instead, trigger automated emails via **deterministic Python rules** (e.g., sustained $\text{SpO}_2 < 92\%$, abnormal HR over 60 seconds, fall spike, or missed medication doses from `pill_logs`).
   * Use Nurse Shifa strictly to draft a readable summary paragraph attached alongside the objective statistics table and sent via SMTP to `patient["doctor_email"]`.
4. **Voice Interaction (Offloaded STT & TTS):**
   * Avoid running Whisper + TTS + Ollama + Streamlit simultaneously on the Pi's CPU.
   * Implement browser-native **Web Speech API** (`SpeechRecognition` + `speechSynthesis`) inside a Streamlit HTML component so the user's **phone or laptop** handles speech-to-text and Nurse Shifa's voice output with zero Pi CPU overhead.
5. **Animated Nurse Shifa Avatar:**
   * Embed a lightweight **Lottie JSON or reactive SVG avatar** inside `page_shifa()` that switches cleanly between *Idle*, *Listening*, *Thinking*, and *Speaking* animations while chatting.
6. **Pill Dispenser Serial Bridge & Schedule Reminders:**
   * Add a background serial worker (mirroring `ble_worker.py`) to communicate with the Arduino dispenser over `/dev/ttyUSB0`/`/dev/ttyACM0`, trigger scheduled dispensing events, track remaining pill counts across all 2–3 levels, and alert Nurse Shifa when a scheduled dose is taken or missed.
7. **Production Polish:**
   * Enable the `careguard.service` `systemd` unit on the Pi so plugging in power genuinely brings up the entire hub hands-free with zero SSH required.
