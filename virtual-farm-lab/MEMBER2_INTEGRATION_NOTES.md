# Ghi chú tích hợp – Thành viên 2 (IoT / MQTT / Data pipeline + FaaS trigger)

> Tài liệu nội bộ để nhớ **đã làm gì, nối với đâu, và cần chỉnh gì** khi hạ tầng
> (Knative / Google Cloud) được deploy. Nhánh làm việc: `feature/Huy-consumer`
> (tách ra từ `feature/virtual-farm-lab-complete`).

---

## 1. Tiến độ

| # | Đầu việc | File | Trạng thái |
|---|----------|------|------------|
| 1 | Mở rộng Repository (bảng `faas_events`, `command_logs`) | `src/storage/repository.py`, `tests/test_repository_faas.py` | Xong, test pass |
| 2 | Phát hiện sự kiện + cooldown | `src/communication/event_detector.py`, `tests/test_event_detector.py` | Xong, test pass |
| 3 | FaaS client (HTTP, dùng `urllib`) | `src/communication/faas_client.py`, `tests/test_faas_client.py` | Xong, test pass (6/6 + đã kiểm chứng gọi server FastAPI thật) |
| 4 | Consumer ghép các phần & nối `main.py` | `src/communication/consumer.py`, `src/main.py`, `tests/test_consumer.py` | Xong, test pass (6/6 + E2E với FastAPI thật) |

---

## 2. Luồng dữ liệu (sau khi có Consumer)

```
Farm.step() ──► AdaptiveSensorSuite.sample_farm()  ──► payload telemetry
                                                           │
                                  MQTTClient.publish("telemetry", payload)
                                                           │  (callback cùng tiến trình,
                                                           │   hoặc qua Mosquitto)
                                                           ▼
                                                  TelemetryConsumer.on_telemetry
                                                           │
                              detect_events(payload) ──► [sự kiện]
                                                           │
                              Cooldown.allow(zone, reason, sim_minute)
                                                           │ (được phép)
                                    build_request_body ──► call_faas ──► /faas/telemetry-ingest
                                                           │
                                    Repository.add_faas_event(...)      (bảng faas_events)
                                                           │
                       nếu TRIGGER_DRIP_IRRIGATION: publish "actuators/command"
```

Chỉ gọi FaaS khi có sự kiện bất thường → các tick bình thường không gọi,
để Knative giữ được scale-to-zero (luận điểm của Seminar).

---

## 3. Giao diện giữa các module (hợp đồng – đừng đổi tên tùy tiện)

### 3.1 Payload telemetry (do Thành viên 1 tạo, `sensors/soil_moisture.py::AdaptiveSensorSuite.sample_farm`)
```
{
  "timestamp", "sim_minute", "sampling_interval_minutes", ...,
  "weather_station": { "<kênh>": {"measured_value": float|None, "status": str, ...} },
  "zones": { "<zone_id>": { "<kênh>": {"measured_value": float|None, "status": str, ...} } }
}
```
- `status` có thể là: `OK`, `HIGH_NOISE`, `MISSING_PACKET`, `STUCK_AT_FAULT`.
- `measured_value` có thể là `None` khi `MISSING_PACKET`.
- Kênh dùng trong code của mình:
  - `weather_station`: `air_temperature`, `relative_humidity`, `wind_speed`, `solar_par`, `rainfall`
  - `zones[zid]`: `soil_moisture`, `soil_ph`, `soil_ec`

> Nếu Thành viên 1 đổi tên kênh/cấu trúc payload → sửa `event_detector.py` (khóa `zones`, `soil_moisture`)
> và bảng map trong `faas_client.build_request_body`.

### 3.2 `event_detector.py`
- `detect_events(payload, moisture_threshold=22.0) -> list[dict]`
  - Sự kiện: `{zone_id, reason, sensor_status, soil_moisture_pct, sim_minute, timestamp}`
  - `reason`: `LOW_SOIL_MOISTURE` hoặc `SENSOR_FAULT`.
  - Cảm biến lỗi (`MISSING_PACKET`, `STUCK_AT_FAULT`) → `SENSOR_FAULT`, **không** so ngưỡng (giá trị kẹt không tin được).
