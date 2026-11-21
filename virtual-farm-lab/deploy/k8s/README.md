# Virtual Farm Lab — Bàn giao GKE

## Người 1 đã hoàn thành

- Tạo kho Docker `vfl-images` trên Artifact Registry và đẩy image từ nhánh `main` với tag `main-20261120`.
- Tạo GKE Standard cluster với hai node `e2-standard-2` và namespace `virtual-farm-lab`.
- Triển khai một replica Streamlit và một replica Mosquitto. Khi kiểm tra, cả hai Pod đều `1/1 Running`.
- Mở dashboard qua LoadBalancer và xác nhận Mosquitto nhận được telemetry từ dashboard.

| Hạng mục | Giá trị |
| --- | --- |
| Project | `virtual-farm-lab` |
| Cluster | `vfl-gke-cluster` |
| Zone | `asia-southeast1-a` |
| Namespace | `virtual-farm-lab` |
| Image | `asia-southeast1-docker.pkg.dev/virtual-farm-lab/vfl-images/vfl-app:main-20261120` |
| Service dashboard | `vfl-dashboard-lb` |
| IP demo lúc bàn giao | [http://34.21.195.244](http://34.21.195.244) |
| Manifest | [gke-dashboard.yaml](gke-dashboard.yaml) |
| Cấu hình MQTT | [mosquitto.conf](../mosquitto/mosquitto.conf) |

## Kết nối và kiểm tra

Dùng tài khoản Google đã được cấp quyền vào project và máy đã cài `gcloud`, `kubectl` cùng `gke-gcloud-auth-plugin`.

```bash
gcloud container clusters get-credentials vfl-gke-cluster \
  --zone=asia-southeast1-a --project=virtual-farm-lab
kubectl -n virtual-farm-lab get pods,svc
```

Mở dashboard theo cột `EXTERNAL-IP`. Để kiểm tra telemetry, chạy lệnh dưới đây rồi thực hiện thao tác trên dashboard.

```bash
kubectl -n virtual-farm-lab exec -it deployment/mosquitto-broker -- \
  mosquitto_sub -h localhost -p 1883 -t '#' -v
```

## Dựng lại dashboard khi cần

Chạy từ thư mục chứa `deploy/`. Nếu namespace chưa có, tạo bằng `kubectl create namespace virtual-farm-lab`.

```bash
kubectl -n virtual-farm-lab create configmap vfl-mosquitto-config \
  --from-file=mosquitto.conf=deploy/mosquitto/mosquitto.conf \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -f deploy/k8s/gke-dashboard.yaml
kubectl -n virtual-farm-lab rollout status deployment/mosquitto-broker
kubectl -n virtual-farm-lab rollout status deployment/vfl-streamlit-dashboard
```

Nếu Service `vfl-dashboard-lb` chưa có, tạo bằng lệnh sau. Service cấp địa chỉ công khai và có thể phát sinh phí.

```bash
kubectl -n virtual-farm-lab expose deployment vfl-streamlit-dashboard \
  --name=vfl-dashboard-lb --type=LoadBalancer --port=80 --target-port=8501
kubectl -n virtual-farm-lab get svc vfl-dashboard-lb -w
```

## Việc Người 2 cần làm

1. Chạy thử FastAPI với image đã bàn giao. Xác nhận endpoint, payload và phản hồi của Task A (`/irrigate-event`) và Task B (`/status`).
2. Cài Knative Serving và lớp mạng tương thích trên GKE. Dùng cùng image và cấu hình tài nguyên tương đương cho Kubernetes Deployment đối chứng giữ một replica và Knative Service có thể scale về 0.
3. Đo cold start, warm start, scale-to-zero, burst 20 request đồng thời và uptime Task B. Lưu mã HTTP, độ trễ, số Pod theo thời gian và log. Ghi rõ phép đo chạy trên GKE hay k3d.
4. Bàn giao manifest, script benchmark, log thô, bảng so sánh và hướng dẫn chạy lại.

Nút **Tưới ngay** hiện xử lý mô phỏng trong Streamlit. MQTT chuyển telemetry nội bộ và SQLite lưu số đo tổng hợp trong Pod dashboard. Bản triển khai này chưa gắn ổ lưu bền cho SQLite. Phần thử nghiệm FastAPI và Knative được chạy riêng.
