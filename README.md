# Virtual Farm Lab — Cloud Computing & Smart Agriculture Simulation (G1 - L01)

Complete implementation of the **Virtual Farm Lab** IoT, FaaS Adaptive Telemetry, World-Standard Environmental & Agronomic Simulation, Interactive Map Studio, and Google Cloud Material Dashboard.

## Quick Start

### 1. Run Google Material Dashboard (Interactive UI + Map Studio + FaaS Analytics)
```bash
cd virtual-farm-lab
PYTHONPATH=src streamlit run dashboard/app.py
```

### 2. Run Headless CLI Simulation + Adaptive Sampling + REST/FaaS Server
```bash
cd virtual-farm-lab
PYTHONPATH=src python3 -m main --steps 144 --scenario normal
```

### 3. Run Automated Unit & Integration Tests
```bash
cd virtual-farm-lab
PYTHONPATH=src pytest -v tests/test_simulation.py
```

### 4. Documentation & Full Engineering Report
See `report/report.pdf` (and root `report.pdf`) for the complete 8-chapter academic and engineering documentation covering:
- Detailed code explanations (all modules, classes, and methods)
- FAO-56 Penman-Monteith $ET_0$, Tetens $VPD$, and Multi-Layer Soil/Nutrient/Crop Physics
- Adaptive Diurnal Sensor Sampling (10-minute morning/daytime vs. 30/60-minute evening/nighttime) & FaaS Economics
- CSV Farm Map Specification (`config/maps/*.csv`) & Interactive Map Studio
- Complete Farm Actuator Controls & Closed-Loop Autopilot
- Cloud Deployment Guide (Docker Compose, Kubernetes, Knative Serverless, GCP Terraform)
