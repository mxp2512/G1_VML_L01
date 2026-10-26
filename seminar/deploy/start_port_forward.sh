#!/usr/bin/env bash

# ==============================================================================
# start_port_forward.sh — Mở cổng truy cập trực tiếp cho Traditional Services
# Giúp Huy bắn tải vào Task A & B Traditional dễ dàng qua localhost:8081 và 8082
# ==============================================================================

export PATH="$HOME/.local/bin:$PATH"

# Dọn dẹp tiến trình cũ nếu có
pkill -f "kubectl port-forward svc/task-a-traditional" 2>/dev/null || true
pkill -f "kubectl port-forward svc/task-b-traditional" 2>/dev/null || true

echo "Đang mở cổng port-forward ra localhost..."
kubectl port-forward svc/task-a-traditional 8081:8080 > /dev/null 2>&1 &
PID_A=$!

kubectl port-forward svc/task-b-traditional 8082:8080 > /dev/null 2>&1 &
PID_B=$!

sleep 2

echo "=========================================================="
echo "✅ CÁC ENDPOINT ĐÃ SẴN SÀNG CHO HUY BENCHMARK:"
echo "=========================================================="
echo "1. Task A Knative (Serverless):   http://task-a-knative.default.127.0.0.1.sslip.io"
echo "2. Task A Traditional (Always-on): http://127.0.0.1:8081"
echo "3. Task B Knative (Serverless):   http://task-b-knative.default.127.0.0.1.sslip.io"
echo "4. Task B Traditional (Always-on): http://127.0.0.1:8082"
echo ""
echo "Để dừng mở cổng sau khi test xong, chạy: ./stop_port_forward.sh"
