# Seminar: Serverless Computing on Knative

> **Đề tài:** Đánh giá thực nghiệm hiệu năng và chi phí của Serverless Computing trên nền tảng Knative: Bài toán Short-lived Events đối chứng Long-running Workloads  
> **Topic:** Empirical Evaluation of Performance and Cost in Serverless Computing using Knative: Short-lived Events vs. Long-running Workloads  
> **Môn học:** Cloud Computing & Mini-Project  
> **Nhóm thực hiện:** Nhóm 1 / L01

---

## 👥 Phân công nhiệm vụ thành viên

| Thành viên | Nhiệm vụ chính | Thư mục phụ trách | Deliverables |
| :--- | :--- | :--- | :--- |
| **Nam** | Backend / Simulation Models | `seminar/core_benchmark/` | Mã nguồn Task A (Event), Task B (Continuous Sim), Physics model |
| **Phúc** | Cloud & DevOps (K8s / Knative) | `seminar/deploy/` | Setup k3d cluster, Knative Serving, K8s manifests, Scale-to-Zero tests |
| **Huy** | Benchmark & Visualization | `seminar/core_benchmark/` | Chạy test latency, burst load, thu thập metrics và vẽ charts |
| **Nhân** | Content & Slide Presentation | `seminar/docs/`, `seminar/slides/` | Tổng hợp kết quả, xây dựng nội dung bài thuyết trình seminar |

---

## 📁 Cấu trúc thư mục Seminar

```text
seminar/
├── README.md               # Tài liệu tổng quan seminar (file này)
├── core_benchmark/         # Mã nguồn Python mô phỏng 2 dummy tasks (Nam & Huy)
│   ├── physics_models.py   # Mô hình tính toán vật lý (chia sẻ cho cả VML Project)
│   ├── task_a_event.py     # Task A: Short-lived Event Worker (FastAPI)
│   ├── task_b_sim.py       # Task B: Long-running Continuous Simulation (FastAPI)
│   ├── cost_model.py       # Mô hình tính toán chi phí FaaS vs Always-on
│   ├── harness.py          # Script đo đạc độ trễ và cold start
│   ├── visualize.py        # Vẽ biểu đồ kết quả (crossover point, latency distribution)
│   ├── charts/             # Biểu đồ xuất ra phục vụ slide thuyết trình
│   ├── results/            # Dữ liệu đo đạc thực nghiệm (JSON)
│   └── Dockerfile          # Multi-stage Dockerfile đóng gói 2 task
├── deploy/                 # Hạ tầng K8s và Knative Serving (Phúc)
│   ├── setup_knative_k3d.sh# Script 1-click tự động dựng cụm K8s & Knative Serving
│   ├── build_images.sh     # Script đóng gói Docker images và nạp vào cụm local
│   ├── deploy_all.sh       # Script triển khai toàn bộ Knative & K8s Deployments
│   ├── test_scale_to_zero.sh # Script kiểm chứng Scale-to-Zero & Cold Start
│   ├── test_burst_scaling.sh # Script kiểm chứng tự động scale-out khi có tải dồn dập
│   ├── test_task_b_contrast.sh # Script đối chứng Task B giữa Knative vs Traditional
│   ├── start_port_forward.sh # Mở cổng localhost để Huy cắm script benchmark
│   ├── stop_port_forward.sh  # Đóng các cổng port-forward
│   ├── task-a-knative.yaml   # Knative Service cho Task A (scale-to-zero)
│   ├── task-a-traditional.yaml # K8s Deployment cho Task A (Always-on baseline)
│   ├── task-b-knative.yaml   # Knative Service cho Task B (giới hạn của FaaS)
│   ├── task-b-traditional.yaml # K8s Deployment cho Task B (Daemon process)
│   └── HANDOVER_FOR_HUY.md   # Hướng dẫn chi tiết bàn giao cho Huy
└── docs/                   # Tài liệu kế hoạch & đề cương seminar
    ├── seminar_plan.html
    └── serverless_benchmark_plan.html
```

---

## 🚀 Hướng dẫn nhanh cho các thành viên

### 1. Dành cho Phúc (DevOps):
```bash
cd seminar/deploy
./setup_knative_k3d.sh       # Dựng cụm k3d + Knative Serving
./build_images.sh            # Build container
./deploy_all.sh              # Triển khai manifests
./test_scale_to_zero.sh      # Kiểm chứng Scale-to-zero & Cold-start
./start_port_forward.sh      # Mở cổng bàn giao cho Huy
```

### 2. Dành cho Huy (Benchmark & Phân tích):
Xem chi tiết tại [HANDOVER_FOR_HUY.md](deploy/HANDOVER_FOR_HUY.md).
```bash
# Đo đạc tải và xuất biểu đồ
cd seminar/core_benchmark
python3 run_all.py --charts
```

### 3. Dành cho Nhân (Slide thuyết trình):
Lấy toàn bộ biểu đồ đã sinh trong `seminar/core_benchmark/charts/` để đưa vào slide thuyết trình seminar.