- `Cooldown(minutes=60).allow(zone_id, reason, sim_minute) -> bool`
  - Tính theo **phút mô phỏng**, không phải giờ thật.
  - `sim_minute` quay về nhỏ hơn lần trước (sim reset) → cho phép lại.
  - `allow()` vừa kiểm tra vừa ghi nhận lần bắn → chỉ gọi khi thật sự sẽ bắn.

### 3.3 `faas_client.py`
- `build_request_body(payload, zone_id) -> dict` – map payload → schema `FaaSTelemetryEvent`.
- `call_faas(body, base_url=None, timeout=10.0, post=None) -> dict`
  - Thành công: `{"ok": True, "result": {...}, "http_rtt_ms": float}`
  - Thất bại: `{"ok": False, "error": str, "http_rtt_ms": float}` (**không raise**).
  - `base_url` mặc định lấy từ biến môi trường **`FAAS_URL`** (mặc định `http://localhost:8000`).
  - `post` là hàm thay thế để test (không cần server).

Bảng map tên trường:

| Payload cảm biến | Body API FaaS |
|---|---|
| `weather_station.air_temperature` | `air_temp_c` |
| `weather_station.relative_humidity` | `humidity_pct` |
| `weather_station.wind_speed` | `wind_speed_ms` |
| `weather_station.solar_par` | `solar_par_umol` |
| `weather_station.rainfall` | `rainfall_mm` |
| `zones[zid].soil_moisture` | `soil_moisture_pct` |
| `zones[zid].soil_ph` | `soil_ph` |
| `zones[zid].soil_ec` | `soil_ec_ds_m` |

### 3.4 `repository.py`
- Giữ nguyên phần của Thành viên 1: `add`, `all`, `clear`, `to_csv_text`, bảng `farm_telemetry`.
- Thêm: `add_faas_event(dict)`, `add_command_log(action, target_zone, params, timestamp)`,
  `get_recent_faas_events(limit)`, `get_recent_commands(limit)`; `clear()` xóa thêm 2 bảng mới.
- Cột quan trọng của `faas_events`: `http_rtt_ms` (tổng thời gian gọi HTTP) so với
  `faas_exec_ms` (thời gian hàm chạy trong FaaS) → chênh lệch lớn ở lần đầu = **Cold Start**.
- Khóa của dict truyền vào `add_faas_event`:
  `timestamp, sim_minute, zone_id, trigger_reason, soil_moisture_pct, recommended_action,
  predicted_next_moisture_pct, faas_exec_ms, http_rtt_ms, success`.
  → Khi nối với kết quả FaaS: `recommended_action` ← `recommended_actuator_action`,
  `predicted_next_moisture_pct` ← `predicted_next_moisture_pct`, `faas_exec_ms` ← `execution_time_ms`,
  `trigger_reason` ← `reason` của sự kiện, `success` ← `ok`.

---

## 4. Cần điều chỉnh khi deploy Knative / Google Cloud

