FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY config /app/config
COPY src /app/src
COPY dashboard /app/dashboard
COPY data /app/data

ENV PYTHONPATH=/app/src
ENV MQTT_BROKER_HOST=mosquitto
ENV MQTT_BROKER_PORT=1883

EXPOSE 8501 8080

CMD ["streamlit", "run", "dashboard/app.py", "--server.port=8501", "--server.address=0.0.0.0"]
