# Tổng hợp Cập nhật & Kiến trúc SQLite — Virtual Farm Lab

## 1. Tóm tắt nhanh các cập nhật mới

| Hạng mục | Nội dung cập nhật | File chính |
|---|---|---|
| **CSDL Đa người dùng & RBAC** | Chuyển từ mô hình mỗi tab 1 `Farm()` tạm trong RAM sang kiến trúc nhiều người dùng đồng bộ qua SQLite (`system.db` + mỗi nông trại 1 file `<FARM_ID>.db`). Mọi tài khoản đều có thể tự tạo nông trại (làm Farm Admin của farm đó) và đồng thời tham gia farm của người khác qua `Farm ID` theo từng phân khu. | `src/storage/system_db.py`, `src/storage/farm_db.py`, `src/storage/farm_manager.py` |
| **Lưu & khôi phục mô phỏng** | Thêm `Farm.to_state_dict()` và `Farm.from_state_dict()` để đóng băng toàn bộ trạng thái đất, NPK, cây trồng, van tưới, thời tiết, RNG vào SQLite (F5 không mất dữ liệu). | `src/simulation/farm.py` |
| **Đồng bộ Realtime 2 giây** | UI tự kiểm tra phiên bản DB (`version`) và thay đổi phân quyền mỗi 2 giây bằng `@st.fragment(run_every="2s")`. Người A tưới/điều khiển thì người B tự cập nhật theo. | `dashboard/app.py` |
| **Giao diện 3 chế độ (System / Light / Dark)** | Bổ sung bộ chọn `Giao diện: Hệ thống / Sáng / Tối` ở màn hình đăng nhập, sảnh chọn farm và header; đổi bảng màu sáng gọn + tối Midnight Slate (đồng bộ cho cả 7 biểu đồ Plotly & toàn bộ widget Streamlit 1.67). | `dashboard/app.py`, `.streamlit/config.toml` |
| **Charts & Trends theo từng phân khu** | Tab `3. Charts & Trends` có bộ chọn phạm vi (`All Farm Zones` hoặc từng phân khu `Z-01`, `Z-02`...) có kiểm tra RBAC ở backend (`FarmManager.get_scoped_history`). | `src/storage/farm_manager.py`, `dashboard/app.py` |
| **Đồng hồ thực & Tua `+1 Tuần / +1 Tháng`** | Bỏ ngày cứng `2026-10-31`: `Simulation Clock` lấy theo múi giờ máy tính người dùng (kể cả khi chạy trong Docker UTC), tự chuyển các DB cũ dính `2026-10-31`, và thêm 2 nút `+1 Week` / `+1 Month` ở `Simulation Stepping`. | `src/simulation/farm.py`, `src/storage/farm_db.py`, `src/storage/farm_manager.py`, `dashboard/app.py` |

---

## 2. Giải thích chi tiết Logic SQLite trong Project

Trước đây, hệ thống lưu chung vào 1 file đơn `vfl_telemetry.db` (`src/storage/repository.py` — hiện vẫn giữ lại cho script CLI `main.py` chạy không bị lỗi), trong khi giao diện web lại tạo `Farm()` riêng trong `st.session_state` nên các user không thấy dữ liệu của nhau và F5 là mất.

Hiện tại, lớp lưu trữ Web dùng **kiến trúc 2 tầng SQLite** điều phối qua `FarmManager`:

```text
data/
├── system.db                 <-- 1 DB trung tâm: Tài khoản, Danh sách Farm, Phân quyền
└── farms/
    ├── VFL-S33GNA.db         <-- Mỗi Farm 1 file SQLite riêng biệt
    └── VFL-XXXXXX.db
```

### Tầng 1: `data/system.db` (`SystemDB` — Quản lý người dùng & Phân quyền)
Gồm 3 bảng chính (`PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`):

1. **`users`**: Lưu `id`, `username` (`COLLATE NOCASE`, duy nhất), `password_hash`, `salt`, `is_system_admin`, `created_at`.
   - Mật khẩu băm bằng **PBKDF2-SHA256** (`200.000` vòng + `salt` ngẫu nhiên 16 byte), so sánh bằng `hmac.compare_digest`.
   - **Mô hình nhiều chủ nông trại (Multiplayer Multi-Owner):** Bất kỳ tài khoản nào đăng ký thành công cũng có thể tự tạo nông trại mới (`create_farm`) để làm Admin của chính nông trại mình tạo, đồng thời có thể nhập `Farm ID` của người khác để tham gia làm `operator` hoặc `viewer` trên từng phân khu.
