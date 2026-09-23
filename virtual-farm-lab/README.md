# virtual-farm-lab

Virtual Farm Lab is a modular educational Python project for simulating farm and IoT concepts.
This initial version provides only a clean project skeleton that can be extended later with MQTT,
storage, analytics, dashboard features, machine learning, Docker, and cloud deployment.

## Current architecture

- `src/simulation`: core farm simulation domain placeholders
- `src/sensors`: sensor abstraction and simple sensor placeholders
- `src/communication`: communication layer placeholder (future MQTT integration)
- `src/storage`: storage/repository placeholder
- `src/analytics`: basic analytics utilities placeholder
- `src/utils`: shared utilities (logging)
- `dashboard`: dashboard entry point placeholder
- `config`: farm, sensors, and scenario configuration files

## Directory structure

```text
virtual-farm-lab/
├── README.md
├── requirements.txt
├── .gitignore
├── config/
│   ├── farm.yaml
│   ├── sensors.yaml
│   └── scenarios/
├── src/
│   ├── main.py
│   ├── simulation/
│   │   ├── __init__.py
│   │   ├── environment.py
│   │   ├── soil.py
│   │   ├── water.py
│   │   ├── nutrient.py
│   │   ├── scenario.py
│   │   └── farm.py
│   ├── sensors/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── temperature.py
│   │   ├── humidity.py
│   │   └── soil_moisture.py
│   ├── communication/
│   │   ├── __init__.py
│   │   └── mqtt_client.py
│   ├── storage/
│   │   ├── __init__.py
│   │   └── repository.py
│   ├── analytics/
│   │   ├── __init__.py
│   │   └── statistics.py
│   └── utils/
│       ├── __init__.py
│       └── logger.py
├── dashboard/
│   └── app.py
├── data/
├── tests/
├── docs/
├── report/
└── slides/
```

## Setup

### 1) Create a virtual environment

```bash
python -m venv .venv
source .venv/bin/activate   # Linux/macOS
# .venv\Scripts\activate    # Windows PowerShell
```

### 2) Install requirements

```bash
pip install -r requirements.txt
```

## Run the initial project

From `virtual-farm-lab/`:

```bash
PYTHONPATH=src python -m main
```

This runs a minimal demo with placeholder modules and no production IoT functionality yet.