| Việc | Ở đâu | Ghi chú |
|------|-------|---------|
| Đặt URL của FaaS | Biến môi trường `FAAS_URL` | Ví dụ URL của Knative Service `vfl-faas-telemetry-worker` (namespace `virtual-farm-lab`). **Chưa deploy**, hiện dùng `http://localhost:8000`. |
| Đích gọi | `faas_client.INGEST_PATH = "/faas/telemetry-ingest"` | Endpoint có sẵn trong `src/api/server.py`. Nếu Thành viên 1/4 đổi đường dẫn thì sửa hằng số này. |
| Timeout | `DEFAULT_TIMEOUT_SEC = 10.0` | Cold start Knative (0 → 1 Pod) có thể mất vài giây. Nếu vẫn bị timeout oan thì tăng; nếu muốn đo cold start chính xác thì giữ nguyên. |
| Ngưỡng độ ẩm | `event_detector.LOW_MOISTURE_THRESHOLD = 22.0` | Khớp với logic `next_moisture < 22.0` trong `/faas/telemetry-ingest`. Đổi ngưỡng ở một nơi thì phải đổi nơi còn lại, nếu không FaaS luôn trả `OPTIMAL_HOLD`. |
| Cooldown | `Cooldown(minutes=60)` | Phút mô phỏng. Chỉnh theo kịch bản demo (ví dụ 30 để thấy FaaS được gọi nhiều lần). |
| Knative scale-to-zero | `deploy/k8s/knative-faas.yaml` | `min-scale: "0"`, `scale-to-zero-pod-retention-period: "30s"`. Cooldown phải dài hơn khoảng này nếu muốn thấy Pod thực sự về 0 giữa các lần gọi. |
| Mosquitto | `deploy/mosquitto/mosquitto.conf`, `docker-compose.yml` | Biến môi trường của `MQTTClient`: `MQTT_BROKER_HOST`, `MQTT_BROKER_PORT`. |
| Đường DB | `Repository(db_path=...)` | `main.py` dùng `data/virtual_farm_lab.db`; trong container nhớ mount volume. |

---

## 5. Lưu ý khi viết `consumer.py` (Đầu việc 4)

1. `MQTTClient.subscribe(topic, callback)`: callback có chữ ký `(topic: str, payload: dict)`.
2. `MQTTClient.publish()` của Thành viên 1 **gọi trực tiếp callback đã đăng ký trong cùng tiến trình**
   (chế độ `LOCAL_BUS_FALLBACK`) → có thể test không cần Mosquitto.
3. Consumer chỉ subscribe topic `telemetry`. **Không** subscribe `actuators/command`
   (consumer tự publish topic này → tránh vòng lặp vô hạn).
4. `farm_telemetry` đã được ghi bởi `main.py` (`repo.add(agg)`). Consumer **không ghi lại**
   telemetry, chỉ ghi `faas_events` / `command_logs` → tránh dữ liệu trùng.
5. Chỉ gọi FaaS cho `reason == "LOW_SOIL_MOISTURE"`. Sự kiện `SENSOR_FAULT` chỉ nên **ghi log**
   (endpoint FaaS hiện tại không xử lý lỗi cảm biến).
6. Gọi `Cooldown.allow()` **sau** khi đã chắc sẽ bắn.
7. Khi `call_faas` trả `ok=False`: vẫn ghi `faas_events` với `success=0` (để Dashboard thấy lỗi) và không crash.
8. Nếu FaaS trả `TRIGGER_DRIP_IRRIGATION` → ra lệnh tưới. **Đã xác minh** trong `Farm.apply_action`
   (`src/simulation/farm.py`): `apply_action(action, params, target_zone)`, action tưới là `"irrigate"`,
   params `{"liters": float, "method": str (tùy chọn)}`, mặc định 250 L.
   Lưu ý: **chỉ publish lên `actuators/command` thì nông trại KHÔNG tưới thật** — không có thành phần nào
   subscribe topic đó để áp lệnh (endpoint `/action` ở `api/server.py` gọi `apply_action` trực tiếp rồi mới publish).
   Vì vậy `TelemetryConsumer` nhận tham số `apply_action` (truyền `farm.apply_action`) để lệnh có tác dụng thật.

### 5.1 Trạng thái `consumer.py` (đã viết)
- `TelemetryConsumer(mqtt, repo, faas_url=None, cooldown_min=60, moisture_threshold=22.0,
  irrigation_liters=250.0, auto_irrigate=True, apply_action=None, faas_post=None)`; gọi `.start()` để subscribe.
- Mỗi tick: `detect_events` → (chỉ `LOW_SOIL_MOISTURE`) `Cooldown.allow` → `build_request_body` → `call_faas`
  → `repo.add_faas_event` → nếu `TRIGGER_DRIP_IRRIGATION`: `apply_action("irrigate", ...)` + publish `actuators/command`
  + `repo.add_command_log`.
