# Báo Cáo Triển Khai & Benchmark Knative FaaS trên GKE (Thành Viên 2)

> **Môi trường đo thực tế:** Google Kubernetes Engine (**GKE Standard**, cluster `vfl-gke-cluster`, zone `asia-southeast1-a`, 2 node `e2-standard-2`, namespace `virtual-farm-lab`), Knative Serving `v1.14.0` + Kourier Ingress.
> **Image dùng chung:** `asia-southeast1-docker.pkg.dev/virtual-farm-lab/vfl-images/vfl-app:main-20261120` (tài nguyên bằng nhau cho cả 2 bản: `100m CPU / 256Mi RAM` requests, `500m CPU / 256Mi RAM` limits).

---

## 1. Xác nhận API của Image bàn giao (`main-20261120`)

Khi chạy kiểm thử image `vfl-app:main-20261120`, FastAPI (`uvicorn api.server:app --port 8080`) cung cấp các endpoint của nhánh `main`:
* `GET /health` — kiểm tra tình trạng sống & `uptime_sec` (dùng thay cho `/status` cũ của nhánh `seminar-knative`).
* `POST /faas/telemetry-ingest` — hàm FaaS stateless chính (dùng thay cho `/irrigate-event` cũ của nhánh `seminar-knative`), nhận thông số đất/thời tiết, tính VPD & FAO-56 $ET_0$, dự đoán độ ẩm và trả về `recommended_actuator_action` + `execution_time_ms`.
* Ngoài ra có `GET /state`, `POST /step`, `POST /action`, `POST /map/upload-csv`.

---

## 2. Danh sách Manifest, Script & Log bàn giao

| Thành phần | Đường dẫn | Vai trò |
| :--- | :--- | :--- |
| Knative Service (Serverless) | `deploy/k8s/knative-faas.yaml` | Chạy FastAPI với `min-scale: "0"`, `max-scale: "10"`, `target: "2"`, `window: "10s"`, `scale-to-zero-pod-retention-period: "30s"`, `readinessProbe` `/health:8080`. |
| K8s Deployment đối chứng | `deploy/k8s/traditional-worker.yaml` | Chạy FastAPI Always-on (`replicas: 1`) + Service `LoadBalancer` để đo đối chứng công bằng. |
| Script cài Knative trên GKE | `deploy/k8s/install_knative_gke.sh` | Cài Knative Serving + Kourier `v1.14.0` và cấu hình domain `<KOURIER_IP>.sslip.io`. |
| Script chạy đủ 5 bài benchmark | `deploy/k8s/benchmark_gke.sh` | Tự động chạy Test 1→5, thu log thô và xuất `summary.txt`. |
| Thư mục log thô | `deploy/k8s/benchmark_results/` | Chứa toàn bộ log gốc từ lần đo trên GKE (`test1_cold_warm.log`, `test2_scale_to_zero.log`, `test3_burst_http.log`, `test3_burst_pods.log`, `test4_uptime.log`, `test5_closed_loop_drought.log`, `test5_faas_events.csv`, `summary.txt`). |

---

## 3. Bảng so sánh kết quả đo trên GKE

| Tiêu chí đo | Knative Serverless (`vfl-faas-telemetry-worker`) | K8s Deployment đối chứng (`vfl-traditional-worker`) | Nhận xét kỹ thuật |
| :--- | :--- | :--- | :--- |
| **Cold Start (0 → 1 Pod)** | **`4.779s`** (`HTTP 200`, `func_exec=0.071 ms`) | Không có (luôn sẵn sàng) | Thời gian dựng Pod mới từ 0 + readiness probe. |
| **Warm Start (10 requests)** | Min `0.143s` / Avg **`0.160s`** / P50 `0.157s` / P95 `0.177s` / Max `0.190s` (`10/10 HTTP 200`) | Min `0.049s` / Avg **`0.076s`** / P50 `0.067s` / P95 `0.110s` / Max `0.144s` (`10/10 HTTP 200`) | Traditional nhanh hơn nhẹ ở warm path do đi thẳng LB → Pod, không qua Kourier & `queue-proxy`. |
| **Scale-to-Zero** | `Running` (`0–35s`) → `Terminating` (`40–65s`) → **`0 Pod`** tại `t=70s` | Luôn giữ **1/1 Running** | Knative tự giải phóng 100% CPU/RAM của worker khi không có sự kiện. |
| **Burst 20 request đồng thời** | **`20/20 HTTP 200`**, tự scale **0 → 10 Pod** tại `t=8s`, thu về **0 Pod** tại `t=64s`; P50 **`8.000s`** (bao gồm cold start đồng loạt) | **`20/20 HTTP 200`**, cố định **1 Pod**, Avg **`0.088s`**, P50 **`0.090s`** | Knative tự mở rộng ngang theo tải đột biến (`max-scale: 10`), đánh đổi độ trễ lần đầu từ 0 Pod. |
| **Uptime (`GET /health`)** | `T0 = 0.48s` → sau scale-to-zero `T1 = 0.39s` | `T0 = 1350.29s` → `T1 = 1430.73s` | Serverless reset trạng thái bộ nhớ mỗi lần tắt về 0, không phù hợp tác vụ chạy nền liên tục (stateful). |

### Kết quả tích hợp End-to-End (`Test 5` — `main.py --scenario drought --steps 144`)
* Chạy mô phỏng hạn hán 24 giờ (144 bước) kết nối `TelemetryConsumer` thật tới URL Knative trên GKE (`http://vfl-faas-telemetry-worker.virtual-farm-lab.136.110.30.128.sslip.io`):
  * **Adaptive Sampling:** `samples_taken = 90`, `samples_saved = 54` (**tiết kiệm 38.9%** băng thông).
  * **Event-Driven FaaS:** Chỉ kích hoạt FaaS **8 lần** trong 24 giờ (`faas_calls=8, faas_errors=0, commands=8`), mỗi lần đều nhận `TRIGGER_DRIP_IRRIGATION` và tự động tưới 250L.
  * **Số liệu bảng `faas_events` (`test5_faas_events.csv`):**
    * Lần #1 (Cold Start từ 0 Pod): `http_rtt_ms = 4767.34 ms` vs `faas_exec_ms = 0.07 ms`.
    * Các lần #2–#8 (Warm Start): `http_rtt_ms = 196.16 – 517.16 ms` vs `faas_exec_ms = 0.038 – 0.044 ms`.

---

## 4. Hướng dẫn chạy lại từ đầu (3 bước)

```bash
# 1. Kết nối vào cụm GKE
gcloud container clusters get-credentials vfl-gke-cluster \
  --zone=asia-southeast1-a --project=virtual-farm-lab

# 2. (Chỉ chạy 1 lần nếu cụm chưa cài Knative) Cài Knative Serving + Kourier
cd virtual-farm-lab/deploy/k8s
./install_knative_gke.sh

# 3. Deploy cả 2 dịch vụ và chạy toàn bộ 5 bài benchmark
kubectl apply -f knative-faas.yaml
kubectl apply -f traditional-worker.yaml
./benchmark_gke.sh
```
