# core_benchmark — Serverless Benchmark Suite for Virtual Farm Lab
# Seminar: Serverless Computing (Knative vs Always-On)
#
# Modules:
#   physics_models  - Reusable VFL physics (soil moisture, temperature, nutrients)
#   task_a_event    - Short-lived event handler (FastAPI service)
#   task_b_sim      - Long-running continuous simulation (FastAPI service)
#   cost_model      - FaaS vs IaaS pricing calculator
#   harness         - Benchmark runner: cold-start, burst, sustained load
#   visualize       - Plot results (latency, cost crossover, resource usage)