- `SENSOR_FAULT`: chỉ `log.warning`, không gọi FaaS.
- Gọi FaaS lỗi: vẫn ghi `faas_events` với `success=0`, không tưới. Cooldown vẫn được tính → zone đó bị chặn
  trong suốt khoảng cooldown (có thể chỉnh sau nếu muốn thử lại sớm hơn).
- `stats` (dict): `received, events, suppressed, faas_calls, faas_errors, commands, errors`.
- Callback bọc `try/except` và `log.exception` để lỗi consumer không làm sập vòng mô phỏng.

### 5.2 Nối vào `main.py` (ĐÃ làm trên nhánh `feature/Huy-consumer` — sửa file của Thành viên 1, cần báo họ khi tạo PR)
`main.py` có thêm tùy chọn **`--faas-url`** (mặc định lấy biến môi trường `FAAS_URL`):
- **Không truyền** → consumer tắt, `main.py` chạy y như trước (log `FaaS consumer disabled`).
- **Có truyền** → tạo `TelemetryConsumer(mqtt_client, repo, faas_url=..., apply_action=farm.apply_action)`,
  gọi `.start()`, và cuối chương trình log `consumer.stats`.

Lý do để tùy chọn (opt-in): Knative chưa deploy, luôn bật sẽ gọi vào server không tồn tại.

Cách chạy:
```powershell
cd virtual-farm-lab
$env:PYTHONPATH="src"
python -m main --steps 144                                           # FaaS tắt
python -m main --scenario drought --steps 144 --faas-url http://127.0.0.1:8000   # FaaS bật
```
Kết quả đã thử trên Python 3.10 (kịch bản `drought`, 144 bước):
1. **Khi FaaS tắt (không có server):**
   `received 88, events 32, suppressed 12, faas_calls 20, faas_errors 20, commands 0, errors 0` → không crash.
2. **Khi bật server FastAPI thật (`uvicorn api.server:app --port 8000`):**
   `received 92, events 11, suppressed 0, faas_calls 11, faas_errors 0, commands 11, errors 0` (chạy hết 1.4 giây).
   → Ngay khi độ ẩm tụt dưới 22% (ví dụ `21.9%`), Consumer gọi `/faas/telemetry-ingest` (`faas_exec_ms: 0.019ms`, `http_rtt_ms: 2.67ms`), nhận `TRIGGER_DRIP_IRRIGATION` và tự động gọi `farm.apply_action("irrigate", {"liters": 250.0}, zone_id)` kéo độ ẩm tăng trở lại (vòng lặp điều khiển khép kín).
3. **Chạy Consumer độc lập (container riêng lắng nghe Mosquitto):**
   ```powershell
   $env:PYTHONPATH="src"
   python -m communication.consumer --faas-url http://127.0.0.1:8000 --db data/virtual_farm_lab.db
   ```

### 5.3 Rủi ro đã biết khi nối thật
- **Chặn vòng mô phỏng:** callback chạy đồng bộ trong `farm.step`, mỗi lần gọi FaaS có thể mất tới `timeout`
  (10 s). Nếu thấy giật thì chuyển lời gọi FaaS sang thread riêng.
- **Gọi 2 lần với Mosquitto thật:** `MQTTClient.publish()` vừa gọi callback trực tiếp, vừa nhận lại bản tin từ
  broker → callback có thể chạy 2 lần cho cùng 1 gói. Cooldown chặn lần 2 nên FaaS không bị gọi đôi,
  nhưng `stats["received"]` đếm gấp đôi.

---

## 6. Môi trường & cách chạy test

- **Dùng Python 3.10.11** (`C:\Users\Phan Le Anh Huy\AppData\Local\Programs\Python\Python310\python.exe`):
  đã có sẵn `yaml, numpy, pandas, fastapi, uvicorn, requests`; chưa có `pytest, paho-mqtt, streamlit`.
  Chọn trong VS Code: `Ctrl+Shift+P` → *Python: Select Interpreter*, hoặc trong terminal:
  ```powershell
  $env:Path = "C:\Users\Phan Le Anh Huy\AppData\Local\Programs\Python\Python310;" + $env:Path
  python --version   # 3.10.11
  ```
