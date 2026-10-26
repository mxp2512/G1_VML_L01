#!/usr/bin/env bash
echo "Đang đóng tất cả port-forward..."
pkill -f "kubectl port-forward svc/task-a-traditional" 2>/dev/null || true
pkill -f "kubectl port-forward svc/task-b-traditional" 2>/dev/null || true
echo "✅ Đã đóng cổng thành công!"
