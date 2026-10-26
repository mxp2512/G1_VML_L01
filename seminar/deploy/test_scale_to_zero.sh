#!/usr/bin/env bash

# ==============================================================================
# test_scale_to_zero.sh — Script kiểm chứng Scale-to-Zero & Cold Start
# Dành cho Phúc & Huy kiểm tra trực tiếp và lấy số liệu demo
# ==============================================================================

export PATH="$HOME/.local/bin:$PATH"
SERVICE_URL="http://task-a-knative.default.127.0.0.1.sslip.io"

echo "=========================================================="
echo "🔍 BƯỚC 1: KIỂM TRA SỐ LƯỢNG POD CỦA TASK-A-KNATIVE TRƯỚC REQUEST"
echo "=========================================================="
echo "Lệnh: kubectl get pods -l serving.knative.dev/service=task-a-knative"
PODS=$(kubectl get pods -l serving.knative.dev/service=task-a-knative --no-headers 2>/dev/null || true)

if [ -z "$PODS" ]; then
    echo "🌟 KẾT QUẢ: 0 POD! (Đang ở trạng thái Scale-to-Zero hoàn hảo - không tốn 1 giọt CPU/RAM nào)"
else
    echo "Hiện đang có pod tồn tại từ đợt chạy trước:"
    echo "$PODS"
    echo "Đang chờ pod tắt hẳn về 0 (nếu còn retention period)..."
fi

echo ""
echo "=========================================================="
echo "⚡ BƯỚC 2: GỬI REQUEST ĐẦU TIÊN (KÍCH HOẠT COLD START)"
echo "=========================================================="
echo "Gửi POST request tới: $SERVICE_URL/irrigate-event"

PAYLOAD='{
  "soil_moisture": 30.0,
  "soil_temperature": 25.0,
  "water_liters": 5.0,
  "rainfall_mm": 0.0,
  "humidity": 60.0
}'

START_TIME=$(date +%s%N)
RESPONSE=$(curl -s -w "\nHTTP_STATUS:%{http_code}\nTIME_TOTAL:%{time_total}s\n" \
    -X POST "$SERVICE_URL/irrigate-event" \
    -H "Content-Type: application/json" \
    -d "$PAYLOAD")

echo "--- Phản hồi từ Serverless Function ---"
echo "$RESPONSE"

echo ""
echo "=========================================================="
echo "👀 BƯỚC 3: KIỂM TRA POD VỪA ĐƯỢC ĐẺ RA (AUTO-SCALED 0 -> 1)"
echo "=========================================================="
kubectl get pods -l serving.knative.dev/service=task-a-knative

echo ""
echo "=========================================================="
echo "🔥 BƯỚC 4: GỬI REQUEST THỨ HAI (WARM START)"
echo "=========================================================="
echo "Vì Pod đã sẵn sàng trong RAM, độ trễ sẽ giảm xuống mức tối thiểu (không bị Cold Start nữa):"
curl -s -w "\nHTTP_STATUS:%{http_code}\nTIME_TOTAL:%{time_total}s\n" \
    -X POST "$SERVICE_URL/irrigate-event" \
    -H "Content-Type: application/json" \
    -d "$PAYLOAD"

echo ""
echo "=========================================================="
echo "⏳ BƯỚC 5: QUAN SÁT CƠ CHẾ SCALE-TO-ZERO TỰ ĐỘNG THU HỒI TÀI NGUYÊN"
echo "=========================================================="
echo "Theo cấu hình (retention 30s), sau 30-40 giây không còn request nào,"
echo "Knative Autoscaler sẽ tự động kết liễu Pod để đưa số lượng về 0."
echo "Đang theo dõi (bấm Ctrl+C để thoát bất cứ lúc nào)..."
kubectl get pods -l serving.knative.dev/service=task-a-knative -w
