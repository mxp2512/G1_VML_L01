# BÀN GIAO HẠ TẦNG CHO HUY: BENCHMARK TRÊN KNATIVE & K8S

Tài liệu này do **Phúc (DevOps/K8s)** chuẩn bị để bàn giao cho **Huy (Benchmark & Phân tích số liệu)**.

---

## 1. Thông Tin Endpoints Dịch Vụ Đã Triển Khai

| Dịch vụ | Loại kiến trúc | Endpoint URL (Kourier Ingress / Local) | Mục đích đo đạc |
| :--- | :--- | :--- | :--- |
| **task-a-knative** | **Serverless (FaaS)** | `http://task-a-knative.default.127.0.0.1.sslip.io` | Đo Cold Start latency, Warm latency, Scale-to-Zero |
| **task-a-traditional** | **Traditional (Always-on)** | Port-forward: `http://127.0.0.1:8081` | Đo độ trễ đối chứng khi Pod luôn chạy sẵn 24/7 |
| **task-b-knative** | **Serverless (FaaS)** | `http://task-b-knative.default.127.0.0.1.sslip.io` | Chứng minh FaaS bị timeout / kill khi task chạy nền dài hạn |
| **task-b-traditional** | **Traditional (Always-on)** | Port-forward: `http://127.0.0.1:8082` | Đo mức ngốn CPU/RAM ổn định của tác vụ mô phỏng liên tục |

---

## 2. Cách Mở Cổng Để Huy Bắn Tải Trực Tiếp (Port-Forward)

Phúc đã viết sẵn script 1 lệnh để mở cổng:

```bash
cd seminar/deploy
./start_port_forward.sh
```

Lệnh này sẽ tự động map cổng:
* `task-a-traditional` $\rightarrow$ `http://127.0.0.1:8081`
* `task-b-traditional` $\rightarrow$ `http://127.0.0.1:8082`

Để đóng cổng khi test xong: `./stop_port_forward.sh`

---

## 3. Các API Endpoints Để Huy Bắn Tải (Test Payload)

### A. Task A — Event Worker (`task-a`)
- **Health Check**: `GET /health`
- **Xử lý sự kiện tưới nước**: `POST /irrigate-event`
  ```bash
  curl -X POST http://task-a-knative.default.127.0.0.1.sslip.io/irrigate-event \
       -H "Content-Type: application/json" \
       -d '{"soil_moisture": 30.0, "soil_temperature": 25.0, "water_liters": 5.0, "rainfall_mm": 0.0, "humidity": 60.0}'
  ```

### B. Task B — Long-running Sim (`task-b`)
- **Health Check**: `GET /health`
- **Lấy trạng thái vòng lặp mô phỏng**: `GET /status`
  ```bash
  curl http://task-b-knative.default.127.0.0.1.sslip.io/status
  ```
- **Chạy batch simulation nặng**: `POST /batch-simulate`
  ```bash
  curl -X POST http://task-b-knative.default.127.0.0.1.sslip.io/batch-simulate \
       -H "Content-Type: application/json" \
       -d '{"total_ticks": 500, "step_delay_ms": 2.0}'
  ```

---

## 4. Kịch Bản Đo Huy Cần Thực Hiện Cho Seminar

1. **Thí nghiệm 1: Đo Cold Start vs Warm Latency (Task A)**
   - Đảm bảo `kubectl get pods -l serving.knative.dev/service=task-a-knative` đang bằng 0.
   - Gửi request thứ 1 $\rightarrow$ Ghi nhận thời gian (Cold Start: ~1.3s).
   - Gửi tiếp 100 requests liên tục $\rightarrow$ Ghi nhận P50, P95, P99 (Warm Start: ~35ms).
   - So sánh với `task-a-traditional` (chỉ có Warm Start, P50 tương đương nhau).

2. **Thí nghiệm 2: Đo Khả Năng Scale-out Theo Tải (Burst Traffic)**
   - Bắn 20-50 concurrent requests cùng lúc vào `task-a-knative`.
   - Quan sát `kubectl get pods`: Knative tự động scale từ 0 lên 2, 3 hoặc 4 pods.
   - Trong khi đó `task-a-traditional` chỉ có 1 Pod nên các request bị xếp hàng đợi.

3. **Thí nghiệm 3: Đo Tiêu Hao Tài Nguyên & Đưa Vào Mô Hình Chi Phí**
   - Chạy script vẽ biểu đồ:
     ```bash
     cd seminar/core_benchmark
     python3 run_all.py --charts
     ```
   - Sinh các biểu đồ trong thư mục `charts/` để Nhân đưa vào slide thuyết trình.
