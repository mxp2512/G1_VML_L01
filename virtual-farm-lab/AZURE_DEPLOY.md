# Triển khai Virtual Farm Lab trên Azure VM (`vfl-demo-vm`)

Hướng dẫn chạy lại và kiểm thử stack trên Azure VM (`Ubuntu`) bằng `compose.azure.yml`.

## 1. Kiến trúc bảo mật trên VM
- **Mosquitto (`mosquitto`):** Chỉ chạy nội bộ trong mạng Docker (`expose: 1883`), **không** mở cổng ra Internet.
- **FastAPI (`vfl-faas-api`):** Chỉ lắng nghe loopback `127.0.0.1:8080`.
- **Streamlit Dashboard (`vfl-dashboard`):** Chỉ lắng nghe loopback `127.0.0.1:8501`.
- **Tránh trùng MQTT Client ID:** `MQTTClient` đọc prefix `MQTT_CLIENT_ID` và tự gắn hậu tố ngẫu nhiên 6 ký tự cho mỗi kết nối/session.

## 2. Chạy trên Azure VM (sau khi cài Docker & Compose v2)

```bash
git clone https://github.com/mxp2512/G1_VML_L01.git
cd G1_VML_L01/virtual-farm-lab
git log -1 --oneline

docker compose -f compose.azure.yml up -d --build
docker compose -f compose.azure.yml ps
```

Kiểm tra cổng lắng nghe trên VM (không được thấy `0.0.0.0:1883` hay `0.0.0.0:8501`):

```bash
ss -tlnp | grep -E "8501|8080|1883"
```

## 3. Mở Dashboard qua SSH Tunnel từ máy cá nhân

```bash
ssh -N \
  -L 8501:127.0.0.1:8501 \
  -L 8080:127.0.0.1:8080 \
  -i ~/.ssh/vfl_devops2 devops2@85.211.243.32
```

Sau đó mở trình duyệt tại:
- Dashboard: `http://localhost:8501`
- FastAPI Docs: `http://localhost:8080/docs`

## 4. Lệnh kiểm thử nhanh trên VM

```bash
# 1. FastAPI health & FaaS ingest
curl -i http://127.0.0.1:8080/health
curl -s -X POST http://127.0.0.1:8080/faas/telemetry-ingest \
  -H "Content-Type: application/json" \
  -d '{"zone_id":"Z-01","soil_moisture_pct":18.2,"air_temp_c":34.5}'

# 2. Theo dõi MQTT telemetry trong mạng Docker
docker compose -f compose.azure.yml exec mosquitto \
  mosquitto_sub -h localhost -p 1883 -t '#' -v

# 3. Chạy luồng hạn hán CLI dùng Mosquitto & FastAPI trong mạng Docker
docker compose -f compose.azure.yml run --rm \
  -e MQTT_BROKER_HOST=mosquitto \
  -e FAAS_URL=http://vfl-faas-api:8080 \
  vfl-faas-api \
  python -m main --scenario drought --steps 144 --faas-url http://vfl-faas-api:8080
```

## 5. Dừng stack / Tiết kiệm chi phí
- Dừng container: `docker compose -f compose.azure.yml down`
- Khi không demo, nhờ quản trị Azure **Stop (Deallocate)** VM `vfl-demo-vm` trên Azure Portal để tránh phát sinh phí compute theo giờ.
