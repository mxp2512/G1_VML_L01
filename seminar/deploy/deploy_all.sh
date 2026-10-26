#!/usr/bin/env bash
set -e

# ==============================================================================
# deploy_all.sh — Triển khai toàn bộ Knative Services và K8s Deployments
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
export PATH="$HOME/.local/bin:$PATH"

echo "=========================================================="
echo "🚀 [1] TRIỂN KHAI KNATIVE SERVICES (Serverless / Scale-to-Zero)"
echo "=========================================================="
kubectl apply -f task-a-knative.yaml
kubectl apply -f task-b-knative.yaml

echo "=========================================================="
echo "🏢 [2] TRIỂN KHAI TRADITIONAL K8S DEPLOYMENTS (Always-on Baseline)"
echo "=========================================================="
kubectl apply -f task-a-traditional.yaml
kubectl apply -f task-b-traditional.yaml

echo "=========================================================="
echo "📊 [3] DANH SÁCH DỊCH VỤ VÀ TRẠNG THÁI"
echo "=========================================================="
echo "--- Knative Services (ksvc) ---"
kubectl get ksvc

echo ""
echo "--- Kubernetes Deployments ---"
kubectl get deployments

echo ""
echo "--- Pods hiện tại trong default namespace ---"
kubectl get pods

echo ""
echo "✅ Triển khai thành công!"
echo "💡 Lưu ý quan trọng cho đề tài seminar:"
echo "   - Pod của 'task-a-knative' ban đầu sẽ hiển thị 0 Pod (hoặc Terminating sau khi test xong) vì cơ chế Scale-to-Zero!"
echo "   - Pod của 'task-a-traditional' và 'task-b-traditional' sẽ LUÔN LUÔN ở trạng thái Running (Always-on)."