2. **`farms`**: Lưu `farm_id` (mã 6 ký tự dạng `VFL-XXXXXX` kiểm tra regex chống path traversal), `name`, `admin_user_id` (chủ sở hữu riêng của nông trại đó), `created_at`.
3. **`farm_permissions`**: Khóa chính `(farm_id, user_id)` với `ON DELETE CASCADE`, lưu `role` (`'admin'`, `'operator'`, `'viewer'`) theo **từng `farm_id`** và `allowed_zones_json` (ví dụ `["Z-01", "Z-02"]`). Cùng một user có thể vừa là `admin` ở farm A, vừa là `operator`/`viewer` ở farm B.
   - **`admin`** *(theo từng Farm ID)*: Chủ sở hữu nông trại, toàn quyền mọi phân khu trong farm đó (cấp/thu hồi quyền, chạy mô phỏng, đổi thời tiết, sửa bản đồ, dọn DB và xóa vĩnh viễn nông trại).
   - **`operator`**: Chỉ xem và điều khiển được đúng các phân khu nằm trong `allowed_zones_json`.
   - **`viewer`**: Chỉ xem (read-only) các phân khu được cấp; mọi lệnh điều khiển đều bị `FarmManager` chặn bằng `PermissionError`.

### Tầng 2: `data/farms/<FARM_ID>.db` (`FarmDB` — Dữ liệu riêng từng Nông trại)
Mỗi nông trại có file SQLite độc lập gồm **5 bảng**:

1. **`farm_state`** *(chỉ 1 dòng `id = 1`)*:
   - Lưu `version` (số nguyên tăng dần), `state_json` (toàn bộ snapshot từ `Farm.to_state_dict()`), `updated_at`, `updated_by`.
   - Mỗi lần ghi dùng câu lệnh atomic `ON CONFLICT(id) DO UPDATE SET version = farm_state.version + 1` để tạo bộ đếm phiên bản đồng bộ.
2. **`farm_telemetry`**: Lưu chuỗi thời gian **trung bình toàn nông trại** mỗi tick (nhiệt độ khí, độ ẩm, VPD, mưa, PAR, độ ẩm đất TB, NPK TB, pH TB, sức khỏe TB, dung tích bồn nước...). Dùng cho góc nhìn toàn cục của Admin.
3. **`zone_telemetry`**: Lưu chuỗi thời gian **tách riêng từng phân khu (`zone_id`)** có index `(zone_id, created_at)` và `(sim_minute, zone_id)`.
   - Khi Operator/Viewer xem KPI hoặc biểu đồ, hệ thống **chỉ query và tính trung bình trên các `zone_id` thuộc `allowed_zones`**, đảm bảo phân khu khác (như `Z-09`) không bao giờ rò dữ liệu sang user chỉ được cấp `Z-01`.
   - Khi Admin chọn xem từng phân khu trên tab `3. Charts & Trends`, `FarmManager.get_scoped_history()` cũng query trực tiếp từ `zone_telemetry` theo `zone_scope`.
4. **`faas_events`**: Lưu log các lần gọi FaaS (lý do kích hoạt, độ ẩm lúc đo, hành động gợi ý, thời gian xử lý `faas_exec_ms`, `http_rtt_ms`).
5. **`command_logs`**: Nhật ký kiểm toán (ai làm gì, vào lúc nào, ở `target_zone` nào, tham số gì). Khi Member xem lịch sử lệnh, hệ thống lọc chỉ hiện lệnh thuộc các phân khu Member được phép thấy.

---

### Cơ chế Đồng bộ Nhiều người dùng & Chống xung đột ghi (`FarmManager`)
1. **Khóa an toàn đa luồng & SQLite WAL:**
   - Mọi kết nối SQLite đều bật `PRAGMA journal_mode=WAL` (cho phép nhiều người đọc song song lúc có người đang ghi) và `PRAGMA busy_timeout=5000`.
   - `FarmManager` giữ thêm `threading.Lock` riêng cho từng `farm_id`: quy trình chuẩn cho mọi thao tác là **Khóa farm -> Kiểm tra RBAC -> Tải snapshot mới nhất từ SQLite -> Áp dụng hành động / chạy bước mô phỏng -> Ghi log + nâng `version` -> Mở khóa**. Nhờ vậy 2 người bấm cùng lúc sẽ xếp hàng tuần tự, không bị ghi đè mất trạng thái của nhau.
