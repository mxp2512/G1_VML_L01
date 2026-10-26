# ── Task A: Short-Lived Event Worker ──────────────────────────
# Optimized for fast cold-start (small image, minimal layers)
FROM python:3.11-slim AS task-a

WORKDIR /app

# Install deps first (cache layer)
COPY core_benchmark/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Copy only what's needed
COPY core_benchmark/ /app/core_benchmark/

ENV PYTHONPATH=/app
EXPOSE 8080

CMD ["uvicorn", "core_benchmark.task_a_event:app", \
     "--host", "0.0.0.0", "--port", "8080", "--log-level", "warning"]

# ── Task B: Long-Running Simulation ─────────────────────────
FROM python:3.11-slim AS task-b

WORKDIR /app

COPY core_benchmark/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY core_benchmark/ /app/core_benchmark/

ENV PYTHONPATH=/app
EXPOSE 8080

CMD ["uvicorn", "core_benchmark.task_b_sim:app", \
     "--host", "0.0.0.0", "--port", "8080", "--log-level", "warning"]
