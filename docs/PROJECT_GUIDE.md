# Hướng Dẫn Dự Án — Virtual Farm Lab (VML)

Tài liệu tổng hợp hướng dẫn triển khai **Virtual Farm Lab** trên Azure VM (Docker Compose), kiến trúc & tích hợp đường ống dữ liệu **IoT – MQTT – FaaS**, kết quả thực nghiệm và câu hỏi vấn đáp trọng tâm.

> Toàn bộ lệnh trong tài liệu này chạy trực tiếp từ thư mục gốc repository (`G1_VML_L01/`).

---

## Mục lục

- [Phần 1: Triển khai Project trên Azure VM (`compose.azure.yml`)](#phần-1-triển-khai-project-trên-azure-vm-composeazureyml)
  - [1.1. Thông tin hạ tầng & kiến trúc bảo mật](#11-thông-tin-hạ-tầng--kiến-trúc-bảo-mật)
  - [1.2. Chuẩn bị VM lần đầu](#12-chuẩn-bị-vm-lần-đầu)
  - [1.3. Khởi chạy stack bằng `compose.azure.yml`](#13-khởi-chạy-stack-bằng-composeazureyml)
  - [1.4. Lệnh kiểm thử nhanh trên VM](#14-lệnh-kiểm-thử-nhanh-trên-vm)
  - [1.5. Dừng stack & Checklist chống phát sinh phí Azure](#15-dừng-stack--checklist-chống-phát-sinh-phí-azure)
  - [1.6. Ghi chú về các manifest K8s / Knative](#16-ghi-chú-về-các-manifest-k8s--knative)
- [Phần 2: Kiến trúc & Tích hợp Đường ống IoT – MQTT – FaaS (Member 2)](#phần-2-kiến-trúc--tích-hợp-đường-ống-iot--mqtt--faas-member-2)
  - [2.1. Sơ đồ luồng dữ liệu khép kín](#21-sơ-đồ-luồng-dữ-liệu-khép-kín)
  - [2.2. Các module mã nguồn chính](#22-các-module-mã-nguồn-chính)
  - [2.3. Hợp đồng giao diện giữa các module](#23-hợp-đồng-giao-diện-giữa-các-module)
  - [2.4. Cấu hình, cách chạy & lưu ý vận hành](#24-cấu-hình-cách-chạy--lưu-ý-vận-hành)
- [Phần 3: Kết quả Thực nghiệm & Câu hỏi Vấn đáp (Member 2)](#phần-3-kết-quả-thực-nghiệm--câu-hỏi-vấn-đáp-member-2)
  - [3.1. Kết quả kiểm thử đơn vị & thực nghiệm kịch bản hạn hán](#31-kết-quả-kiểm-thử-đơn-vị--thực-nghiệm-kịch-bản-hạn-hán)
  - [3.2. Công thức cảm biến ảo & Adaptive Sampling](#32-công-thức-cảm-biến-ảo--adaptive-sampling)
  - [3.3. Bộ câu hỏi vấn đáp (Q&A) trọng tâm](#33-bộ-câu-hỏi-vấn-đáp-qa-trọng-tâm)

---

## Phần 1: Triển khai Project trên Azure VM (`compose.azure.yml`)

### 1.1. Thông tin hạ tầng & kiến trúc bảo mật

- **Hạ tầng VM:** `vfl-demo-vm` | **Resource group:** `rg-vfl-demo` | **Region:** `Malaysia West` | **Public IP:** `85.211.243.32`
- **Repository:** `https://github.com/mxp2512/G1_VML_L01.git` (nhánh `main`)
- **Kiến trúc bảo mật mặc định trong `compose.azure.yml`:**
  - **Mosquitto (`mosquitto`):** Chỉ chạy nội bộ trong mạng Docker (`expose: 1883`), **không** mở cổng ra Internet.
  - **FastAPI (`vfl-faas-api`):** Chỉ lắng nghe loopback `127.0.0.1:8080`.
  - **Streamlit Dashboard (`vfl-dashboard`):** Chỉ lắng nghe loopback `127.0.0.1:8501`.
  - **Tránh trùng MQTT Client ID:** `MQTTClient` đọc prefix từ `MQTT_CLIENT_ID` và tự động gắn hậu tố ngẫu nhiên 6 ký tự cho mỗi kết nối/session.

> **Cách chạy lệnh trực tiếp trên Web Azure Portal (nếu không dùng SSH):**
> Vào [https://portal.azure.com](https://portal.azure.com) → mở `vfl-demo-vm` → tab **Overview** đảm bảo trạng thái là **`Running`** (nếu `Stopped` thì bấm **Start**). Sau đó vào menu trái **Operations → Run command → RunShellScript** để dán lệnh và bấm **Run**.
> *(Nếu Run command bị giới hạn theo vùng, mở **Azure Cloud Shell `>_`** trên Portal và bọc lệnh trong `az vm run-command invoke -g rg-vfl-demo -n vfl-demo-vm --command-id RunShellScript --scripts '...'`.)*

---

### 1.2. Chuẩn bị VM lần đầu

1. **Tạo GitHub Fine-grained PAT chỉ đọc (nếu repo ở chế độ Private):**
   - Vào GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   - Chọn **Only select repositories** → `mxp2512/G1_VML_L01`, quyền **Contents: Read-only**, thời hạn `7 days`, sau đó copy `<PAT_READONLY>`.

2. **Cài Docker Engine, Compose v2, Git và clone repo về `/opt/vfl/G1_VML_L01`:**

```bash
set -e
apt-get update
apt-get install -y ca-certificates curl git

if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
usermod -aG docker devops2 || true

mkdir -p /opt/vfl && cd /opt/vfl
if [ ! -d /opt/vfl/G1_VML_L01/.git ]; then
  git clone "https://x-access-token:<PAT_READONLY>@github.com/mxp2512/G1_VML_L01.git"
  cd /opt/vfl/G1_VML_L01
  # Xóa ngay token khỏi .git/config để không lưu bí mật trên VM
  git remote set-url origin https://github.com/mxp2512/G1_VML_L01.git
else
  cd /opt/vfl/G1_VML_L01
  git pull origin main
fi

docker --version && docker compose version
git log -1 --oneline
```

---

### 1.3. Khởi chạy stack bằng `compose.azure.yml`

#### Phương án A (Khuyên dùng — Bảo mật qua SSH Tunnel)

Chạy trên Azure VM:

```bash
cd /opt/vfl/G1_VML_L01
docker compose -f compose.azure.yml up -d --build
docker compose -f compose.azure.yml ps
```

Mở SSH Tunnel từ máy cá nhân:

```bash
ssh -N \
  -L 8501:127.0.0.1:8501 \
  -L 8080:127.0.0.1:8080 \
  -i ~/.ssh/vfl_devops2 devops2@85.211.243.32
```

Truy cập trên trình duyệt máy cá nhân:
- **Dashboard:** `http://localhost:8501`
- **FastAPI Docs:** `http://localhost:8080/docs`

#### Phương án B (Mở tạm cổng `8501` trực tiếp qua Web Azure Portal)

Chỉ dùng khi thuyết trình cần truy cập trực tiếp `http://85.211.243.32:8501` mà không dùng SSH Tunnel. Tạo file override chỉ mở cổng `8501` (vẫn khóa `1883` và `8080` nội bộ):

```bash
set -e
cd /opt/vfl/G1_VML_L01

cat > compose.http.override.yml <<'EOF'
services:
  vfl-dashboard:
    ports: !override
      - "8501:8501"
EOF

docker compose -f compose.azure.yml -f compose.http.override.yml up -d --build
sleep 3
docker compose -f compose.azure.yml ps
ss -tlnp | grep -E "8501|8080|1883" || true
```

Sau đó mở cổng an toàn trên Azure Portal:
1. Vào `vfl-demo-vm` → **Networking → Network settings → Create port rule → Inbound port rule**.
2. Cấu hình:
   - **Source:** chọn **My IP address** *(hoặc IP máy thuyết trình `/32` — **KHÔNG** chọn `Any`, **KHÔNG** mở cổng `1883` hay `8080`)*.
   - **Destination port ranges:** `8501` | **Protocol:** `TCP` | **Action:** `Allow` | **Name:** `Allow-VFL-Dashboard-8501`.
3. Truy cập `http://85.211.243.32:8501`.

---

### 1.4. Lệnh kiểm thử nhanh trên VM

```bash
cd /opt/vfl/G1_VML_L01

# 1. Kiểm tra cổng lắng nghe (với Phương án A không được thấy 0.0.0.0:1883 hay 0.0.0.0:8501)
ss -tlnp | grep -E "8501|8080|1883" || true

# 2. Kiểm tra FastAPI health & FaaS telemetry ingest
curl -i http://127.0.0.1:8080/health && echo ""
curl -s -X POST http://127.0.0.1:8080/faas/telemetry-ingest \
  -H "Content-Type: application/json" \
  -d '{"zone_id":"Z-01","soil_moisture_pct":18.2,"air_temp_c":34.5}' && echo ""

# 3. Kiểm tra MQTT client_id và theo dõi telemetry nội bộ
docker compose -f compose.azure.yml logs --tail=20 mosquitto
# Hoặc subscribe trực tiếp:
# docker compose -f compose.azure.yml exec mosquitto mosquitto_sub -h localhost -p 1883 -t '#' -v

# 4. Chạy luồng hạn hán CLI dùng Mosquitto & FastAPI trong mạng Docker
docker compose -f compose.azure.yml run --rm \
  -e MQTT_BROKER_HOST=mosquitto \
  -e FAAS_URL=http://vfl-faas-api:8080 \
  vfl-faas-api \
  python -m main --scenario drought --steps 144 --faas-url http://vfl-faas-api:8080
```

---

### 1.5. Dừng stack & Checklist chống phát sinh phí Azure

```bash
cd /opt/vfl/G1_VML_L01
docker compose -f compose.azure.yml down
```

Sau khi demo/nghiệm thu xong:
1. **Xóa rule cổng `8501`** (`Allow-VFL-Dashboard-8501`) trong **Networking → Network settings** (nếu đã mở theo Phương án B).
2. **Thu hồi (Revoke) GitHub Token** chỉ đọc trên GitHub.
3. **Bấm nút `Stop` VM trên Azure Portal** (`vfl-demo-vm` → `Overview` → `Stop`) và chờ trạng thái chuyển sang **`Stopped (deallocated)`** để ngừng tính phí compute theo giờ.

---

### 1.6. Ghi chú về các manifest K8s / Knative

Nhóm triển khai chính bằng **Docker Compose** (`docker-compose.yml` cho local và `compose.azure.yml` cho Azure VM). Các manifest và script thử nghiệm Kubernetes / Knative / Terraform cũ vẫn được giữ nguyên để tham khảo tại `deploy/azure-seminar/`, `deploy/k8s/` và `deploy/terraform/`.

---

## Phần 2: Kiến trúc & Tích hợp Đường ống IoT – MQTT – FaaS (Member 2)

### 2.1. Sơ đồ luồng dữ liệu khép kín

```text
Farm.step() ──► AdaptiveSensorSuite.sample_farm()  ──► JSON Telemetry Payload
                                                             │
                                    MQTTClient.publish("telemetry", payload)
                                    (Mosquitto Broker hoặc LOCAL_BUS_FALLBACK)
                                                             │
                        ┌────────────────────────────────────┴────────────────────────────────┐
                        ▼                                                                     ▼
       [Lưu định kỳ: farm_telemetry]                                        TelemetryConsumer.on_telemetry()
                                                                                              │
                                                                              detect_events(payload, threshold=22.0)
                                                                                              │
                                                     ┌────────────────────────────────────────┴────────────────────────────┐
                                                     ▼                                                                     ▼
                                     SENSOR_FAULT (Missing/Stuck)                                     LOW_SOIL_MOISTURE (< 22%)
                                     → log.warning (không gọi FaaS)                                   → Cooldown(60 phút sim).allow()
                                                                                                                           │
                                                                                                   build_request_body() → call_faas()
                                                                                                   (HTTP POST /faas/telemetry-ingest)
                                                                                                                           │
                                                                                                       ┌───────────────────┴───────────────────┐
                                                                                                       ▼                                       ▼
                                                                                      Repository.add_faas_event()           Nếu TRIGGER_DRIP_IRRIGATION:
                                                                                      (bảng faas_events: đo RTT/exec)       - farm.apply_action("irrigate", 250L)
                                                                                                                            - publish("actuators/command")
                                                                                                                            - Repository.add_command_log()
```

Chỉ các tick có sự kiện bất thường mới kích hoạt FaaS; các tick bình thường chỉ lưu SQLite để giữ kiến trúc hướng sự kiện (event-driven / scale-to-zero).

---

### 2.2. Các module mã nguồn chính

| File mã nguồn | Chức năng chính |
| :--- | :--- |
| `src/sensors/base.py` & `src/sensors/soil_moisture.py` | Lớp `Sensor` và `AdaptiveSensorSuite`: quản lý cảm biến trạm thời tiết & từng phân khu (zone), lấy mẫu thích ứng ngày/đêm, hỗ trợ 4 trạng thái lỗi (`OK`, `HIGH_NOISE`, `MISSING_PACKET`, `STUCK_AT_FAULT`). |
| `src/communication/mqtt_client.py` | Bọc `paho-mqtt`, tự gắn hậu tố ngẫu nhiên cho `MQTT_CLIENT_ID`, tự chuyển về `LOCAL_BUS_FALLBACK` (gọi callback cùng tiến trình) nếu chưa kết nối được Mosquitto Broker. |
| `src/communication/event_detector.py` | `detect_events()` phát hiện vùng đất khô hạn (`< 22.0%`) hoặc cảm biến lỗi; lớp `Cooldown` chặn kích hoạt lặp trong `60` phút mô phỏng cho từng cặp `(zone_id, reason)`. |
| `src/communication/faas_client.py` | `build_request_body()` ánh xạ payload đa tầng sang schema `FaaSTelemetryEvent`; `call_faas()` gọi HTTP POST bằng `urllib` (không raise lỗi mạng), đo `http_rtt_ms`. |
| `src/communication/consumer.py` | `TelemetryConsumer` ghép toàn bộ pipeline: subscribe `telemetry` → lọc sự kiện → gọi FaaS → ghi `faas_events` / `command_logs` → tự động tưới `250L` khi nhận `TRIGGER_DRIP_IRRIGATION`. |
| `src/storage/repository.py` | Quản lý SQLite (3 bảng `farm_telemetry`, `faas_events`, `command_logs`) với `contextlib.closing` và xuất CSV. |
| `src/main.py` | CLI mô phỏng headless; hỗ trợ bật/tắt consumer thông qua cờ `--faas-url` (hoặc biến môi trường `FAAS_URL`). |

---

### 2.3. Hợp đồng giao diện giữa các module

#### A. Payload telemetry (`AdaptiveSensorSuite.sample_farm`)

```json
{
  "timestamp": "...",
  "sim_minute": 120,
  "sampling_interval_minutes": 10,
  "weather_station": {
    "air_temperature": {"measured_value": 28.4, "status": "OK"},
    "relative_humidity": {"measured_value": 65.0, "status": "OK"},
    "wind_speed": {"measured_value": 2.1, "status": "OK"},
    "solar_par": {"measured_value": 820.0, "status": "OK"},
    "rainfall": {"measured_value": 0.0, "status": "OK"}
  },
  "zones": {
    "Z-01": {
      "soil_moisture": {"measured_value": 21.5, "status": "OK"},
      "soil_ph": {"measured_value": 6.4, "status": "OK"},
      "soil_ec": {"measured_value": 1.2, "status": "OK"}
    }
  }
}
```

- `status`: `OK`, `HIGH_NOISE`, `MISSING_PACKET`, `STUCK_AT_FAULT` (`measured_value` có thể là `None` khi `MISSING_PACKET`).
- Cảm biến ở trạng thái `MISSING_PACKET` hoặc `STUCK_AT_FAULT` → phát sự kiện `SENSOR_FAULT` và **không** so ngưỡng độ ẩm để tránh báo hạn hán giả.

#### B. `event_detector.py` & `Cooldown`

- `detect_events(payload, moisture_threshold=22.0) -> list[dict]` trả về `{zone_id, reason, sensor_status, soil_moisture_pct, sim_minute, timestamp}`.
- `LOW_MOISTURE_THRESHOLD = 22.0` khớp trực tiếp với điều kiện `next_moisture < 22.0` trong endpoint `/faas/telemetry-ingest` (`src/api/server.py`).
- `Cooldown(minutes=60).allow(zone_id, reason, sim_minute)` tính theo **phút mô phỏng** (tự reset khi `sim_minute` nhỏ hơn lần gọi trước) và chỉ gọi sau khi chắc chắn sẽ bắn sự kiện.

#### C. Ánh xạ trường trong `faas_client.py`

- Đích mặc định: `INGEST_PATH = "/faas/telemetry-ingest"`, `DEFAULT_TIMEOUT_SEC = 10.0`.
- `call_faas(body, base_url=None, timeout=10.0, post=None)` trả về `{"ok": True, "result": {...}, "http_rtt_ms": float}` hoặc `{"ok": False, "error": str, "http_rtt_ms": float}`.

| Kênh trong Payload cảm biến | Trường trong Body API FaaS |
| :--- | :--- |
| `weather_station.air_temperature` | `air_temp_c` |
| `weather_station.relative_humidity` | `humidity_pct` |
| `weather_station.wind_speed` | `wind_speed_ms` |
| `weather_station.solar_par` | `solar_par_umol` |
| `weather_station.rainfall` | `rainfall_mm` |
| `zones[zid].soil_moisture` | `soil_moisture_pct` |
| `zones[zid].soil_ph` | `soil_ph` |
| `zones[zid].soil_ec` | `soil_ec_ds_m` |

#### D. Lược đồ SQLite (`src/storage/repository.py`)

1. **`farm_telemetry`**: Chuỗi thời gian môi trường và đất của toàn trang trại (do `main.py` ghi định kỳ; consumer không ghi trùng).
2. **`faas_events`**: Lịch sử kích hoạt FaaS gồm `timestamp`, `sim_minute`, `zone_id`, `trigger_reason`, `soil_moisture_pct`, `recommended_action`, `predicted_next_moisture_pct`, `faas_exec_ms`, `http_rtt_ms`, `success`. Hiệu giữa `http_rtt_ms` và `faas_exec_ms` ở lần gọi đầu tiên phản ánh độ trễ mạng / Cold Start.
3. **`command_logs`**: Lưu vết mọi lệnh điều khiển (`irrigate`, `fertilize`,...) kèm vùng mục tiêu và tham số.

---

### 2.4. Cấu hình, cách chạy & lưu ý vận hành

#### Biến môi trường

| Biến môi trường | Giá trị mặc định | Mô tả |
| :--- | :--- | :--- |
| `FAAS_URL` | `http://localhost:8000` (hoặc trống khi chạy `main.py`) | Base URL của FastAPI / FaaS ingest service |
| `MQTT_BROKER_HOST` | `localhost` (trong Docker: `mosquitto`) | Địa chỉ Mosquitto MQTT Broker |
| `MQTT_BROKER_PORT` | `1883` | Cổng TCP của Mosquitto |
| `MQTT_CLIENT_ID` | `vfl-client` | Prefix Client ID (tự gắn hậu tố ngẫu nhiên 6 ký tự) |

#### Chạy CLI mô phỏng & Consumer từ thư mục gốc

```bash
# 1. Chạy mô phỏng không bật FaaS consumer
PYTHONPATH=src python3 -m main --steps 144

# 2. Bật FastAPI server (terminal 1) & chạy kịch bản hạn hán khép kín (terminal 2)
PYTHONPATH=src uvicorn api.server:app --host 0.0.0.0 --port 8000
PYTHONPATH=src python3 -m main --scenario drought --steps 144 --faas-url http://127.0.0.1:8000

# 3. Chạy Consumer độc lập lắng nghe Mosquitto
PYTHONPATH=src python3 -m communication.consumer --faas-url http://127.0.0.1:8000 --db data/virtual_farm_lab.db
```

#### Chạy bộ kiểm thử đơn vị từ thư mục gốc

```bash
# Chạy toàn bộ test với pytest
PYTHONPATH=src pytest -v

# Hoặc chạy độc lập từng bộ test của pipeline IoT/MQTT/FaaS (không cần pytest)
python3 tests/test_repository_faas.py
python3 tests/test_event_detector.py
python3 tests/test_faas_client.py
python3 tests/test_consumer.py
```

#### Lưu ý & rủi ro đã biết

- **Vòng lặp hành động:** Chỉ publish lên `actuators/command` sẽ không tự thay đổi trạng thái vật lý trong `Farm`; `TelemetryConsumer` nhận callback `apply_action=farm.apply_action` để gọi trực tiếp `farm.apply_action("irrigate", {"liters": 250.0}, zone_id)` đồng thời publish và ghi `command_logs`.
- **Chặn đồng bộ trong `farm.step`:** Callback FaaS chạy đồng bộ theo `timeout` (10s); nếu mạng chậm có thể chuyển lời gọi HTTP sang worker thread riêng.
- **Mosquitto thật + callback cục bộ:** Khi có broker thật, `MQTTClient.publish()` vừa gọi callback nội bộ vừa có thể nhận lại bản tin từ broker; `Cooldown` đảm bảo FaaS không bị gọi lặp 2 lần, nhưng `stats["received"]` có thể tăng gấp đôi.
- **SQLite trên Windows:** Các hàm mới trong `repository.py` dùng `with closing(sqlite3.connect(...))` để đóng file handle sạch sẽ sau mỗi giao dịch.

---

## Phần 3: Kết quả Thực nghiệm & Câu hỏi Vấn đáp (Member 2)

### 3.1. Kết quả kiểm thử đơn vị & thực nghiệm kịch bản hạn hán

#### A. Bộ kiểm thử tự động (24 test cases — 100% PASSED)

- `tests/test_repository_faas.py` (5 test): Ghi/đọc bảng `faas_events`, `command_logs`, giới hạn bản ghi mới nhất và xóa sạch khi reset.
- `tests/test_event_detector.py` (7 test): Phát hiện độ ẩm thấp, bỏ qua gói `None` (`MISSING_PACKET`), chống báo hạn hán giả khi `STUCK_AT_FAULT`, và kiểm tra `Cooldown`.
- `tests/test_faas_client.py` (6 test): Ánh xạ trường cảm biến sang API FaaS và chịu lỗi khi mất kết nối mạng.
- `tests/test_consumer.py` (6 test): Khép kín luồng MQTT → lọc sự kiện → gọi FaaS → lưu DB → kích hoạt tưới.

#### B. Thực nghiệm kịch bản `drought` (144 bước = 24 giờ mô phỏng)

| Chỉ số đo lường | FaaS Server tắt (Test chịu lỗi) | FaaS Server bật (Vòng lặp khép kín) | Ý nghĩa kỹ thuật |
| :--- | :---: | :---: | :--- |
| Tổng số bước mô phỏng (`steps`) | 144 (24 giờ) | 144 (24 giờ) | Mỗi bước = 10 phút mô phỏng |
| Số bản tin MQTT gửi đi (`samples_taken`) | 88 | 92 | Adaptive Sampling tiết kiệm **38.9%** số gói tin so với 144 gói cố định |
| Số sự kiện độ ẩm thấp (`events`) | 32 | **11** | Tưới tự động kịp thời giúp giảm số lần rơi vào hạn hán từ 32 xuống 11 |
| Số lần bị Cooldown chặn (`suppressed`) | 12 | **0** | Độ ẩm hồi phục ngay trên ngưỡng 22% sau khi tưới |
| Số lần gọi HTTP tới FaaS (`faas_calls`) | 20 | **11** | Chỉ gọi 11 lần/24h; thời gian còn lại hệ thống ở trạng thái nghỉ |
| Số lệnh tưới tự động (`commands`) | 0 (20 lỗi ghi DB, **không sập app**) | **11 lệnh tưới (250L/lần)** | Chứng minh tính chịu lỗi (Fault Tolerance) và điều khiển khép kín |
| Thời gian xử lý TB (`faas_exec_ms` / `http_rtt_ms`) | — | `~0.02 ms` / `~2.67 ms` (Warm) | Ghi đầy đủ vào bảng `faas_events` trong SQLite |

---

### 3.2. Công thức cảm biến ảo & Adaptive Sampling

- **Mô hình cảm biến ảo:** Cộng nhiễu trắng Gaussian $\varepsilon(t) \sim \mathcal{N}(0, \sigma^2)$ và độ trôi hiệu chuẩn (drift) vào giá trị vật lý $X(t)$:

$$S(t) = \text{clamp}\big(X(t) + \varepsilon(t) + \text{drift}(t),\; S_{\min},\; S_{\max}\big)$$

- **Lấy mẫu thích ứng theo chu kỳ ngày/đêm (Diurnal Adaptive Sampling):**
  - Ban ngày (`06:00 – 18:00`): **10 phút/lần** (nhiệt độ & thoát hơi nước biến động mạnh).
  - Chiều tối (`18:00 – 22:00`): **30 phút/lần**.
  - Ban đêm (`22:00 – 06:00`): **60 phút/lần**.
  - Kết quả: Giảm từ 144 xuống **88 bản tin/vùng/ngày** (**-38.9%** lưu lượng truyền tin & tiêu thụ pin IoT).

---

### 3.3. Bộ câu hỏi vấn đáp (Q&A) trọng tâm

1. **Tại sao phải chủ động giả lập lỗi cảm biến (`missing`, `stuck`, `noisy`) thay vì để xảy ra tự nhiên?**
   - Giao thức MQTT chạy trên TCP trong mạng nội bộ ít khi tự mất gói, trong khi ngoài thực địa cảm biến rất dễ bị đứt dây (`MISSING_PACKET`) hoặc bùn bám kẹt giá trị (`STUCK_AT_FAULT`). Chủ động tiêm lỗi giúp kiểm chứng bộ lọc của Consumer không bị báo hạn hán giả khi cảm biến kẹt ở giá trị thấp và dễ dàng minh họa trực tiếp khi demo.

2. **Nếu độ ẩm đang ở mức 20% và nước tưới chưa kịp ngấm, Consumer có gọi FaaS liên tục không?**
   - Không. Bộ lọc `Cooldown` tính theo phút mô phỏng (mặc định 60 phút cho mỗi cặp `(zone_id, reason)`) chặn các lần gọi trùng của vùng vừa kích hoạt (`suppressed`) để chờ nước ngấm, trong khi các vùng khác vẫn được xử lý độc lập.

3. **Nếu FaaS / FastAPI server bị ngắt kết nối hoặc quá tải thì mô phỏng có bị sập không?**
   - Không. Mọi lời gọi HTTP trong `faas_client.py` và callback trong `consumer.py` đều có `timeout` và bắt ngoại lệ an toàn; lỗi được ghi vào bảng `faas_events` với `success = 0` để Dashboard cảnh báo, còn vòng mô phỏng tiếp tục chạy đủ 100% số bước.

4. **Lợi ích của việc lọc sự kiện tại Consumer thay vì gọi FaaS cho mọi bản tin cảm biến là gì?**
   - Tách rõ đường lưu trữ định kỳ (`farm_telemetry`) và đường xử lý sự kiện bất thường (`faas_events`). Thay vì xử lý liên tục 24/7 cho mọi gói tin bình thường, dịch vụ phân tích chỉ bị gọi khi độ ẩm tụt ngưỡng (11 lần/24h trong kịch bản hạn hán), giảm tải CPU/RAM và phù hợp trực tiếp với mô hình Serverless Scale-to-Zero.
