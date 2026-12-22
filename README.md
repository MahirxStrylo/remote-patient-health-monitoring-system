<div align="center">

# Remote Patient Health Monitoring System

**Low-Cost Off-Grid Rural Telehealth Platform — ESP32 + 2G GSM/GPRS + FastAPI + React**

[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-0D7A5F?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![ESP32](https://img.shields.io/badge/ESP32-SIM800L%202G-E7352C?style=for-the-badge&logo=espressif&logoColor=white)](docs/HARDWARE_INTEGRATION.md)
[![Pytest](https://img.shields.io/badge/Pytest-98%20Passed-16A34A?style=for-the-badge&logo=pytest&logoColor=white)](backend/tests)

<p align="center">
  <a href="#-system-architecture">Architecture</a> •
  <a href="#-hardware-circuit--pinout">Hardware Circuit</a> •
  <a href="#-key-capabilities">Key Capabilities</a> •
  <a href="#-quick-start">Quick Start</a> •
  <a href="#-cloud-deployment">Cloud Deployment</a>
</p>

</div>

---

An end-to-end **IoT Remote Patient Health Monitoring System** engineered for rural clinics and low-bandwidth areas where Wi-Fi or 4G may be unavailable. A battery-isolated **ESP32 + SIM800L** edge node captures **250 Hz ECG waveforms (AD8232)**, **Heart Rate & SpO₂ (MAX30102)**, and **Body Temperature (DS18B20)** on tactile button press, streams telemetry over **2G GPRS** through a **Cloudflare Worker TLS relay** to **FastAPI + PostgreSQL**, and supports **crash-safe bidirectional PDU SMS** (including Bangla/UCS-2) between physicians and patients.

> [!NOTE]
> **University Engineering Research Prototype:** Designed for academic demonstration, signal-processing evaluation, and rural telehealth prototyping. It is not an FDA-cleared or CE-marked medical device and is not intended for clinical diagnosis or emergency monitoring.

---

## ⚡ Why This Project Stands Out

| Subsystem | Engineering Highlight |
| :--- | :--- |
| **Biomedical Signal Pipeline** | True **250 Hz** FreeRTOS dual-core ECG sampling + **50/60 Hz mains notch** & zero-phase **0.5–35 Hz SOS Butterworth** filtering + physical `LO+`/`LO-` lead-off gap preservation. |
| **Dual Login & Scoped Portals** | **Doctor / Admin Dashboard** (5-tab clinical workspace) + dedicated **Patient Portal** (PIN-authenticated, strictly JWT-scoped to the patient's own vitals, ECG, prescriptions & SMS). |
| **2-Way Crash-Safe PDU SMS** | Full 3GPP GSM-7 & **Bangla UCS-2 multipart concatenated SMS** engine backed by ESP32 NVS persistence, lease recovery, idempotency keys, and carrier `+CDS` delivery receipts. |
| **2G TLS Bridging Relay** | Stock SIM800L lacks modern TLS 1.3 + SNI; an included **Cloudflare Worker relay** transparently upgrades edge HTTP requests to HTTPS for cloud backends like Render. |
| **Tactile On-Demand Capture** | Debounced **`GPIO 26`** push-button state machine keeps MAX30102 in `shutDown()` standby until pressed, captures a 30-second multi-sensor session, and confirms `HTTP 200` upload. |
| **Egress-Safe Async Persistence** | Dual **PostgreSQL (`asyncpg`) / SQLite (`aiosqlite`)** engine with `lazy="noload"` query discipline, O(1) `rhm_<id>_<secret>` bcrypt API keys, and consolidated dashboard counters. |

---

## 🏗 System Architecture

```mermaid
flowchart LR
    subgraph Edge ["Portable Edge Node (Battery Isolated)"]
        BTN["GPIO 26 Tactile Button<br/>30s Capture Trigger"]
        SENS["AD8232 ECG (250 Hz)<br/>MAX30102 (HR/SpO₂)<br/>DS18B20 (Temp)"]
        ESP["ESP32 DevKit V1<br/>Dual-Core FreeRTOS + NVS"]
        SIM["SIM800L 2G Modem<br/>TP4056 + 18650 + 1000µF"]
        BTN --> ESP
        SENS --> ESP
        ESP <-->|"UART AT / PDU"| SIM
    end

    subgraph Relay ["Edge-to-Cloud Bridge"]
        CF["Cloudflare Worker Relay<br/>HTTP → HTTPS TLS 1.3"]
        SIM -->|"2G GPRS POST/GET"| CF
    end

    subgraph Backend ["FastAPI ASGI Server"]
        API["REST API + O(1) Device Auth"]
        DSP["SciPy 50/60Hz Notch + SOS Filter"]
        SMS["Multipart PDU SMS State Machine"]
        DB[("PostgreSQL 16 / SQLite")]
        CF --> API
        API --> DSP --> DB
        API <--> SMS <--> DB
    end

    subgraph Portals ["React 18 + TypeScript Web App"]
        DOC["Doctor / Admin Workspace<br/>Plotly ECG Paper & Dark Viewer"]
        PAT["Patient Portal<br/>Own Vitals, ECG, Rx & SMS"]
        API <-->|"JWT Role Isolation"| DOC
        API <-->|"JWT Patient Scope"| PAT
    end
```

---

## 🔌 Hardware Circuit & Pinout

The node uses **two isolated battery domains** tied at a common ground (`TP4056 OUT−` ↔ `ESP32 GND`) so human ECG captures stay floating away from AC mains while SIM800L 2A RF bursts never brown out the microcontroller.

![Remote Health Monitoring Physical Circuit Diagram](docs/hardware_circuit.svg)

<details>
<summary><strong>📋 View Complete Pin-by-Pin Wiring Table &amp; Bill of Materials</strong></summary>

| Component | Pin / Terminal | ESP32 / Power Connection | Notes / Passive Components |
| :--- | :--- | :--- | :--- |
| **AD8232 ECG** | `OUTPUT`, `LO+`, `LO-` | `GPIO 34`, `GPIO 33`, `GPIO 32` | Electrodes: `RA` (Red), `LA` (Yellow), `RL` (Green); leave `SDN` unconnected |
| **AD8232 Power** | `3.3V`, `GND` | ESP32 `3V3`, `GND` | 3.3V only |
| **MAX30102** | `SDA`, `SCL`, `VIN`, `GND` | `GPIO 21`, `GPIO 22`, `3V3`, `GND` | I²C address `0x57`; enters low-power `shutDown()` in Standby |
| **DS18B20 Temp** | `DATA (DQ)`, `VDD`, `GND` | `GPIO 4`, `3V3`, `GND` | **4.7 kΩ pull-up resistor** between `GPIO 4 (DATA)` and `3V3` |
| **Start/Stop Button** | Diagonal Pins 1 &amp; 2 | `GPIO 26`, `GND` | Internal `INPUT_PULLUP`; 50 ms debounce; straddles breadboard center trench |
| **SIM800L UART** | `TXD`, `RXD`, `RST` | `GPIO 16 (RX2)`, `GPIO 17 (TX2)`, `GPIO 27` | **1 kΩ** series (`GPIO 17 → RXD`) + **4.7 kΩ** pull-down (`RXD → GND`) |
| **TP4056 + 18650** | `B+`/`B−`, `OUT+`/`OUT−` | `18650 (+/−)` → `B+/B−` · `OUT+` → `SIM VCC` | **`1000 µF` electrolytic cap** across `VCC`/`GND`; tie ESP32 `GND` to `OUT−` |
| **5V Power Bank** | USB Cable | ESP32 `USB 5V` Port | Powers ESP32 &amp; 3.3V sensors isolated from wall mains |

</details>

> [!WARNING]
> **Biopotential Electrical Safety:** Never connect human ECG electrodes while the ESP32 is plugged into a mains-powered desktop/laptop USB port. Always disconnect USB or run via the **5V USB Power Bank** / medical USB isolator during live ECG measurements.

> [!IMPORTANT]
> **SIM800L Power Requirement:** Never power SIM800L from the ESP32 `3V3` or `VIN` pin. GSM transmission bursts draw up to **2.0A peak** and will cause brownout resets without a dedicated **1S Li-Ion cell (`3.7–4.2V`)** and bulk **`1000 µF` capacitor**.

---

## 🎯 Key Capabilities

### 1. Clinical & Patient Dual Portals
- **Doctor / Admin Workspace (`/dashboard`):** Compact 5-item navigation (**Overview**, **Patients**, **Messages**, **Devices**, **Settings**) with Swiss Clinical Light & Obsidian Dark themes, live unread SMS badge, tabular local timestamps (`MMM d, yyyy · h:mm:ss a`), and device key rotation/revocation.
- **Interactive ECG Analyzer:** Powered by `Plotly.js` with 25 mm/s medical grid mode and midnight oscilloscope mode, toggling **Raw ADC** vs. **50/60 Hz Notch + 0.5–35 Hz Bandpass**, plus **CSV** and **PNG** export.
- **Scoped Patient Portal (`/patient-portal`):** Patients sign in with `Patient ID` + PIN (`portal_pin_hash` bcrypt-verified) and are enforced server-side (`403 Forbidden` on admin routes or other patients' records).

### 2. Reliable Edge Telemetry & Two-Way SMS
- **Idempotent Batch Ingestion:** Deduplicates cellular retries via `(device_id, batch_id)` and `(session_id, sequence_number)`, reconstructs physical timeline gaps when batches drop, and normalizes unsynced `1970` or skewed device clocks cleanly to UTC.
- **Prescription → SMS Bridge:** Authoring a prescription automatically formats and queues an SMS to the patient's paired SIM800L device without blocking prescription creation if prerequisites aren't set.
- **Multipart PDU + Crash Recovery:** Handles English GSM-7 and **Bangla UCS-2** messages cleanly across power losses using ESP32 NVS chunked storage and server lease tracking (`PENDING → QUEUED → SENT_TO_MODEM → NETWORK_ACCEPTED → DELIVERED` via carrier `+CDS`).

---

## 🚀 Quick Start

### Prerequisites
- **Python 3.11 / 3.12+** and **Node.js 18 / 20+**
- Optional: Docker &amp; `arduino-cli` (for ESP32 flashing)

### 1. Backend (FastAPI)
```bash
cd backend
cp ../.env.example .env   # Configure SECRET_KEY, ADMIN_PASSWORD, and DATABASE_URL (SQLite default works out of the box)
pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
- Swagger API Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`

### 2. Frontend (React + Vite)
```bash
cd frontend
npm install
npm run dev
```
- Web App: `http://localhost:5173`

### 3. Docker Compose (Full Stack + PostgreSQL)
```bash
docker-compose up --build
```

### 4. Synthetic Telemetry Simulator (No Hardware Needed)
```bash
cd simulator
python simulate_esp32.py
```

---

## 🧪 Verification & Tests

The backend suite validates JWT role isolation, O(1) device key lifecycle, concurrent duplicate ingestion, ECG gap reconstruction, 50/60 Hz notch + SOS filtering, multipart PDU encoding/NVS crash recovery, UTC timestamp serialization, and zero-cascade query efficiency:

```bash
cd backend
pytest -v
# 98 passed
```

```bash
cd frontend
npm run build
# tsc && vite build succeeded
```

---

## ☁️ Cloud Deployment & Documentation

| Guide | Purpose |
| :--- | :--- |
| [**DEPLOYMENT.md**](DEPLOYMENT.md) | Step-by-step free cloud setup (Render + PostgreSQL + Vercel) |
| [**ARCHITECTURE.md**](ARCHITECTURE.md) | Detailed data flows, ingestion contracts, and state machines |
| [**docs/HARDWARE_INTEGRATION.md**](docs/HARDWARE_INTEGRATION.md) | Complete electrical schematic, AT commands, and safety notes |
| [**docs/API_DOCUMENTATION.md**](docs/API_DOCUMENTATION.md) | REST endpoints, auth headers, and payload schemas |
| [**docs/ESP32_FIRMWARE_GUIDE.md**](docs/ESP32_FIRMWARE_GUIDE.md) | Firmware setup (`USE_WIFI_ONLY_TEST`, APN, NVS, GPIO 26 button) |

---

## 📁 Repository Structure

```text
Remote_Health_Monitoring_Server/
├── backend/                  # FastAPI async server, SQLAlchemy 2.0 models, DSP & SMS services
│   ├── app/                  # api/v1 endpoints, core config/security, models, schemas, services
│   ├── migrations/           # Schema migration scripts
│   └── tests/                # 98 pytest integration, security, DSP, SMS & efficiency tests
├── frontend/                 # React 18 + TypeScript + Vite + Tailwind + Plotly.js UI
│   └── src/                  # Doctor workspace, Patient Portal, ECG viewer, SMS console
├── firmware/                 # ESP32 + SIM800L FreeRTOS C++ firmware
├── cloudflare_relay/         # Cloudflare Worker HTTP-to-HTTPS TLS bridge for SIM800L 2G
├── simulator/                # Synthetic ECG + vitals telemetry generator
├── docs/                     # Hardware SVG circuit, API docs, firmware & demo guides
├── docker-compose.yml        # Local PostgreSQL + FastAPI + React orchestration
└── render.yaml               # Render Web Service deployment blueprint
```

---

<div align="center">
  <sub>Built for low-cost rural telehealth research · Dual SQLite &amp; PostgreSQL async architecture</sub>
</div>
