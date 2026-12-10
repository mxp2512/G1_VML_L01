# Virtual Farm Lab (VML)
### Cloud-Native IoT Smart Agriculture Platform & Adaptive FaaS Telemetry Engine

[![Python Version](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.14-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![UI Framework](https://img.shields.io/badge/UI-Streamlit%201.66-FF4B4B.svg?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Cloud Architecture](https://img.shields.io/badge/Architecture-Serverless%20FaaS%20%2B%20MQTT-brightgreen.svg?logo=googlecloud&logoColor=white)](https://cloud.google.com/)
[![Containerization](https://img.shields.io/badge/Container-Docker%20%26%20Kubernetes-2496ED.svg?logo=docker&logoColor=white)](https://www.docker.com/)
[![Infrastructure as Code](https://img.shields.io/badge/IaC-Terraform-7B42BC.svg?logo=terraform&logoColor=white)](https://www.terraform.io/)
[![Test Suite](https://img.shields.io/badge/Tests-9%2F9%20Passing-success.svg?logo=pytest&logoColor=white)](tests/test_simulation.py)
[![Academic Report](https://img.shields.io/badge/Report-16--Page%20PDF%20Included-orange.svg?logo=adobeacrobatreader&logoColor=white)](report/report.pdf)

---

## Executive Summary

**Virtual Farm Lab (VML)** is an end-to-end cloud-native IoT and biophysical simulation platform designed for precision agriculture and environmental research. The platform pairs rigorous agronomic physics (FAO-56 Penman-Monteith evapotranspiration, Tetens vapor pressure deficit, multi-layer soil hydrology, nutrient chemistry, and crop disease modeling) with modern cloud computing paradigms (diurnal adaptive sensor sampling, edge-to-cloud MQTT streaming, serverless Function-as-a-Service ingestion, and automated closed-loop actuation).

Engineered to resolve real-world IoT sensor energy constraints and cloud ingestion billing overheads, Virtual Farm Lab demonstrates how transitioning from rigid 10-minute fixed sampling to an **agronomy-aware diurnal adaptive sampling policy** slashes data transmissions and battery drain by **38.9%**, while cutting cloud ingestion costs by more than **70%** via Knative Serverless FaaS auto-scaling to zero.

---

## Table of Contents

- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Project Directory Structure](#project-directory-structure)
- [Quick Start Guide](#quick-start-guide)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Running the Interactive Dashboard](#1-running-the-interactive-dashboard)
  - [Running Headless CLI Simulation](#2-running-headless-cli-simulation)
  - [Running FaaS REST Ingestion API](#3-running-faas-rest-ingestion-api)
  - [Running Automated Test Suite](#4-running-automated-test-suite)
- [Workspaces & Dashboard Overview](#workspaces--dashboard-overview)
- [Agronomic & Biophysical Modeling](#agronomic--biophysical-modeling)
- [Adaptive Diurnal Sensor Telemetry & FaaS Economics](#adaptive-diurnal-sensor-telemetry--faas-economics)
- [Farm Map CSV Specification & Procedural Studio](#farm-map-csv-specification--procedural-studio)
- [Cloud Deployment & DevOps](#cloud-deployment--devops)
  - [Docker & Docker Compose](#docker--docker-compose)
  - [Azure VM Deployment & IoT Pipeline Guide](docs/PROJECT_GUIDE.md)
  - [Kubernetes & Knative Serverless](#kubernetes--knative-serverless)
  - [Terraform Google Cloud IaC](#terraform-google-cloud-iac)
- [Academic Report & Deliverables](#academic-report--deliverables)
- [Contributors & Course Information](#contributors--course-information)

---

## Key Features

1. **World-Standard Biophysical Simulation Engine**:
   - **Atmospheric Physics**: Diurnal temperature and solar irradiance cycles, Tetens equation for saturated vapor pressure $e_s(T)$, Vapor Pressure Deficit ($VPD$), Magnus dew point, and FAO-56 Penman-Monteith hourly reference evapotranspiration ($ET_0$).
   - **Two-Layer Soil Hydrology**: Dynamic surface layer ($0\text{--}10\text{ cm}$) and root zone ($10\text{--}60\text{ cm}$), moisture retention curves, gravity percolation, and 2D topographic surface runoff between neighboring cells based on relative slope and elevation differences.
   - **Nutrient Dynamics**: Nitrogen ($N$), Phosphorus ($P$), Potassium ($K$), pH-dependent nutrient lock-out curves, biological mineralization, root uptake rates, leaching under high drainage, and electrical conductivity ($EC$) salinity tracking.
   - **Crop Phenology & Pathogen Risk**: Growing Degree Days ($GDD$), dynamic growth stages (Seedling $\rightarrow$ Vegetative $\rightarrow$ Flowering $\rightarrow$ Fruit Development $\rightarrow$ Mature), dynamic crop coefficient $K_c$, leaf wetness tracking, and Botrytis/fungal disease risk indices.

2. **Adaptive Diurnal IoT Telemetry**:
   - **Agronomic Diurnal Schedule**: Daytime/Morning active transpiration ($06:00\text{--}18:00$) at **10-minute** cadence; Evening stabilization ($18:00\text{--}22:00$) at **30-minute** cadence; Nighttime dormancy ($22:00\text{--}06:00$) at **60-minute** cadence.
   - **Sensor Fault Injection**: Simulates sensor dropout (disconnection), stuck output, Gaussian calibration drift, and high electromagnetic noise to evaluate resilience.
   - **Resource Optimization**: Reduces transmission volume from 144 to 88 packets/zone/day (38.9% saving) with zero lost accuracy during critical daylight windows.

3. **Cloud-Native Serverless & FaaS Architecture**:
   - **Stateless Event Ingestion**: High-throughput FastAPI / Knative FaaS HTTP endpoint (`/faas/ingest`) calculating instant stress metrics and emitting recommended actuator actions.
   - **Cost Comparison**: Built-in economic model comparing always-on IaaS Kubernetes pods vs. pay-per-event serverless execution.
   - **MQTT Communication**: Edge-to-cloud broker routing with automatic in-memory fallback.

4. **Modern Dark UI Dashboard (Ember SaaS Design)**:
   - **Obsidian Dark Palette**: Clean dark surface styling (`rgb(13, 14, 17)` background, `rgb(21, 23, 28)` cards, crisp `rgb(244, 245, 247)` text) complying with contemporary industrial control dashboards.
   - **Bilingual Interface**: Default English (`en`) with instant one-click toggle to Vietnamese (`vi`).
   - **Microsoft-Style Interactive User Guide**: Built-in contextual popover guide on every workspace explaining thresholds, charts, and control commands.
   - **Smooth Auto-Run**: `@st.fragment` background tick execution eliminating page reloads, screen flickering, and white overlays.
   - **Automated Agronomic Notes**: Each chart features an automatic plain-language interpretation note explaining what rising or falling trends signify.

5. **Interactive Map Generator & CSV Studio**:
   - Built-in map presets: **Standard 6-Zone Mixed Farm**, **Terraced Hillside**, and **Hydroponic Greenhouse**.
   - Procedural grid generator with configurable rows, columns, default crops, and soil types.
   - In-app interactive tabular spreadsheet editor with live apply to simulation and one-click `.csv` download.

6. **DevOps & Production Readiness**:
   - Production Dockerfile and `docker-compose.yml` bundling Dashboard, FastAPI, and Eclipse Mosquitto MQTT broker.
   - Kubernetes manifests (`deploy/k8s/`) with Knative Serverless scale-to-zero capabilities.
   - HashiCorp Terraform modules (`deploy/terraform/`) for automated Google Cloud Platform infrastructure provisioning.

---

## System Architecture

```
                                  VIRTUAL FARM LAB ARCHITECTURE
                                  
   +------------------------------------------------------------------------------------------+
   |                                 BIOPHYSICAL SIMULATION ENGINE                            |
   |                                                                                          |
   |   +-----------------------+     +------------------------+     +---------------------+   |
   |   |   Microclimate Model  |     |  Two-Layer Soil Model  |     |  Crop Growth Model  |   |
   |   |  - Solar PAR & Temp   | --> | - Surface & Root Water | --> | - GDD Phenology     |   |
   |   |  - FAO-56 Penman ET0  |     | - Topographic Runoff   |     | - Dynamic Kc        |   |
   |   |  - Tetens VPD         |     | - N-P-K Chemistry & pH |     | - Disease Risk Index|   |
   |   +-----------------------+     +------------------------+     +---------------------+   |
   +---------------------------------------------|--------------------------------------------+
                                                 | (Zone State Snapshots)
                                                 v
   +------------------------------------------------------------------------------------------+
   |                           ADAPTIVE DIURNAL IOT SENSOR SUITE                              |
   |                                                                                          |
   |   Daytime (06:00 - 18:00):  10-min interval  (High Transpiration & Growth)              |
   |   Evening (18:00 - 22:00):  30-min interval  (Cooling & Stomatal Closure)                |
   |   Night   (22:00 - 06:00):  60-min interval  (Dormant Basal Maintenance)                 |
   |                                                                                          |
   |   * Fault Injector: Disconnection | Stuck Output | High Noise | Calibration Drift       |
   +---------------------------------------------|--------------------------------------------+
                                                 | (Optimized Telemetry: 88 samples/zone/day)
                                                 v
                     +-------------------------------------------------------+
                     |                 COMMUNICATION LAYER                   |
                     |  - MQTT Broker (Eclipse Mosquitto / In-Memory Fallback)|
                     |  - Topic: farm/{id}/telemetry/{zone_id}               |
                     +---------------------------|---------------------------+
                                                 |
                       +-------------------------+-------------------------+
                       |                                                   |
                       v                                                   v
   +----------------------------------------+   +---------------------------------------------+
   |       EDGE / FaaS SERVERLESS INGEST    |   |           TIME-SERIES REPOSITORY            |
   |                                        |   |                                             |
   |  - Stateless Cloud Function (Knative)  |   |  - SQLite Persistent Storage Engine         |
   |  - Auto-scale to Zero when idle        |   |  - Tables: farm_telemetry, sensor_packets   |
   |  - Real-time Alerting & Actuator Recom.|   |  - Automated CSV & JSON Exporters           |
   +----------------------------------------+   +---------------------------------------------+
                       |                                                   |
                       +-------------------------+-------------------------+
                                                 |
                                                 v
   +------------------------------------------------------------------------------------------+
   |                        EMBER DARK SAAS OPERATOR DASHBOARD                                |
   |                                                                                          |
   |  [1. Overview]       [2. Farm Controls]    [3. Charts & Trends]    [4. Sensor Settings]  |
   |  - KPI Status Cards  - 14+ Actuators       - Moisture & Drainage   - Cadence Config      |
   |  - 2D Heatmap Grid   - Irrigation/Fertilizer- Temp & Soil Lag      - Battery / Cost Econ |
   |  - Action Alerts     - Auto/Manual Mode    - NPK Nutrient Curves   - Sensor Fault Testing|
   |  - 6-Col Zone Table  - Shade, Cover, Fans  - Disease Risk vs Health[5. Map Generator]    |
   |                                                                    - CSV Live Studio     |
   +------------------------------------------------------------------------------------------+
```

---

## Project Directory Structure

```text
G1_VML_L01/
├── .gitignore                               # Git ignore rules
├── .streamlit/
│   └── config.toml                          # Obsidian Dark theme configuration
├── Dockerfile                               # Multi-stage production container image
├── README.md                                # Root Project Documentation
├── compose.azure.yml                        # Azure VM Compose stack (loopback-secured)
├── docker-compose.yml                       # Local Compose stack (Dashboard + API + MQTT)
├── requirements.txt                         # Pinned project dependencies
├── config/
│   ├── farm.yaml                            # Default farm dimensions & simulation config
│   ├── sensors.yaml                         # Adaptive sampling thresholds & specs
│   ├── maps/
│   │   ├── default_farm_map.csv             # 6-zone baseline farm map
│   │   ├── greenhouse_hydro_farm.csv        # Precision greenhouse map
│   │   └── highland_terraced_farm.csv       # Sloped hill drainage farm map
│   └── scenarios/
│       ├── normal.yaml                      # Da Lat highland baseline climate
│       ├── drought.yaml                     # Ninh Thuan severe dry season
│       ├── heavy_rain.yaml                  # Mekong tropical downpour
│       ├── heat_wave.yaml                   # Central Foehn wind heatwave
│       ├── cold_snap.yaml                   # Northern mountain frost
│       └── sensor_fault_storm.yaml          # Squall line with electrical noise
├── dashboard/
│   └── app.py                               # Ember Dark Streamlit Dashboard (5 workspaces)
├── data/
│   └── .gitkeep                             # Local SQLite time-series telemetry DB folder
├── deploy/
│   ├── mosquitto/
│   │   └── mosquitto.conf                   # Eclipse Mosquitto MQTT configuration
│   ├── azure-seminar/                       # Azure k3d + Knative seminar benchmark scripts
│   ├── k8s/                                 # Kubernetes & Knative manifests + benchmark logs
│   └── terraform/
│       ├── main.tf                          # GCP GKE, Artifact Registry, Cloud SQL
│       ├── variables.tf                     # Terraform variables definition
│       └── outputs.tf                       # Cluster endpoints and connection strings
├── docs/
│   └── PROJECT_GUIDE.md                     # Consolidated Azure Deploy & IoT/MQTT/FaaS Guide
├── report/
│   ├── figures/                             # High-resolution architectural figures
│   └── report.pdf                           # Complete 16-page academic & engineering report
├── slides/
│   └── gke_cloud_slides.pdf                 # Cloud presentation slides
├── src/
│   ├── analytics/                           # KPI calculations & FaaS economic modeling
│   │   ├── __init__.py
│   │   └── statistics.py
│   ├── api/                                 # REST API & Serverless FaaS ingest endpoint
│   │   ├── __init__.py
│   │   └── server.py
│   ├── communication/                       # MQTT client, event detector, FaaS client & consumer
│   │   ├── __init__.py
│   │   ├── consumer.py
│   │   ├── event_detector.py
│   │   ├── faas_client.py
│   │   └── mqtt_client.py
│   ├── sensors/                             # Adaptive diurnal sensor suite & fault injector
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── humidity.py
│   │   ├── soil_moisture.py
│   │   └── temperature.py
│   ├── simulation/                          # Core biophysical simulation engine
│   │   ├── __init__.py
│   │   ├── crop.py
│   │   ├── environment.py
│   │   ├── farm.py
│   │   ├── map_loader.py
│   │   ├── nutrient.py
│   │   ├── scenario.py
│   │   ├── soil.py
│   │   └── water.py
│   ├── storage/                             # Thread-safe SQLite time-series storage
│   │   ├── __init__.py
│   │   └── repository.py
│   ├── utils/                               # Logging helpers
│   │   ├── __init__.py
│   │   └── logger.py
│   └── main.py                              # Headless CLI entry point
└── tests/
    ├── test_consumer.py                     # Closed-loop MQTT-to-FaaS consumer tests
    ├── test_event_detector.py               # Anomaly detection & cooldown tests
    ├── test_faas_client.py                  # FaaS HTTP client & payload mapping tests
    ├── test_mqtt_client.py                  # MQTT client ID & fallback tests
    ├── test_repository_faas.py              # SQLite FaaS events & command logs tests
    └── test_simulation.py                   # End-to-end simulation & UI tests
```

---

## Quick Start Guide

### Prerequisites
- Python **3.10** or higher (tested up to Python 3.14).
- `git`, `pip`, and `virtualenv`.
- (Optional for containerization) Docker and Docker Compose.

### Installation

Clone the repository and install dependencies:

```bash
# Clone the repository
git clone https://github.com/mxp2512/G1_VML_L01.git
cd G1_VML_L01

# Create and activate a Python virtual environment
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install required dependencies
pip install --upgrade pip
pip install -r requirements.txt
```

---

### 1. Running the Interactive Dashboard

Launch the Streamlit web dashboard in dark mode:

```bash
PYTHONPATH=src streamlit run dashboard/app.py
```

Open your browser at **`http://localhost:8501`**.

- **Switch Language**: Use the top-right button `Language: Tiếng Việt` / `Ngôn ngữ: English`.
- **Microsoft-Style Guide**: Click **Interactive User Guide** (`Hướng dẫn sử dụng`) at the top for contextual help on any active screen.
- **Auto-Run**: Toggle **Auto-Run Simulation** in the left sidebar to advance time smoothly without page reloading.

---

### 2. Running Headless CLI Simulation

For automated batch runs, server environments, or data export:

```bash
# Run 144 steps (24 hours at 10-minute intervals) under normal highland weather
PYTHONPATH=src python3 -m main --steps 144 --scenario normal

# Run 288 steps (48 hours) under drought conditions and output JSON summary
PYTHONPATH=src python3 -m main --steps 288 --scenario drought --map config/maps/highland_terraced_farm.csv
```

---

### 3. Running FaaS REST Ingestion API

To run the stateless HTTP server simulating cloud serverless function invocation:

```bash
PYTHONPATH=src uvicorn api.server:app --host 0.0.0.0 --port 8000 --reload
```

Test an ingestion payload:
```bash
curl -X POST http://localhost:8000/faas/ingest \
  -H "Content-Type: application/json" \
  -d '{"zone_id": "Z-01", "soil_moisture_pct": 18.2, "air_temp_c": 34.5}'
```

Response:
```json
{
  "status": "INGESTED",
  "zone_id": "Z-01",
  "soil_moisture_pct": 18.2,
  "stress_index": 0.72,
  "recommended_actuator_action": "TRIGGER_DRIP_IRRIGATION"
}
```

---

### 4. Running Automated Test Suite

Run the automated test suite verifying physics, sampling policies, CSV parsing, MQTT telemetry, FaaS economics, and dashboard rendering:

```bash
PYTHONPATH=src pytest -v
# Or run only the core simulation suite:
PYTHONPATH=src pytest -v tests/test_simulation.py
```

Expected output:
```text
tests/test_simulation.py::test_vpd_and_et0_physics PASSED                [ 11%]
tests/test_simulation.py::test_soil_water_balance_and_shading_mulch PASSED [ 22%]
tests/test_simulation.py::test_nutrient_npk_ph_and_salinity_flush PASSED [ 33%]
tests/test_simulation.py::test_adaptive_diurnal_sampling_schedule PASSED [ 44%]
tests/test_simulation.py::test_csv_map_loading_and_custom_grid PASSED    [ 55%]
tests/test_simulation.py::test_farm_actuators_and_scenarios PASSED       [ 66%]
tests/test_simulation.py::test_sensor_suite_and_mqtt_repository PASSED   [ 77%]
tests/test_simulation.py::test_faas_economics_and_endpoint PASSED        [ 88%]
tests/test_simulation.py::test_dashboard_renders_cleanly PASSED          [100%]
========================= 9 passed in 1.10s =========================
```

---

## Workspaces & Dashboard Overview

The dashboard is structured into 5 streamlined workspaces:

| # | Workspace Name | Primary Capabilities |
|---|----------------|----------------------|
| **1** | **Overview** | Farm-wide KPI summary cards, 2D elevation & moisture heatmap, real-time agronomic recommendation cards, concise 6-column zone status table. |
| **2** | **Farm Controls** | Direct operator action center: Target selector (`ALL` or specific zone), irrigation sliders (Drip, Sprinkler, Mist, Flush), NPK fertilizer presets, shade deployment (0–100%), rain covers, surface mulch, grow lights, heaters, ventilation fans, and closed-loop autopilot toggle. |
| **3** | **Charts & Trends** | 4 separate high-resolution time-series charts with automated agronomic interpretation notes: (1) Soil Moisture vs Optimal Thresholds, (2) Air Temperature vs Soil Thermal Lag, (3) N-P-K Macronutrients, (4) Crop Health vs Fungal Disease Risk. |
| **4** | **Sensor Settings** | User-centric sampling cadence configuration (morning/day/night sliders), battery life and monthly operating cost savings analyzer, and interactive sensor fault injector (disconnection, stuck value, high noise). |
| **5** | **Map Generator** | Preset layout selector (Standard 6-Zone, Terraced Hillside, Hydroponic Greenhouse), custom row $\times$ column procedural generator, live interactive table editor, direct apply to simulation, and CSV export. |

---

## Agronomic & Biophysical Modeling

### 1. Atmospheric Evapotranspiration ($ET_0$) & VPD
Atmospheric evaporative demand is computed using the **FAO-56 Penman-Monteith** standardized equation:

$$ET_0 = \frac{0.408 \Delta (R_n - G) + \gamma \frac{900}{T + 273} u_2 (e_s - e_a)}{\Delta + \gamma (1 + 0.34 u_2)}$$

Saturated vapor pressure $e_s(T)$ and actual vapor pressure $e_a$ follow the **Tetens equation**:

$$e_s(T) = 0.61078 \exp\left(\frac{17.27 T}{T + 237.3}\right), \quad VPD = e_s(T) \cdot \left(1 - \frac{RH}{100}\right)$$

### 2. Two-Layer Soil Hydrology & 2D Topographic Runoff
Soil moisture $\theta$ is updated across discrete simulation time steps $\Delta t$:

$$\theta_{t+1} = \theta_t + \frac{P_{\text{eff}} + I_{\text{irr}} - ET_c - D_{\text{perc}} \pm Q_{\text{runoff}}}{Z_r}$$

Where:
- $ET_c = K_c \cdot K_s \cdot ET_0$ is the actual crop evapotranspiration under soil water stress $K_s$.
- $Q_{\text{runoff}}$ represents surface runoff flowing from higher-elevation grid cells ($z_i$) into lower adjacent neighbor cells ($z_j$):
  $$Q_{i \to j} = \max\left(0, \frac{z_i - z_j}{d_{ij}}\right) \cdot \max(0, P_{\text{eff}} - f_{\text{inf}})$$

### 3. Soil Nutrient Dynamics & pH Lockout
Plant-available macronutrients ($N, P, K$) follow mineralization, crop uptake, and percolation leaching. Nutrient availability $\eta(\text{pH})$ is governed by a Gaussian bell-curve centered at optimal pH ($6.5$):

$$\eta(\text{pH}) = \exp\left(-\frac{(\text{pH} - 6.5)^2}{2 \sigma_{\text{nutrient}}^2}\right)$$

### 4. Crop Phenology & Disease Risk
Thermal development is tracked via Growing Degree Days:

$$GDD = \max\left(0, \frac{T_{\max} + T_{\min}}{2} - T_{\text{base}}\right)$$

Botrytis fungal disease risk accumulates when leaf wetness duration ($LWD$) exceeds critical thresholds under high relative humidity ($RH > 85\%$) and moderate temperatures ($18\text{--}24^\circ\text{C}$).

---

## Adaptive Diurnal Sensor Telemetry & FaaS Economics

### Diurnal Sampling Policy
Unlike naive IoT configurations that sample at a static 10-minute cadence around the clock, Virtual Farm Lab dynamically adapts sampling based on plant physiology:

$$\Delta t_{\text{sample}}(t_{\text{hour}}) = \begin{cases} 
10 \text{ minutes} & 06:00 \le t_{\text{hour}} < 18:00 \quad (\text{Daylight: active photosynthesis \& transpiration}) \\
30 \text{ minutes} & 18:00 \le t_{\text{hour}} < 22:00 \quad (\text{Evening: thermal dissipation \& stomatal closure}) \\
60 \text{ minutes} & 22:00 \le t_{\text{hour}} < 06:00 \quad (\text{Nighttime: dormant baseline maintenance})
\end{cases}$$

### Quantitative Savings Comparison (9-Zone Farm)

| Metric | Fixed 10-Min Cadence | Adaptive Diurnal Cadence | Reduction / Efficiency Gain |
|--------|----------------------|--------------------------|-----------------------------|
| Samples / Zone / Day | 144 readings | **88 readings** | **-38.9% transmissions** |
| Farm-Wide Daily Ingestion | 1,296 packets | **792 packets** | **-504 packets/day** |
| Sensor Node Battery Lifetime | ~8.4 months | **~13.7 months** | **+63.1% battery lifespan** |
| Ingestion Architecture | Always-on IaaS VM/Pod | **Knative Serverless FaaS** | Scale to zero when idle |
| Est. Cloud Cost / Month | \$45.00 (Fixed Pod) | **\$12.30 (Event-Driven FaaS)** | **>70% cost reduction** |

---

## Farm Map CSV Specification & Procedural Studio

Custom farms are defined via clean `.csv` files stored in `config/maps/`. The CSV engine parses, validates, and instantiates individual zone models with specific topographic elevations, soil hydraulic properties, and crop varieties.

### CSV Schema Definition

| Column Header | Data Type | Required | Allowed Values / Range | Description |
|---------------|-----------|:--------:|------------------------|-------------|
| `zone_id` | String | Yes | `Z-01` to `Z-99` | Unique alphanumeric identifier for the plot |
| `zone_name` | String | Yes | Any text | Human-readable plot label |
| `grid_row` | Integer | Yes | $0 \le \text{row} < 50$ | 0-indexed row position in the farm grid |
| `grid_col` | Integer | Yes | $0 \le \text{col} < 50$ | 0-indexed column position in the farm grid |
| `elevation_m` | Float | Yes | $-10.0$ to $2500.0$ | Elevation in meters (governs 2D gravity drainage) |
| `area_m2` | Float | Yes | $> 0$ (e.g. $500.0$) | Surface area of the cultivation zone |
| `crop_type` | String | Yes | `Tomato`, `Strawberry`, `Lettuce`, `Maize`, `Coffee`, `Bell_Pepper` | Crop profile setting root depth, $K_c$, and $GDD$ |
| `soil_type` | String | Yes | `sandy_loam`, `loam`, `clay_loam`, `silt_loam` | Soil texture setting field capacity and wilting point |
| `slope_deg` | Float | No | $0.0$ to $45.0$ | Surface gradient slope angle |
| `initial_moisture_pct` | Float | No | $5.0$ to $55.0$ | Initial volumetric water content |
| `initial_ph` | Float | No | $4.0$ to $9.0$ | Baseline soil pH |
| `initial_n_mg_kg` | Float | No | $0.0$ to $300.0$ | Available soil Nitrogen |
| `initial_p_mg_kg` | Float | No | $0.0$ to $150.0$ | Available soil Phosphorus |
| `initial_k_mg_kg` | Float | No | $0.0$ to $250.0$ | Available soil Potassium |
| `shade_pct` | Float | No | $0.0$ to $100.0$ | Overhead shade net deployment |
| `rain_cover_pct` | Float | No | $0.0$ to $100.0$ | Retractable rain shelter coverage |
| `mulch_active` | Boolean | No | `True`, `False` | Presence of surface organic mulch |
| `irrigation_method` | String | No | `drip`, `sprinkler`, `mist`, `flood`, `flush` | Default irrigation hardware installed |

### Example Baseline Map (`config/maps/default_farm_map.csv`)
```csv
zone_id,zone_name,grid_row,grid_col,elevation_m,area_m2,crop_type,soil_type,slope_deg,initial_moisture_pct,initial_ph,initial_n_mg_kg,initial_p_mg_kg,initial_k_mg_kg,shade_pct,rain_cover_pct,mulch_active,irrigation_method
Z-01,North Valley 1,0,0,12.5,500,Tomato,loam,1.5,28.5,6.4,120,45,110,0.0,0.0,False,drip
Z-02,North Valley 2,0,1,11.8,500,Strawberry,sandy_loam,2.0,26.0,6.2,110,40,95,0.0,0.0,True,drip
Z-03,Mid Ridge East,1,0,15.2,600,Bell_Pepper,loam,3.5,27.0,6.5,130,50,115,0.0,0.0,False,drip
Z-04,Mid Ridge West,1,1,14.0,600,Lettuce,silt_loam,1.0,30.0,6.6,140,55,125,0.0,0.0,False,sprinkler
Z-05,South Terrace 1,2,0,18.0,750,Maize,clay_loam,4.5,25.0,6.3,150,60,130,0.0,0.0,False,sprinkler
Z-06,South Terrace 2,2,1,16.5,750,Coffee,loam,5.0,29.0,6.1,135,48,120,0.0,0.0,True,drip
```

---

## Cloud Deployment & DevOps

### Docker & Docker Compose
The platform provides a production Docker build (`Dockerfile`) packaging the Streamlit UI, FastAPI service, and simulation core, with two Compose profiles at the repository root:

- **Local Development (`docker-compose.yml`)**:
  ```bash
  docker compose up -d --build
  ```
- **Azure VM Production (`compose.azure.yml`, loopback-bound `127.0.0.1` ports + internal Mosquitto)**:
  ```bash
  docker compose -f compose.azure.yml up -d --build
  ```

Services exposed:
- **Streamlit Dashboard**: `http://localhost:8501`
- **FastAPI / FaaS Ingestion**: `http://localhost:8080/docs` (in Compose) or `http://localhost:8000/docs` (standalone `uvicorn`)
- **Eclipse Mosquitto MQTT**: `localhost:1883` (internal Docker network in `compose.azure.yml`)

For step-by-step Azure VM deployment (SSH tunnel & Azure Portal) and IoT/MQTT/FaaS pipeline integration notes, see [`docs/PROJECT_GUIDE.md`](docs/PROJECT_GUIDE.md).

---

### Kubernetes & Knative Serverless

Deploy to any Kubernetes cluster (GKE, EKS, Minikube, or K3s):

```bash
# 1. Apply core deployments (Dashboard & MQTT broker)
kubectl apply -f deploy/k8s/deployments.yaml

# 2. Deploy Knative FaaS Service (Scale-to-Zero serverless ingestion)
kubectl apply -f deploy/k8s/knative-faas.yaml

# Verify running pods
kubectl get pods -n virtual-farm
```

---

### Terraform Google Cloud IaC

Automate Google Cloud Platform infrastructure provisioning including Google Kubernetes Engine (GKE), Google Artifact Registry, and Cloud SQL:

```bash
cd deploy/terraform

# Initialize Terraform providers
terraform init

# Plan infrastructure deployment
terraform plan -out=tfplan.binary

# Apply configuration to GCP
terraform apply tfplan.binary
```

---

## Academic Report & Deliverables

This repository includes a comprehensive, publication-grade academic report:

- **Location**: [`report/report.pdf`](report/report.pdf)
- **Length**: 16 Pages, 8 Full Chapters.
- **Visuals**: 6 high-resolution vector diagrams and benchmark graphs:
  1. *Fig 1: End-to-End Cloud-Native Edge-to-Cloud IoT Architecture*
  2. *Fig 2: Diurnal Adaptive Sensor Sampling Schedule vs Solar Cycle*
  3. *Fig 3: Cloud Cost & Ingestion Volume Analysis (FaaS vs IaaS)*
  4. *Fig 4: 2D Multi-Zone Topographic Elevation & Gravity Drainage*
  5. *Fig 5: Two-Layer Soil Water Balance & Actuator Response Curves*
  6. *Fig 6: Modern Obsidian Dark Operator Dashboard Wireframe*
- **Formatting**: Zero margin or table overflows, compliant with university academic standards.

---

## Contributors & Course Information

- **Course**: Cloud Computing (Điện toán đám mây)
- **Assignment Group**: **G1 - L01**
- **Git Branch**: `main`
- **Project Name**: Virtual Farm Lab (VML)

---

<p align="center">
  <b>Virtual Farm Lab</b> — Bridging Precision Biophysical Simulation with Cloud-Native Serverless Computing.
</p>
