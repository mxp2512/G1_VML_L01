#!/usr/bin/env bash
set -e

# ==============================================================================
# setup_knative_k3d.sh — Tự động khởi tạo cụm Kubernetes & Knative Serving
# Dành cho Phúc (Cloud & DevOps)
# ==============================================================================

echo "=========================================================="
echo "🚀 [BƯỚC 1] KIỂM TRA MÔI TRƯỜNG DOCKER & CÁC CÔNG CỤ CẦN THIẾT"
echo "=========================================================="

if ! command -v docker &> /dev/null; then
    echo "❌ Lỗi: Docker chưa được cài đặt hoặc chưa chạy!"
    echo "👉 Vui lòng cài Docker bằng lệnh:"
    echo "   sudo apt-get update && sudo apt-get install -y docker.io"
    echo "   sudo usermod -aG docker \$USER"
    echo "   (Sau đó đăng xuất và đăng nhập lại hệ thống)"
    exit 1
fi

# Cài kubectl nếu chưa có
if ! command -v kubectl &> /dev/null; then
    echo "📦 Đang tải kubectl (Kubernetes CLI)..."
    curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
    chmod +x kubectl
    mkdir -p "$HOME/.local/bin"
    mv kubectl "$HOME/.local/bin/"
    export PATH="$HOME/.local/bin:$PATH"
    echo "✅ Đã cài đặt kubectl vào ~/.local/bin/kubectl"
fi

# Cài k3d nếu chưa có (k3d chạy cụm k3s siêu nhẹ bên trong Docker)
if ! command -v k3d &> /dev/null; then
    echo "📦 Đang cài đặt k3d (K3s in Docker)..."
    curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash
fi

echo "=========================================================="
echo "🎯 [BƯỚC 2] KHỞI TẠO CỤM K3D VỚI CẤU HÌNH CHO KNATIVE"
echo "=========================================================="
CLUSTER_NAME="knative-cluster"

if k3d cluster list | grep -q "$CLUSTER_NAME"; then
    echo "ℹ️ Cụm k3d '$CLUSTER_NAME' đã tồn tại."
else
    echo "🌱 Đang tạo cụm K8s với k3d..."
    # Lưu ý: Cần tắt Traefik mặc định của k3s để Kourier (Ingress của Knative) chiếm port 80/8080
    k3d cluster create "$CLUSTER_NAME" \
        --port "80:80@loadbalancer" \
        --port "8080:8080@loadbalancer" \
        --k3s-arg "--disable=traefik@server:0" \
        --wait
    echo "✅ Đã tạo cụm '$CLUSTER_NAME' thành công!"
fi

echo "=========================================================="
echo "⚡ [BƯỚC 3] CÀI ĐẶT KNATIVE SERVING VÀ KOURIER INGRESS"
echo "=========================================================="
KNATIVE_VERSION="v1.14.0"

echo "1. Cài đặt Knative Serving CRDs..."
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-crds.yaml"

echo "Chờ CRDs sẵn sàng..."
kubectl wait --for=condition=Established --all crd --timeout=60s

echo "2. Cài đặt Knative Serving Core Components..."
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-core.yaml"

echo "3. Cài đặt Kourier (Ingress Controller siêu nhẹ cho Knative)..."
kubectl apply -f "https://github.com/knative-sandbox/net-kourier/releases/download/knative-${KNATIVE_VERSION}/kourier.yaml"

echo "Chờ Pods trong knative-serving khởi động..."
kubectl wait --namespace knative-serving --for=condition=ready pod --all --timeout=180s || true

echo "4. Cấu hình Kourier làm Ingress mặc định..."
kubectl patch configmap/config-network \
  --namespace knative-serving \
  --type merge \
  --patch '{"data":{"ingress-class":"kourier.ingress.networking.knative.dev"}}'

echo "5. Cấu hình Magic DNS (sslip.io) để gọi thẳng vào 127.0.0.1..."
kubectl patch configmap/config-domain \
  --namespace knative-serving \
  --type merge \
  --patch '{"data":{"127.0.0.1.sslip.io":""}}'

echo "6. Cho phép Knative nạp local images trực tiếp (không bắt buộc digest từ Docker Hub)..."
kubectl patch configmap/config-deployment \
  --namespace knative-serving \
  --type merge \
  --patch '{"data":{"registries-skipping-tag-resolving":"ko.local,dev.local,docker.io,index.docker.io"}}'

echo "=========================================================="
echo "🎉 HOÀN THÀNH! Cụm Knative Serving đã sẵn sàng."
echo "=========================================================="
echo "Kiểm tra trạng thái:"
kubectl get pods -n knative-serving
kubectl get pods -n kourier-system
