# Hướng Dẫn Deploy Virtual Farm Lab Trực Tiếp Trên Web Azure Portal (Dành Cho DevOps 1)

> **Thông tin hạ tầng:**
> - **VM:** `vfl-demo-vm` | **Resource group:** `rg-vfl-demo` | **Region:** `Malaysia West` | **Public IP:** `85.211.243.32`
> - **Repo:** `https://github.com/mxp2512/G1_VML_L01.git` (nhánh `main`, đã có sẵn bản sửa lỗi trùng `MQTT client_id`, `compose.azure.yml` và bộ script `deploy/azure-seminar/`).
> - **Cách chạy lệnh trên Web Azure Portal:**
>   Vào [https://portal.azure.com](https://portal.azure.com) → mở **`vfl-demo-vm`** → tab **Overview** đảm bảo trạng thái là **`Running`** (nếu `Stopped` thì bấm **Start**).
>   Sau đó vào menu trái **Operations → Run command** → chọn **RunShellScript** (hoặc bấm **`+ Create`** của Managed Run Command) để dán từng bước bên dưới và bấm **Run**.
>   *(Mẹo: Nếu tab Run command trên giao diện bị giới hạn theo vùng Malaysia West, mở **Azure Cloud Shell `>_`** ở góc trên bên phải Portal và bọc mỗi đoạn lệnh vào `az vm run-command invoke -g rg-vfl-demo -n vfl-demo-vm --command-id RunShellScript --scripts '...'`.)*

---

## BƯỚC 0: Chuẩn bị chung trên VM (Làm 1 lần duy nhất)

### 0.1. Tạo GitHub Token chỉ đọc (vì repo đang Private)
1. Vào GitHub → Avatar góc phải → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Chọn **Only select repositories** → `mxp2512/G1_VML_L01`, mục **Contents** chọn **Read-only**, đặt hạn `7 days` → bấm **Generate token** và copy chuỗi `<PAT_READONLY>`.

### 0.2. Cài Docker Engine, Compose v2, Git & Clone repo về `/opt/vfl`
Dán đoạn sau vào **RunShellScript** (thay `<PAT_READONLY>` bằng token vừa tạo) rồi bấm **Run**:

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

## PHẦN 1: DEPLOY PROJECT CHÍNH (Dashboard + Mosquitto + FastAPI)

### Bước 1.1: Khởi chạy 3 dịch vụ bằng `compose.azure.yml`
* **Nếu mở Dashboard trực tiếp trên Web qua IP `http://85.211.243.32:8501` (không dùng SSH Tunnel):** tạo thêm file `compose.http.override.yml` chỉ mở cổng `8501`, vẫn khóa `1883` và `8080` nội bộ.
* *(Nếu dùng SSH Tunnel trên máy DevOps 1 thì bỏ phần tạo `compose.http.override.yml`, chỉ chạy `docker compose -f compose.azure.yml up -d --build`.)*

Dán vào **RunShellScript**:

```bash
set -e
cd /opt/vfl/G1_VML_L01/virtual-farm-lab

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

### Bước 1.2: Mở cổng `8501` an toàn trên Web Azure Portal
1. Trên Azure Portal, vào `vfl-demo-vm` → **Networking → Network settings → Create port rule → Inbound port rule**.
2. Cấu hình:
   - **Source:** chọn **My IP address** *(hoặc **IP Addresses** điền IP máy thuyết trình `/32` — **KHÔNG** chọn `Any` để tránh quét port lạ; **KHÔNG** mở cổng `1883` hay `8080`)*.
   - **Destination port ranges:** `8501`
   - **Protocol:** `TCP` | **Action:** `Allow` | **Name:** `Allow-VFL-Dashboard-8501`
3. Mở trình duyệt trên máy bạn truy cập: **`http://85.211.243.32:8501`**
   - *(Hoặc nếu giữ bảo mật SSH Tunnel, không mở NSG 8501 mà chạy trên máy DevOps 1: `ssh -N -L 8501:127.0.0.1:8501 -L 8080:127.0.0.1:8080 devops2@85.211.243.32` rồi mở `http://localhost:8501`.)*

### Bước 1.3: Chạy kiểm thử Project (FastAPI, MQTT & Luồng hạn hán CLI)
Dán vào **RunShellScript** để lấy log kiểm thử nộp báo cáo:

```bash
cd /opt/vfl/G1_VML_L01/virtual-farm-lab

echo "=== 1. FASTAPI HEALTH & FAAS INGEST ==="
curl -i http://127.0.0.1:8080/health && echo ""
curl -s -X POST http://127.0.0.1:8080/faas/telemetry-ingest \
  -H "Content-Type: application/json" \
  -d '{"zone_id":"Z-01","soil_moisture_pct":18.2,"air_temp_c":34.5}' && echo ""

echo "=== 2. KIEM TRA CLIENT_ID TREN MOSQUITTO ==="
docker compose -f compose.azure.yml logs --tail=20 mosquitto

echo "=== 3. LUONG HAN HAN CLI (DUNG MOSQUITTO THAT) ==="
docker compose -f compose.azure.yml run --rm \
  -e MQTT_BROKER_HOST=mosquitto \
  -e FAAS_URL=http://vfl-faas-api:8080 \
  vfl-faas-api \
  python -m main --scenario drought --steps 144 --faas-url http://vfl-faas-api:8080
```
*(Khi vào Dashboard `http://85.211.243.32:8501`, qua tab **Farm Controls** bấm tưới thử và chụp ảnh số liệu thay đổi + ảnh log Mosquitto nhận telemetry.)*

---

## PHẦN 2: DEPLOY & BENCHMARK SEMINAR (k3d + Knative Serverless trên Azure VM)

> **Lưu ý quan trọng:**
> - Script `setup_seminar_azure.sh` sẽ tự tắt tạm `compose.azure.yml` để nhường RAM cho cụm Kubernetes `k3d` + Knative (tránh hết RAM trên VM).
> - Số liệu đo ở phần này phải ghi nhãn riêng là **Azure VM (`vfl-demo-vm` + `k3d` + Knative)**, giữ nguyên nhãn GKE cho số liệu Google Cloud trước đó.

### Bước 2.1: Cài `kubectl`, `k3d`, Knative Serving v1.14.0 & Deploy 2 workload đối chứng
Dán vào **RunShellScript** (lần đầu mất ~2–3 phút để tải K3s, Knative và build Docker image local):

```bash
cd /opt/vfl/G1_VML_L01/virtual-farm-lab/deploy/azure-seminar
chmod +x *.sh
./setup_seminar_azure.sh
```

### Bước 2.2: Chạy toàn bộ 5 bài Benchmark Seminar tự động
Vì toàn bộ 5 bài test mất ~3–4 phút (do phải chờ Pod co về 0 giữa các test), khi chạy qua Web **RunShellScript** nên cho chạy nền ghi log để tránh quá thời gian chờ của trình duyệt:

* **Lệnh 1 — Bắt đầu chạy benchmark ngầm:**
  ```bash
  cd /opt/vfl/G1_VML_L01/virtual-farm-lab/deploy/azure-seminar
  nohup ./benchmark_azure.sh > /tmp/azure_bench.log 2>&1 &
  echo "Benchmark started! PID=$!"
  ```

* **Lệnh 2 — Sau ~4 phút, bấm chạy lệnh này để xem toàn bộ kết quả & bảng tổng hợp:**
  ```bash
  tail -n 60 /tmp/azure_bench.log
  echo "=== SUMMARY ==="
  cat /opt/vfl/G1_VML_L01/virtual-farm-lab/deploy/azure-seminar/benchmark_results/summary.txt
  ```

### Bước 2.3: (Hoặc) Chạy từng màn ngắn nếu muốn chụp riêng từng phép đo trên Web
```bash
export KUBECONFIG=/root/.kube/config
KNATIVE_URL="http://vfl-faas-telemetry-worker.virtual-farm-lab.127.0.0.1.sslip.io:8088"
PAYLOAD='{"zone_id":"Z-01","soil_moisture_pct":18.2,"air_temp_c":34.5}'

# 1. Xem Pod dang o 0 (Scale-to-Zero) -> Goi Cold Start -> Goi Warm Start
kubectl -n virtual-farm-lab get ksvc,pods
curl -w "\nHTTP:%{http_code} TIME:%{time_total}s\n" -X POST "$KNATIVE_URL/faas/telemetry-ingest" -H "Content-Type: application/json" -d "$PAYLOAD"
curl -w "\nHTTP:%{http_code} TIME:%{time_total}s\n" -X POST "$KNATIVE_URL/faas/telemetry-ingest" -H "Content-Type: application/json" -d "$PAYLOAD"

# 2. Ban Burst 20 request dong thoi & xem so Pod scale len
for i in $(seq 1 20); do
  curl -s -o /dev/null -w "req=$i HTTP=%{http_code} time=%{time_total}s\n" \
    -X POST "$KNATIVE_URL/faas/telemetry-ingest" -H "Content-Type: application/json" -d "$PAYLOAD" &
done; wait
kubectl -n virtual-farm-lab get pods -l serving.knative.dev/service=vfl-faas-telemetry-worker

# 3. Chay mo phong han han 24h goi thang vao Knative tren Azure VM
docker run --rm --network host vfl-app:azure-local \
  python -m main --scenario drought --steps 144 --faas-url "$KNATIVE_URL"
```

---

## PHẦN 3: BẬT LẠI PROJECT & DỌN DẸP CHỐNG VƯỢT PHÍ AZURE

### 3.1. Chuyển từ Seminar về lại Project chính (`compose.azure.yml`)
```bash
k3d cluster stop vfl-seminar || true
cd /opt/vfl/G1_VML_L01/virtual-farm-lab
docker compose -f compose.azure.yml -f compose.http.override.yml up -d
docker compose -f compose.azure.yml ps
```

### 3.2. Checklist sau khi Demo / Nghiệm thu xong (Rất quan trọng!)
1. **Xóa rule cổng `8501`** (`Allow-VFL-Dashboard-8501`) trong mục **Networking → Network settings** trên Azure Portal.
2. **Thu hồi (Revoke) GitHub Token** `vfl-azure-readonly` trên GitHub.
3. **Bấm nút `Stop` VM trên Azure Portal (`vfl-demo-vm` → `Overview` → `Stop`)** và chờ trạng thái chuyển thành **`Stopped (deallocated)`** để ngừng tính tiền compute theo giờ (khác với lệnh tắt bên trong Linux, phải bấm Stop trên Azure Portal mới hết tính phí VM).
