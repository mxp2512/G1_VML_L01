# Virtual Farm Lab — Cloud-Native IoT Smart Agriculture Platform

Virtual Farm Lab is a comprehensive, modular Python platform for simulating smart agriculture physics, adaptive IoT sensor sampling, MQTT edge-to-cloud telemetry, FaaS serverless ingestion, custom 2D topographic farm maps, and interactive Google-inspired Material Design 3 farm operations.

## Architecture Overview

- `src/simulation/`:
  - `environment.py`: Diurnal atmospheric engine, FAO-56 Penman-Monteith reference evapotranspiration ($ET_0$), Tetens saturation vapor pressure and Vapor Pressure Deficit ($VPD$), Magnus dew point, Ornstein-Uhlenbeck wind/cloud processes, and greenhouse microclimate modifiers.
  - `soil.py`: Multi-zone two-layer soil water balance (`surface_moisture_pct`, `root_zone_moisture_pct`), infiltration, gravitational percolation drainage, topographic downhill surface runoff across 2D grid neighbors, and soil thermal inertia.
  - `nutrient.py`: Macronutrient dynamics ($N, P, K$ in mg/kg), Gaussian pH nutrient lock-out availability curve, mineralization, leaching during heavy percolation, and electrical conductivity ($EC$ in dS/m) salinity model.
  - `water.py`: Multi-mode irrigation engine (`drip`, `sprinkler`, `mist`, `flood`, `flush`), reservoir storage, rainfall harvesting, and salinity leaching efficiency.
  - `crop.py`: Growing Degree Days ($GDD$), 5 phenological stages, dynamic crop coefficient ($K_c$), leaf wetness duration, Botrytis/fungal disease risk index, and composite health score.
  - `map_loader.py`: CSV parser, serializer, and procedural template generator (`standard_6zone`, `terraced_hillside`, `hydro_greenhouse`) for custom 2D grid layouts.
  - `scenario.py`: Weather scenario presets (`normal`, `drought`, `heavy_rain`, `heat_wave`, `cold_snap`, `sensor_fault_storm`) and custom multi-event timeline schedules.
  - `farm.py`: Master `FarmSimulation` coordinator integrating environment, 2D soil/nutrient/crop grid, 14+ physical actuator controls, and rule-based closed-loop autopilot.
- `src/sensors/`:
  - `base.py`: `BaseSensor` with Gaussian noise, calibration bias, linear drift, fault injection (`dropout`, `spike`, `stuck`, `high_noise`), and `AdaptiveSamplingPolicy` (10-min morning/daytime `06:00–18:00`, 30-min evening `18:00–22:00`, 60-min night `22:00–06:00`, plus event-driven delta triggers).
  - `temperature.py`, `humidity.py`, `soil_moisture.py`: Specialized IoT sensors and `AdaptiveSensorSuite` coordinator.
- `src/communication/`:
  - `mqtt_client.py`: Dual-mode MQTT v5 / paho-mqtt publisher and subscriber with automatic in-memory broker fallback and topic routing (`farm/{id}/sensors/{zone}/{metric}`, `farm/{id}/actuators/{cmd}`).
- `src/storage/`:
  - `repository.py`: Thread-safe SQLite time-series persistence (`environment_telemetry`, `zone_telemetry`, `sensor_samples`, `actuator_logs`, `faas_invocations`) + CSV/JSON export.
- `src/analytics/`:
  - `statistics.py`: Agronomic KPI engine, anomaly detection, Water Use Efficiency ($WUE$), Nutrient Use Efficiency ($NUE$), and Serverless FaaS vs. Always-On IaaS cost & cold-start analyzer.
- `src/api/`:
  - `server.py`: REST API and Serverless `/faas/ingest` HTTP endpoint.
- `dashboard/`:
  - `app.py`: Google Cloud Console / Material Design 3 interactive Streamlit & Plotly dashboard with 5 workspaces (Overview, Action Center, Map Studio, Adaptive Sensor Lab, Cloud Architecture).
- `deploy/`:
  - `Dockerfile`, `docker-compose.yml`, `deploy/mosquitto/mosquitto.conf`, `deploy/k8s/deployments.yaml`, `deploy/k8s/knative-faas.yaml`, `deploy/terraform/`.

## Running the Platform

### Launch Interactive Dashboard
```bash
PYTHONPATH=src streamlit run dashboard/app.py
```

### Run Headless Simulation & API
```bash
PYTHONPATH=src python3 -m main --steps 144 --scenario normal
```

### Run Tests
```bash
PYTHONPATH=src pytest -v tests/test_simulation.py
```

## Full Documentation
Refer to `report/report.pdf` for complete line-by-line architectural documentation, mathematical derivations, simulation benchmarks, cloud deployment instructions, and user manual.
