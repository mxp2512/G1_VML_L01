#!/usr/bin/env bash

# ==============================================================================
# test_task_b_contrast.sh — Đối chứng Task B (Long-running Simulation)
# Chứng minh: FaaS làm đứt gãy tiến trình chạy nền liên tục (Stateless)
# trong khi Traditional K8s Pod duy trì uptime liên tục (Stateful / Daemon)
# ==============================================================================

export PATH="$HOME/.local/bin:$PATH"

echo "=========================================================="
echo "🏢 [1] KIỂM TRA TASK B TRÊN TRADITIONAL K8S (Always-on Pod)"
echo "=========================================================="
echo "Lấy uptime từ Pod task-b-traditional đang chạy 24/7 trong cụm:"
TRADITIONAL_STATUS=$(kubectl exec deployment/task-b-traditional -- python3 -c \
  "import urllib.request, json; res=json.loads(urllib.request.urlopen('http://localhost:8080/status').read().decode()); print(f\"Uptime: {res['uptime_seconds']:.1f}s | Mode: {res['mode']}\")")
echo "👉 Kết quả: $TRADITIONAL_STATUS"
echo "💡 Nhận xét: Tiến trình chạy liên tục không bị ngắt quãng, duy trì trạng thái mô phỏng."

echo ""
echo "=========================================================="
echo "⚡ [2] KIỂM TRA TASK B TRÊN KNATIVE (Serverless)"
echo "=========================================================="
echo "Gửi request đến task-b-knative:"
KNATIVE_RES=$(curl -s http://task-b-knative.default.127.0.0.1.sslip.io/status)
KNATIVE_UPTIME=$(echo "$KNATIVE_RES" | python3 -c \
  "import sys, json; res=json.load(sys.stdin); print(f\"Uptime: {res['uptime_seconds']:.1f}s | Mode: {res['mode']}\")" 2>/dev/null || echo "$KNATIVE_RES")
echo "👉 Kết quả: $KNATIVE_UPTIME"
echo "💡 Nhận xét: Uptime bị reset về ~0s vì Knative vừa phải tạo một container mới toanh (Cold Start)!"
echo "   Khi hết request, Knative sẽ tắt Pod này $\rightarrow$ Toàn bộ trạng thái vòng lặp mô phỏng bị xóa sạch!"
