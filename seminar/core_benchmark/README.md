# core_benchmark — Serverless Benchmark Suite

Bộ công cụ benchmark cho seminar **Serverless Computing** và tái sử dụng cho dự án **Virtual Farm Lab**.

## Cấu trúc

```
core_benchmark/
├── physics_models.py    # Mô hình vật lý: đất, nhiệt độ, dinh dưỡng, ánh sáng
├── task_a_event.py      # Task A: Short-lived event (FaaS-friendly)
├── task_b_sim.py        # Task B: Long-running simulation (IaaS-friendly)
├── cost_model.py        # Mô hình chi phí FaaS vs IaaS
├── harness.py           # Benchmark runner: cold-start, latency, burst, sustained
├── visualize.py         # Vẽ biểu đồ cho seminar
├── run_all.py           # Entry point chạy 1 lệnh
├── requirements.txt     # Dependencies
├── Dockerfile           # Docker image cho Knative deploy
└── README.md            # (file này)
```

## Cài đặt

```bash
cd /path/to/BTL
pip install -r core_benchmark/requirements.txt
```

## Chạy

```bash
# Chạy đầy đủ benchmark + sinh biểu đồ
python -m core_benchmark.run_all

# Chạy nhanh (ít trials hơn)
python -m core_benchmark.run_all --quick

# Chỉ sinh biểu đồ từ data cũ
python -m core_benchmark.run_all --charts

# Chỉ xem tóm tắt chi phí
python -m core_benchmark.run_all --cost
```

## Chạy riêng từng task

```bash
# Task A (port 8501)
uvicorn core_benchmark.task_a_event:app --port 8501

# Task B (port 8502)
uvicorn core_benchmark.task_b_sim:app --port 8502
```

## Kết quả
- `results/latest.json` — Raw benchmark data
- `charts/*.png` — Biểu đồ cho slide seminar

## Tái sử dụng cho VML Project
Module `physics_models.py` chứa các hàm thuần (pure functions) có thể import trực tiếp:

```python
from core_benchmark.physics_models import (
    SoilState, EnvironmentInput, step, run_simulation,
    temperature_at_tick, light_intensity, compute_moisture,
)
```
