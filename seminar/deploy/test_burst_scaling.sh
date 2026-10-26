#!/usr/bin/env bash

# ==============================================================================
# test_burst_scaling.sh — Kiểm nghiệm khả năng Scale-Out khi có Tải Đột Biến (Burst)
# Chứng minh Knative tự động scale từ 0 -> Nhiều Pod khi có tải dồn dập
# ==============================================================================

export PATH="$HOME/.local/bin:$PATH"
SERVICE_URL="http://task-a-knative.default.127.0.0.1.sslip.io"

echo "=========================================================="
echo "💥 BƯỚC 1: BẮN 20 REQUESTS ĐỒNG THỜI VÀO TASK-A-KNATIVE"
echo "=========================================================="
echo "Do cấu hình target concurrency = 5, khi nhận 20 requests dồn dập,"
echo "Knative Autoscaler sẽ phát hiện quá tải và tự động scale ra nhiều Pods!"
echo ""

PAYLOAD='{
  "soil_moisture": 30.0,
  "soil_temperature": 25.0,
  "water_liters": 5.0,
  "rainfall_mm": 0.0,
  "humidity": 60.0
}'

# Bắn 20 requests song song bằng subshell nền (&)
for i in {1..20}; do
  curl -s -X POST "$SERVICE_URL/irrigate-event" \
       -H "Content-Type: application/json" \
       -d "$PAYLOAD" > /dev/null &
done

echo "🚀 Đã bắn 20 requests đồng thời!"
echo ""
echo "=========================================================="
echo "👀 BƯỚC 2: QUAN SÁT SỐ LƯỢNG PODS TĂNG VỌT (SCALE-OUT)"
echo "=========================================================="
echo "Xem danh sách Pods của task-a-knative:"
sleep 1
kubectl get pods -l serving.knative.dev/service=task-a-knative

echo ""
echo "Đang theo dõi tự động co giãn trong 20 giây (Ctrl+C để dừng)..."
for i in {1..6}; do
  sleep 3
  echo "--- Giây $((i * 3)) ---"
  kubectl get pods -l serving.knative.dev/service=task-a-knative --no-headers | awk '{print $1, $2, $3, $5}'
done
