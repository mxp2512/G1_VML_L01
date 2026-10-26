#!/usr/bin/env bash
set -e

# ==============================================================================
# build_images.sh — Đóng gói Docker Images từ code của Nam và nạp vào K8s
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
CLUSTER_NAME="knative-cluster"

echo "=========================================================="
echo "🐳 [1] ĐÓNG GÓI DOCKER IMAGE CHO TASK A (Short-lived Event)"
echo "=========================================================="
cd "$ROOT_DIR"

docker build \
    --target task-a \
    -t task-a:latest \
    -f core_benchmark/Dockerfile .

echo "=========================================================="
echo "🐳 [2] ĐÓNG GÓI DOCKER IMAGE CHO TASK B (Long-running Sim)"
echo "=========================================================="
docker build \
    --target task-b \
    -t task-b:latest \
    -f core_benchmark/Dockerfile .

echo "=========================================================="
echo "🚚 [3] NẠP IMAGE TRỰC TIẾP VÀO CỤM K3D (Không cần Docker Hub)"
echo "=========================================================="
if command -v k3d &> /dev/null && k3d cluster list | grep -q "$CLUSTER_NAME"; then
    echo "Nạp task-a:latest và task-b:latest vào cụm '$CLUSTER_NAME'..."
    k3d image import task-a:latest task-b:latest -c "$CLUSTER_NAME"
    echo "✅ Đã nạp images vào cụm thành công!"
else
    echo "⚠️ Chú ý: Cụm k3d chưa chạy hoặc không tìm thấy. Nếu dùng Minikube, hãy chạy: minikube image load task-a:latest task-b:latest"
fi

echo "🎉 Hoàn tất build và nạp image!"