2. **Polling đồng bộ nhẹ mỗi 2 giây (`check_sync_status`):**
   - Mỗi 2 giây, trình duyệt chỉ chạy 1 query rất nhẹ đọc 3 cột `(version, updated_at, updated_by)` của bảng `farm_state` + kiểm tra lại quyền hiện tại trong `system.db`.
   - Nếu `version` khớp và quyền không đổi -> UI không phải tải lại toàn bộ JSON/lịch sử.
   - Nếu có người khác vừa bấm tưới/tua thời gian (`version` tăng) hoặc Admin vừa đổi quyền -> tự động gọi `_load_active_farm_into_session()` để cập nhật ngay cho mọi người đang mở cùng `Farm ID`.
   - Nếu Admin vừa xóa nông trại (`delete_farm`) -> xóa bản ghi ở `system.db` và xóa luôn file `<FARM_ID>.db` (cùng `-wal`, `-shm`) trên đĩa; user kia tự văng về sảnh với thông báo.

---

### Cơ chế Dọn log quá 30 ngày & Nén DB (`prune_expired_logs`)
- Mỗi dòng trong 4 bảng log (`farm_telemetry`, `zone_telemetry`, `faas_events`, `command_logs`) đều có 2 mốc thời gian tách biệt:
  - `timestamp`: Giờ **mô phỏng** (`Simulation Clock`, có thể tua nhanh `+1 Tuần`, `+1 Tháng` mà không làm mất log vừa tua).
  - `created_at`: Giờ **thực tế UTC** lúc bản ghi được tạo (`utc_now_iso()`).
- Hàm `prune_expired_logs(retention_days=30)` tính mốc `cutoff_utc = now_utc - 30 ngày` và xóa `WHERE created_at < cutoff_utc` ở cả 4 bảng log (giữ nguyên bảng `farm_state` để không mất nông trại).
- **2 chế độ chạy:**
  - **Tự động ngầm (`_maybe_auto_prune`):** Tối đa 1 lần mỗi `3600` giây khi mở/chạy farm (`compact=False` để không làm khựng UI).
  - **Thủ công trên UI (Tab `6. Farm Admin & DB`):** Có nút tạo 50 log giả cũ hơn 35 ngày để demo và nút **Run 30-Day Cleanup & VACUUM** (`compact=True`) chạy thêm `PRAGMA wal_checkpoint(TRUNCATE)` + `VACUUM` để trả lại dung lượng file `.db` trên ổ cứng ngay lập tức.

---

### Cơ chế Tự cập nhật Đồng hồ DB cũ (`2026-10-31` -> Giờ thực)
- Khi mở farm bằng `open_farm_by_id(..., client_now=...)`, nếu `farm.sim_start_time.date()` vẫn là mốc cứng cũ `2026-10-31`, `FarmManager` tự gọi:
  1. `Farm.rebase_clock_to(client_now)`: dời `sim_start_time` và cập nhật `sim_minute` khớp giờ máy tính hiện tại (đảm bảo `new_min >= old_min` để không đụng độ thứ tự tick).
  2. `FarmDB.rebase_telemetry_timestamps(...)`: dịch `timestamp` và `sim_minute` của log lịch sử tương ứng trong 1 transaction và lưu lại `farm_state`. Chỉ chạy 1 lần duy nhất cho DB cũ.

---

## 3. Lệnh chạy & kiểm thử

### Khởi chạy Dashboard trên máy (Docker)
```bash
cd /home/mxp/Documents/CloudComputing/G1_VML_L01
docker run --rm --user "$(id -u):$(id -g)" -p 8501:8501 \
  -v "$(pwd):/app" -w /app -e PYTHONPATH=/app/src -e HOME=/tmp \
  asia-southeast1-docker.pkg.dev/virtual-farm-lab/vfl-images/vfl-app:main-20261120 \
  streamlit run dashboard/app.py --server.port=8501 --server.address=0.0.0.0
```

### Chạy toàn bộ test (đã PASS: 24/24 standalone + 22/22 pytest)
```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v "/home/mxp/Documents/CloudComputing/G1_VML_L01:/app" \
  -w /app -e PYTHONPATH=/app/src -e HOME=/tmp \
  asia-southeast1-docker.pkg.dev/virtual-farm-lab/vfl-images/vfl-app:main-20261120 \
  sh -c "python tests/test_consumer.py && python tests/test_event_detector.py && python tests/test_faas_client.py && python tests/test_repository_faas.py && pytest -o cache_dir=/tmp/pytest_cache -v tests/test_mqtt_client.py tests/test_simulation.py tests/test_multi_tenant_db.py"
```
