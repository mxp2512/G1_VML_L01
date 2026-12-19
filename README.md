# Virtual Farm Lab (VML)

**Nền tảng Mô phỏng Nông nghiệp Thông minh & Hệ thống IoT Cloud Đa người dùng**  
Đồ án Môn học Điện toán Đám mây (`CO3141 – L01 – Nhóm 4`) · GVHD: **Nguyễn Quang Hùng**

[![Python 3.12](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit%206%20Tabs-FF4B4B.svg?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![FastAPI](https://img.shields.io/badge/API-FastAPI%20%2B%20MQTT%202.0-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite WAL](https://img.shields.io/badge/Storage-SQLite%202--Tier%20(WAL)-003B57.svg?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Docker Compose](https://img.shields.io/badge/Deploy-Docker%20Compose%20(Azure%20VM)-2496ED.svg?logo=docker&logoColor=white)](compose.azure.yml)
[![Tests](https://img.shields.io/badge/Tests-46%2F46%20Verified-16A34A.svg)](#4-kiểm-thử-tự-động-46-test-cases)

---

## Tổng quan

**Virtual Farm Lab (VML)** mô phỏng vòng đời nông học rời rạc theo bước thời gian `dt = 10 phút`, kết hợp thu thập cảm biến thích ứng ngày/đêm, truyền tin MQTT, API phân tích sự kiện FastAPI và lưu trữ đa người dùng SQLite 2 tầng (Zone RBAC), được đóng gói bằng **Docker Compose** và triển khai trên **Microsoft Azure Linux VM**.

---

## Tính năng Chính

1. **Lõi Mô phỏng Nông học (`src/simulation/`)**:
   - **Vi khí hậu:** Áp suất hơi bão hòa Tetens (`VPD`), bốc thoát hơi nước chuẩn **FAO-56 Penman-Monteith (`ET₀`)**, tiến hóa mây/gió Ornstein–Uhlenbeck và **6 kịch bản khí hậu Việt Nam** (`normal`, `drought`, `heavy_rain`, `heat_wave`, `cold_snap`, `sensor_fault_storm`).
   - **Thủy văn Đất 2 lớp & Địa hình 2D:** 5 loại đất (`loam`, `sandy_loam`, `clay_loam`, `silt_loam`, `peat`), thấm tầng rễ 300 mm, thoát nước sâu và chảy tràn địa hình giữa các ô lân cận (`65%`).
   - **Dinh dưỡng & Sinh lý Cây trồng:** Chu trình `N–P–K`, đường cong khóa dinh dưỡng theo `pH`, độ mặn `EC`, hấp thu theo nhiệt độ `Q10`, **9 giống cây** (`Tomato`, `Lettuce`, `Strawberry`, `Coffee`, `BellPepper`, `Cucumber`, `RicePaddy`, `Melon`, `Herbs`), `GDD` 4 pha, hệ số cây trồng `Kc` động và chỉ số bệnh nấm *Botrytis*.
   - **17 Lệnh Điều khiển & Khắc phục 1 Chạm:** Tưới (`drip`, `sprinkler`, `mist`, `flood`, `flushing`), ngắt tưới, xả úng, nạp hồ chứa `50.000L`, bón phân 5 công thức NPK, chỉnh `pH`, rửa mặn, phun thuốc nấm và 9 thiết bị che chắn/vi khí hậu; tự tính định lượng theo diện tích (`area_m2`) và giống cây từng ô.

2. **87 Kênh Cảm biến Ảo & Lấy mẫu Thích ứng (`src/sensors/`)**:
   - **6 kênh trạm thời tiết:** Nhiệt độ không khí, `RH`, `VPD`, `PAR`, tốc độ gió, lượng mưa.
   - **9 kênh × 9 ô đất (`Z-01..Z-09`):** `soil_moisture`, `soil_temperature`, `local_air_temp`, `local_vpd`, `nitrogen`, `phosphorus`, `potassium`, `soil_ph`, `soil_ec`.
   - **Nhiễu & 4 trạng thái lỗi:** Nhiễu Gaussian + trôi hiệu chuẩn (`drift`); hỗ trợ tiêm lỗi `OK`, `HIGH_NOISE`, `MISSING_PACKET`, `STUCK_AT_FAULT`.
   - **Lấy mẫu thích ứng ngày/đêm:** Ban ngày (`06:00–18:00`) 10 phút, chiều (`18:00–22:00`) 30 phút, ban đêm (`22:00–06:00`) 60 phút — giảm từ `144` xuống **`88` mẫu/ô/ngày** (**tiết kiệm `38,9%`** lưu lượng truyền & pin).

3. **Truyền tin MQTT & FastAPI Event API (`src/communication/`, `src/api/`)**:
   - **Eclipse Mosquitto 2.0:** Chạy container nội bộ cổng `:1883`, tự gắn hậu tố ngẫu nhiên 6 ký tự vào `MQTT_CLIENT_ID` chống đụng độ phiên, tự chuyển sang `LOCAL_BUS_FALLBACK` khi mất broker.
   - **FastAPI REST (`vfl-faas-api :8080` nội bộ):** Cung cấp `/health`, `/state`, `/step`, `/action`, `/map/upload-csv` và `/faas/telemetry-ingest`; `TelemetryConsumer` lọc sự kiện ẩm đất `< 22%` kết hợp `Cooldown(60 phút)` và bỏ qua gói lỗi (`MISSING_PACKET`, `STUCK_AT_FAULT`).

4. **CSDL Đa người dùng SQLite 2 Tầng & Phân quyền Zone RBAC (`src/storage/`)**:
   - **Tầng 1 — [`data/system.db`](src/storage/system_db.py) (3 bảng):** `users` (băm `PBKDF2-SHA256` 200.000 vòng + salt 16 byte), `farms` (mã `VFL-XXXXXX` lọc regex chống path traversal), `farm_permissions` (mô hình **Multi-owner** với 3 vai trò `admin` / `operator` / `viewer` theo `allowed_zones`).
   - **Tầng 2 — [`data/farms/<FARM_ID>.db`](src/storage/farm_db.py) (5 bảng):** `farm_state` (snapshot toàn trạng thái kèm `version` nguyên tử), `farm_telemetry`, `zone_telemetry` (truy vấn cô lập theo từng ô), `faas_events`, `command_logs`.
   - **Điều phối an toàn ([`FarmManager`](src/storage/farm_manager.py)):** Khóa `threading.Lock` theo từng `farm_id` + `PRAGMA journal_mode=WAL`, đồng bộ nhẹ mỗi **2 giây** (`@st.fragment`), khôi phục nguyên trạng qua F5, đồng hồ múi giờ thực + tua `+1 Tuần / +1 Tháng`, và dọn log quá 30 ngày + `VACUUM`.

5. **Giao diện Streamlit 6 Phân hệ (`dashboard/app.py`)**:
   - **6 Tab:** `1. Overview` · `2. Farm Controls` · `3. Charts & Trends` (lọc phạm vi theo ô RBAC) · `4. Sensor Settings` · `5. Map Generator` (3 bố cục mẫu, dựng lưới `1×1` đến `6×6`, nhập/xuất `.csv`) · `6. Farm Admin & DB` (chia sẻ `Farm ID`, cấp/thu hồi quyền RBAC, dọn log 30 ngày & xóa farm).
   - **3 chế độ hiển thị** (**Hệ thống / Sáng / Tối Midnight Slate**) đồng bộ cả 7 biểu đồ Plotly và chuyển đổi song ngữ **Tiếng Việt ↔ English**.

---

## Cấu trúc Thư mục

```text
G1_VML_L01/
├── .gitignore                        # Ignore __pycache__, .venv, và /data/* (giữ lại data/.gitkeep)
├── .streamlit/
│   └── config.toml                   # Cấu hình giao diện Streamlit
├── Dockerfile                        # Image Python 3.12-slim cho Dashboard & FastAPI
├── compose.azure.yml                 # Docker Compose chính trên Azure VM (loopback + Mosquitto nội bộ)
├── docker-compose.yml                # Docker Compose đầy đủ để chạy thử trên máy local
├── requirements.txt                  # Thư viện Python cố định phiên bản
├── config/
│   ├── farm.yaml                     # Cấu hình mặc định nông trại
│   ├── sensors.yaml                  # Cấu hình ngưỡng & nhịp lấy mẫu cảm biến
│   ├── maps/
│   │   ├── default_farm_map.csv      # Bản đồ mẫu 9 ô (3×3) hỗn hợp
│   │   ├── greenhouse_hydro_farm.csv # Bản đồ nhà kính thủy canh (2×4)
│   │   └── highland_terraced_farm.csv# Bản đồ đồi dốc bậc thang (3×3)
│   └── scenarios/                    # 6 kịch bản khí hậu YAML (normal, drought, heavy_rain, heat_wave, cold_snap, sensor_fault_storm)
├── dashboard/
│   └── app.py                        # Web Dashboard Streamlit (6 Tab, 3 theme, song ngữ Việt–Anh)
├── data/
│   └── .gitkeep                      # Giữ thư mục data/ cho volume Docker & COPY trong Dockerfile
├── deploy/
│   └── mosquitto/mosquitto.conf      # Cấu hình Eclipse Mosquitto MQTT Broker (:1883)
├── docs/
│   ├── PROJECT_GUIDE.md              # Hướng dẫn triển khai Azure VM & kiến trúc pipeline IoT–MQTT–API
│   └── Update.md                     # Chi tiết kiến trúc SQLite 2 tầng, RBAC, đồng bộ 2s & dọn log 30 ngày
├── src/
│   ├── analytics/statistics.py       # Tính kinh tế lấy mẫu & cảnh báo nông học
│   ├── api/server.py                 # FastAPI REST & /faas/telemetry-ingest
│   ├── communication/                # mqtt_client.py, event_detector.py, faas_client.py, consumer.py
│   ├── sensors/                      # base.py, humidity.py, soil_moisture.py, temperature.py
│   ├── simulation/                   # farm.py, environment.py, soil.py, nutrient.py, crop.py, water.py, map_loader.py, scenario.py
│   ├── storage/                      # system_db.py, farm_db.py, farm_manager.py, repository.py
│   ├── utils/logger.py               # Ghi log hệ thống
│   └── main.py                       # CLI chạy mô phỏng headless & pipeline MQTT–API
└── tests/                            # 7 bộ kiểm thử tự động (46 test cases)
```

---

## Hướng dẫn Triển khai & Chạy nhanh

### 1. Triển khai trên Microsoft Azure VM (`compose.azure.yml`)

Stack production trên Ubuntu VM chạy 3 container (`vfl-dashboard`, `vfl-faas-api`, `vfl-mosquitto`), giữ `1883` nội bộ và `8080`/`8501` trên loopback mặc định:

```bash
docker compose -f compose.azure.yml up -d --build
```

- Khi cần mở riêng cổng `8501` để demo công cộng qua Azure NSG, tạo `compose.http.override.yml` và chạy kèm theo hướng dẫn chi tiết tại [`docs/PROJECT_GUIDE.md`](docs/PROJECT_GUIDE.md).

### 2. Chạy thử trên Máy Local bằng Docker Compose (`docker-compose.yml`)

```bash
docker compose up -d --build
```

- **Dashboard Streamlit:** `http://localhost:8501`
- **FastAPI Docs:** `http://localhost:8080/docs`
- **Mosquitto MQTT Broker:** `localhost:1883`

### 3. Chạy Trực tiếp bằng Python (`venv`)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Chạy Web Dashboard
PYTHONPATH=src streamlit run dashboard/app.py

# Hoặc chạy FastAPI & CLI kịch bản hạn hán 24h (144 bước)
PYTHONPATH=src uvicorn api.server:app --host 0.0.0.0 --port 8000
PYTHONPATH=src python3 -m main --scenario drought --steps 144 --faas-url http://127.0.0.1:8000
```

### 4. Kiểm thử Tự động (46 Test Cases)

```bash
# Chạy 22 pytest cho Lõi mô phỏng, SQLite 2 tầng RBAC & MQTT
PYTHONPATH=src pytest -v tests/test_multi_tenant_db.py tests/test_simulation.py tests/test_mqtt_client.py

# Chạy 24 test độc lập cho Pipeline IoT – MQTT – FastAPI
PYTHONPATH=src python3 tests/test_event_detector.py
PYTHONPATH=src python3 tests/test_faas_client.py
PYTHONPATH=src python3 tests/test_consumer.py
PYTHONPATH=src python3 tests/test_repository_faas.py
```

Xem thêm chi tiết các cập nhật kiến trúc SQLite 2 tầng tại [`docs/Update.md`](docs/Update.md).

### 5. Chế độ Cloud-Native Scalable (PostgreSQL + Redis + Redpanda/Kafka + Auto-scale)

Bên cạnh chế độ SQLite 2 tầng gọn nhẹ (`compose.azure.yml`), mã nguồn hỗ trợ mở rộng ngang nhiều replica:

- **Tầng API stateless (`src/api/server.py`):** Hỗ trợ `VFL_ENABLE_MQTT=0`, gắn header `X-VFL-Replica`, thêm `/ready`, `/metrics`, `/metrics/prometheus`, `/faas/telemetry-batch` (tối đa 500 sự kiện/lần) và `/map/validate-csv` (kiểm tra dataset CSV stateless).
- **Tầng dữ liệu dùng chung (`DATABASE_URL` & `REDIS_URL`):** `FarmManager` tự động chuyển sang **PostgreSQL** (`PostgresSystemDB`, `PostgresFarmDB`) và **Redis** (`RedisCoordinator`: khóa phân tán, cache sync meta/RBAC, Pub/Sub và `RedisCooldown` chống gọi trùng giữa nhiều worker) mà giữ nguyên toàn bộ giao diện cũ.
- **Tầng Streaming chịu tải cao:** `src/communication/mqtt_kafka_bridge.py` (`farm/+/telemetry` → Redpanda/Kafka 6 partitions), `src/communication/stream_worker.py` (consumer group song song, gọi batch FaaS) và `src/simulation/fleet_publisher.py` (giả lập 100–500 nông trại đồng thời).
- **Triển khai & Thử tải:**

```bash
# 1. Chạy stack đa replica sau Nginx LB (3 API, 3 stream workers, 2 Dashboard)
docker compose -f compose.scalable.yml up -d --build

# 2. Hoặc triển khai auto-scale trên Azure Container Apps (1→10 API, 1→5 Dashboard)
ACR_NAME=<unique_acr> DEPLOY_POSTGRES=1 ./deploy/azure-container-apps/deploy_aca.sh

# 3. Giả lập Fleet IoT 200 nông trại đẩy MQTT / Kafka / HTTP
PYTHONPATH=src python3 -m simulation.fleet_publisher --farms 200 --duration 20 --target mqtt

# 4. Chạy Load Test (HTTP benchmark 100/300/500 VUs hoặc Locust headless)
python3 loadtest/run_benchmark.py --mode http --url http://127.0.0.1:8080 --users 100,300,500 --duration 15
locust -f loadtest/locustfile.py --host http://127.0.0.1:8080 --headless -u 300 -r 30 -t 30s

# 5. Kiểm thử tích hợp đa replica (tự chạy live PG+Redis nếu đặt biến môi trường)
PYTHONPATH=src pytest -v tests/test_scalable_cloud.py
```

---

## Tài liệu & Thành viên Thực hiện

- **Hướng dẫn Azure & Pipeline:** [`docs/PROJECT_GUIDE.md`](docs/PROJECT_GUIDE.md) · [`docs/Update.md`](docs/Update.md)

**Nhóm 4 | Lớp CO3141 – L01 | GVHD: Nguyễn Quang Hùng**

| STT | Họ và Tên | MSSV |
| :---: | :--- | :---: |
| 1 | Phan Nguyễn Ngọc Nhân | `2412433` |
| 2 | Nguyễn Đức Phương Nam | `2412173` |
| 3 | Bùi Huỳnh Xuân Phúc | `2412695` |
| 4 | Phan Lê Anh Huy | `2411249` |
