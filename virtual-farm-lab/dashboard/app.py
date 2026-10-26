import json
import os
import random
import time
from datetime import datetime
import pandas as pd
import paho.mqtt.client as mqtt
import plotly.graph_objects as go
import streamlit as st

# Cấu hình biến môi trường kết nối MQTT (sẵn sàng cho Docker/K8s sau này)
MQTT_HOST = os.getenv("MQTT_BROKER_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_BROKER_PORT", 1883))
CONTROL_TOPIC = "farm/actuators/control"

st.set_page_config(page_title="Virtual Farm Lab", layout="wide", page_icon="🌱")

# Khởi tạo trạng thái lưu dữ liệu và nút bấm
if "history" not in st.session_state:
    st.session_state.history = []
if "is_watering" not in st.session_state:
    st.session_state.is_watering = False

# Hàm gửi lệnh điều khiển xuống hệ thống qua MQTT
def send_command(action, value):
    payload = {
        "timestamp": datetime.now().isoformat(),
        "action": action,
        "value": value
    }
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.connect(MQTT_HOST, MQTT_PORT, 5)
        client.publish(CONTROL_TOPIC, json.dumps(payload))
        client.disconnect()
        st.toast(f"Đã gửi lệnh: {action} -> {value}", icon="📡")
    except Exception:
        st.sidebar.caption("⚠️ Chưa kết nối MQTT Broker (Đang chạy mô phỏng cục bộ)")

# Sidebar điều khiển hệ thống
st.sidebar.title("🎮 Điều khiển Farm")
scenario = st.sidebar.selectbox("Kịch bản môi trường", ["Normal", "Drought", "Heavy Rain"])
if st.sidebar.button("Đổi kịch bản"):
    send_command("set_scenario", scenario.lower())

st.sidebar.markdown("---")
c1, c2 = st.sidebar.columns(2)
with c1:
    if st.button("💧 Bật tưới"):
        st.session_state.is_watering = True
        send_command("irrigation", "ON")
with c2:
    if st.button("🛑 Tắt tưới"):
        st.session_state.is_watering = False
        send_command("irrigation", "OFF")

if st.sidebar.button("🌱 Bón phân NPK"):
    send_command("fertilize", {"n": 10, "p": 5, "k": 5})

# Bộ sinh dữ liệu mô phỏng (Mock Data khi chưa có broker)
now = datetime.now()
prev_moisture = st.session_state.history[-1]["soil_moisture"] if st.session_state.history else 45.0
new_moisture = min(100.0, prev_moisture + 2.0) if st.session_state.is_watering else max(10.0, prev_moisture - 0.5)

st.session_state.history.append({
    "timestamp": now.strftime("%H:%M:%S"),
    "temperature": round(29.0 + random.uniform(-1.0, 1.0), 1),
    "soil_moisture": round(new_moisture, 1),
    "nitrogen": round(35.0 + random.uniform(-0.2, 0.2), 1)
})
if len(st.session_state.history) > 25:
    st.session_state.history.pop(0)

# Giao diện chính hiển thị thông số và biểu đồ
st.title("🌾 Virtual Farm Lab — Live Telemetry Dashboard")
latest = st.session_state.history[-1]

k1, k2, k3 = st.columns(3)
k1.metric("Nhiệt độ", f"{latest['temperature']} °C")
k2.metric("Độ ẩm đất", f"{latest['soil_moisture']} %", delta="Tưới nước" if st.session_state.is_watering else "-Bốc hơi")
k3.metric("Dinh dưỡng N", f"{latest['nitrogen']} mg/kg")

df = pd.DataFrame(st.session_state.history)
fig = go.Figure()
fig.add_trace(go.Scatter(x=df["timestamp"], y=df["soil_moisture"], mode="lines+markers", name="Độ ẩm đất (%)", line=dict(color="#059669")))
fig.add_trace(go.Scatter(x=df["timestamp"], y=df["temperature"], mode="lines+markers", name="Nhiệt độ (°C)", line=dict(color="#f86833")))
fig.update_layout(title="Biến thiên thông số theo thời gian", template="plotly_white", height=400)
st.plotly_chart(fig, use_container_width=True)

# Tự động cập nhật mỗi 2 giây
time.sleep(1)
st.rerun()