- Python 3.14 của MSYS2 (`C:\msys64\ucrt64\bin\python.exe`, mặc định trong PATH) **thiếu `yaml`/`pip`/`pytest`** → không chạy
  được `main.py`. Application Control còn chặn `pip.exe` và script trong `.venv`; không cố vượt chính sách.
- Do đó:
  - `faas_client.py` dùng `urllib` thay cho `requests` (máy chưa cài `requests`).
  - Test viết bằng `assert` thuần; mỗi file có khối `if __name__ == "__main__"` để chạy không cần pytest:
    ```powershell
    cd virtual-farm-lab
    python tests/test_repository_faas.py
    python tests/test_event_detector.py
    python tests/test_faas_client.py
    python tests/test_consumer.py
    ```
- Máy có pytest (CI, máy khác): `pytest tests -v` chạy được tất cả.

---

## 7. Vấn đề đã biết

- **SQLite trên Windows:** `with sqlite3.connect(...) as conn:` chỉ commit, **không đóng** kết nối →
  không xóa được file `.db` tạm khi test (WinError 32). Các hàm do mình viết dùng
  `with closing(sqlite3.connect(...)) as conn:`. Các hàm của Thành viên 1 (`_init_sqlite`, `add`, `clear`)
  vẫn dùng kiểu cũ — chưa sửa để tránh đụng code của họ; nên nhắn họ khi tiện.
- `Repository.add()` của Thành viên 1 nuốt lỗi bằng `except Exception: pass` → nếu DB không ghi được sẽ không báo.
- Chưa có test gọi FaaS thật (cần server `api.server:app` hoặc URL Knative). Khi có URL:
  ```powershell
  $env:FAAS_URL="https://<url-knative>"
  python -c "import sys; sys.path.insert(0,'src'); from communication.faas_client import call_faas; print(call_faas({'zone_id':'Z-01','soil_moisture_pct':15.0}))"
  ```
  Kỳ vọng: `ok: True` và `recommended_actuator_action` là `TRIGGER_DRIP_IRRIGATION`.
- Stash cũ `tv2-repository-sensors-backup` (bản code Bước 1/2 trước khi pull nhánh của Thành viên 1)
  vẫn còn trong `git stash list`; không cần dùng, có thể `git stash drop` khi chắc chắn.

---

## 8. Việc còn lại

- [x] Đọc `Farm.apply_action` để xác định định dạng lệnh tưới.
- [x] Viết `src/communication/consumer.py` + test (dùng `MQTTClient` cục bộ + `post` giả).
- [x] Nối `TelemetryConsumer` vào `main.py` bằng `--faas-url` (mục 5.2). Còn cần báo Thành viên 1 khi tạo PR.
- [x] Chạy thử `python -m main` bằng Python 3.10 (FaaS tắt và FaaS trỏ server không tồn tại): không crash.
- [x] Chạy thử với FaaS THẬT (`uvicorn api.server:app` cục bộ), kiểm tra `faas_events` có dòng `success=1`
      và `commands > 0` trong `consumer.stats` (kết quả: 11 lệnh tưới tự động, 0 lỗi).
- [x] Hỗ trợ cả 2 chế độ chạy Consumer: gắn trong `main.py` (`--faas-url`) hoặc chạy container độc lập (`python -m communication.consumer`).
- [ ] Khi Thành viên 4 deploy Knative lên Google Cloud: trỏ `FAAS_URL` sang URL Knative thật và đo Cold Start vs Warm Start.
- [ ] Thống nhất với Thành viên 3: Dashboard đọc `get_recent_faas_events()` / `get_recent_commands()` để hiển thị bảng sự kiện FaaS.
- [ ] Cập nhật `README.md` / báo cáo (Chương 6–7): số liệu Cold Start so với Warm Start từ `faas_events`.
