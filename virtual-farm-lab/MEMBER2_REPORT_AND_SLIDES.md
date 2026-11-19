# Nội Dung Báo Cáo & Thuyết Trình — Thành Viên 2 (IoT Sensor Stream, MQTT Pipeline & Serverless FaaS Trigger)

> Tài liệu này được biên soạn sẵn theo ngôn ngữ **dễ hiểu, trực quan**, chia theo đúng cấu trúc **Báo cáo (Chương 4, 5, 6, 7)**, **Slide thuyết trình** và **Câu hỏi vấn đáp (Q&A)** để Thành viên 2 sử dụng ngay.

---

## 1. Tóm tắt vai trò của Thành viên 2 (Nói trong 30 giây mở đầu)

Trong dự án **Virtual Farm Lab**, nếu Thành viên 1 xây dựng "trái tim vật lý" (mô phỏng thời tiết, đất, nước, cây trồng) và Thành viên 3 làm "giao diện hiển thị" (Dashboard), thì **Thành viên 2 đóng vai trò là "hệ thần kinh và mạch máu dữ liệu" của toàn bộ nông trại**:

1. **Tầng Cảm biến ảo (Virtual Sensor Layer):** Biến các con số vật lý lý tưởng thành số đo cảm biến thực tế (có nhiễu, có sai số, có lỗi mất gói hoặc kẹt giá trị) và lấy mẫu thích ứng theo ngày/đêm.
2. **Đường ống truyền tin MQTT (Producer – Broker – Consumer):** Đóng gói bản tin JSON đẩy qua Mosquitto Broker theo thời gian thực.
3. **Cầu nối kích hoạt Serverless FaaS (Event-Driven Trigger):** Lọc ra các **sự kiện bất thường** (như độ ẩm đất tụt dưới ngưỡng hạn hán 22%) để đánh thức hàm **Knative FaaS**, nhận khuyến nghị và tự động bật van tưới (khép kín vòng lặp điều khiển).
4. **Lưu trữ lịch sử (SQLite & CSV Repository):** Ghi nhận toàn bộ chuỗi thời gian cảm biến, lịch sử lệnh điều khiển và thời gian phản hồi của FaaS.

---

## 2. Nội dung đưa vào Báo cáo (Chia theo từng Chương)

### 2.1. Đưa vào Chương 4 — System Design (Thiết kế hệ thống)

#### A. Sơ đồ luồng dữ liệu IoT – MQTT – Serverless FaaS
```text
[Mô hình Vật lý (TV1)]
         │ (Giá trị thật X(t))
         ▼
[1. Tầng Cảm biến ảo (AdaptiveSensorSuite)] ──► Cộng nhiễu ε(t), kiểm tra lỗi (Missing/Stuck)
         │ (Gói tin JSON Telemetry)
         ▼
[2. MQTT Broker (Mosquitto - Topic: farm/vfl-agro-01/telemetry)]
         │
         ├──► Luồng lưu trữ định kỳ ──► [Bảng SQLite: farm_telemetry]
         │
         └──► [3. TelemetryConsumer & Bộ lọc sự kiện (event_detector.py)]
                    │
                    ├── Độ ẩm ≥ 22% (Bình thường) ──► Bỏ qua (Giữ cho Knative FaaS Scale-to-Zero)
                    ├── Lỗi cảm biến (Missing/Stuck) ──► Ghi cảnh báo bảo trì (Không báo hạn hán giả)
                    └── Độ ẩm < 22% (Hạn hán) + Qua bộ lọc Cooldown (60 phút sim)
                               │
                               ▼ (HTTP POST /faas/telemetry-ingest)
                    [4. Knative Serverless FaaS Worker]
                               │ (Trả về: TRIGGER_DRIP_IRRIGATION + Thời gian chạy)
                               ▼
                    ┌──────────┴──────────┐
                    ▼                     ▼
      [Lưu bảng: faas_events]   [Tự động bật tưới 250L (irrigate)]
      (Đo Cold Start / RTT)     + Publish topic actuators/command
                                + Lưu bảng command_logs
```

#### B. Thiết kế Tầng Cảm biến ảo & Lấy mẫu thích ứng (Adaptive Sampling)
* **Công thức đo lường cảm biến:** Mỗi cảm biến đo giá trị thực $X(t)$ từ môi trường và cộng thêm nhiễu trắng Gaussian $\varepsilon(t) \sim \mathcal{N}(0, \sigma^2)$ cùng độ trôi hiệu chuẩn (drift):
  $$S(t) = \text{clamp}\big(X(t) + \varepsilon(t) + \text{drift}(t),\; S_{\min},\; S_{\max}\big)$$
* **Lấy mẫu thích ứng (Diurnal Adaptive Sampling):** Thay vì gửi dữ liệu cố định mỗi 10 phút suốt 24/24 gây tốn băng thông và pin IoT, hệ thống chia thành 3 khung giờ:
  * Ban ngày (`06:00 – 18:00`): Lấy mẫu mỗi **10 phút** (khi nhiệt độ và bốc hơi biến động mạnh).
  * Chiều tối (`18:00 – 22:00`): Giãn ra mỗi **30 phút**.
  * Ban đêm (`22:00 – 06:00`): Giãn ra mỗi **60 phút**.
  * *Hiệu quả:* Giảm **38.9%** số bản tin MQTT và dung lượng lưu trữ mà không làm mất thông tin quan trọng.

#### C. Thiết kế Cơ sở dữ liệu (SQLite Schema — `src/storage/repository.py`)
Hệ thống sử dụng SQLite gồm **3 bảng tách biệt** để phục vụ cả hiển thị thời gian thực lẫn phân tích kinh tế Cloud:
1. **`farm_telemetry`**: Lưu chuỗi thời gian các chỉ số môi trường (nhiệt độ, độ ẩm, VPD, PAR, gió, mưa) và chỉ số đất (độ ẩm, nhiệt độ đất, N-P-K, pH, EC).
2. **`faas_events`**: Lưu lịch sử mỗi lần hàm Serverless FaaS được kích hoạt, gồm `zone_id`, `trigger_reason`, `soil_moisture_pct`, `recommended_action`, và đặc biệt tách riêng 2 cột thời gian:
   * `faas_exec_ms`: Thời gian tính toán thuần bên trong hàm FaaS.
   * `http_rtt_ms`: Tổng thời gian khứ hồi HTTP từ Consumer tới Knative (chênh lệch giữa `http_rtt_ms` và `faas_exec_ms` ở lần gọi đầu tiên chính là **độ trễ Cold Start** khi Knative dựng Pod từ 0 lên 1).
3. **`command_logs`**: Lưu vết mọi lệnh điều khiển (`irrigate`, `fertilize`,...) kèm nguồn kích hoạt.

---

### 2.2. Đưa vào Chương 5 — Implementation (Chi tiết hiện thực hóa)

Phần của Thành viên 2 được tổ chức thành các module độc lập, dễ kiểm thử:

| File mã nguồn | Chức năng chính đã hiện thực |
| :--- | :--- |
| `src/sensors/base.py` & `soil_moisture.py` | Lớp cơ sở `Sensor` và `AdaptiveSensorSuite`: quản lý 6 cảm biến trạm thời tiết và 9 cảm biến trên mỗi phân khu (zone), hỗ trợ 4 trạng thái (`OK`, `HIGH_NOISE`, `MISSING_PACKET`, `STUCK_AT_FAULT`). |
| `src/communication/mqtt_client.py` | Bọc thư viện `paho-mqtt`, tự động chuyển sang chế độ `LOCAL_BUS_FALLBACK` (truyền sự kiện trực tiếp trong bộ nhớ) nếu chưa bật Mosquitto Broker, giúp hệ thống luôn chạy được ở mọi môi trường. |
| `src/communication/event_detector.py` | Hàm thuần `detect_events()` quét gói telemetry để phát hiện vùng đất khô hạn (`< 22%`) hoặc cảm biến lỗi; đi kèm lớp `Cooldown` chặn gửi lặp trong 60 phút mô phỏng. |
| `src/communication/faas_client.py` | Chuyển đổi dữ liệu cảm biến nhiều tầng sang schema phẳng `FaaSTelemetryEvent`, gọi HTTP POST tới Knative FaaS bằng thư viện chuẩn `urllib`, đo `http_rtt_ms` và bắt mọi lỗi mạng để không bao giờ làm sập hệ thống. |
| `src/communication/consumer.py` | Dịch vụ `TelemetryConsumer` kết nối toàn bộ luồng: nhận MQTT $\rightarrow$ lọc sự kiện $\rightarrow$ gọi FaaS $\rightarrow$ lưu SQLite $\rightarrow$ tự động ra lệnh tưới 250L khi FaaS trả về `TRIGGER_DRIP_IRRIGATION`. |
| `src/storage/repository.py` | Quản lý đọc/ghi an toàn với `contextlib.closing` và xuất dữ liệu ra CSV. |

---

### 2.3. Đưa vào Chương 6 & 7 — Experiments & Results (Thực nghiệm & Kết quả)

#### A. Kết quả kiểm thử đơn vị (Unit Testing)
Đã xây dựng **24 bài kiểm thử tự động (100% PASSED)** chia làm 4 bộ test:
* `test_repository_faas.py` (5 test): Kiểm tra ghi/đọc bảng `faas_events`, `command_logs`, giới hạn bản ghi mới nhất và xóa sạch khi Reset.
* `test_event_detector.py` (7 test): Kiểm tra phát hiện hạn hán, xử lý gói tin `None` (`MISSING_PACKET`), chống báo hạn hán giả khi cảm biến bị kẹt (`STUCK_AT_FAULT`), và cơ chế `Cooldown`.
* `test_faas_client.py` (6 test): Kiểm tra ánh xạ tên trường cảm biến sang API FaaS và khả năng chịu lỗi khi mất kết nối mạng.
* `test_consumer.py` (6 test): Kiểm tra khép kín luồng từ lúc publish MQTT tới lúc gọi FaaS và tự động kích hoạt tưới.

#### B. Kết quả chạy thực nghiệm kịch bản Hạn hán (`drought`, 144 bước = 24 giờ mô phỏng)

| Chỉ số đo lường | Kịch bản 1: FaaS Server đang tắt (Test chịu lỗi) | Kịch bản 2: Bật FaaS Server thật (Vòng lặp khép kín) | Ý nghĩa kỹ thuật |
| :--- | :---: | :---: | :--- |
| Tổng số bước mô phỏng (`steps`) | 144 (24 giờ) | 144 (24 giờ) | Mỗi bước = 10 phút mô phỏng |
| Số bản tin MQTT gửi đi (`samples_taken`) | 88 | 92 | Nhờ Adaptive Sampling, tiết kiệm **38.9%** băng thông so với gửi cố định 144 lần |
| Số sự kiện độ ẩm thấp phát hiện (`events`) | 32 | **11** | Khi có FaaS bật tưới tự động, đất được cấp nước kịp thời nên số lần rơi vào hạn hán giảm từ 32 xuống 11 |
| Số lần bị Cooldown chặn (`suppressed`) | 12 | **0** | Tưới nước ngay giúp độ ẩm vượt lên trên 22%, không bị kẹt ở trạng thái khô hạn |
| Số lần gọi HTTP tới FaaS (`faas_calls`) | 20 | **11** | Chỉ gọi FaaS đúng 11 lần trong 24 giờ $\rightarrow$ thời gian còn lại Knative hoàn toàn **Scale-to-Zero** |
| Số lệnh tưới tự động kích hoạt (`commands`) | 0 (ghi nhận 20 lỗi vào DB, **không sập app**) | **11 lệnh tưới (250L/lần)** | Chứng minh tính chịu lỗi (Fault Tolerance) và khả năng điều khiển tự động |
| Thời gian xử lý trung bình (`faas_exec_ms` / `http_rtt_ms`) | — | `~0.02 ms` / `~2.67 ms` (Warm) | Ghi nhận chính xác vào bảng `faas_events` trong SQLite |

---

## 3. Gợi ý Slide & Lời thoại Thuyết trình cho Thành viên 2 (Khoảng 2–3 phút)

Bạn có thể làm **2 Slide** cho phần của mình:

### Slide 1: Kiến trúc Luồng Cảm biến IoT & Đường ống MQTT
* **Nội dung đặt lên Slide:**
  * Sơ đồ khối ngắn gọn: `Virtual Sensors (Noise + Faults + Adaptive Sampling)` $\rightarrow$ `MQTT Broker` $\rightarrow$ `Consumer & SQLite`.
  * 3 điểm nhấn:
    1. **15 kênh cảm biến** có nhiễu Gaussian & 4 chế độ lỗi phần cứng.
    2. **Adaptive Sampling** theo chu kỳ ngày/đêm giúp **tiết kiệm 38.9% băng thông**.
    3. **Dual-mode MQTT Client:** Chạy với Mosquitto Broker trên Cloud hoặc tự chuyển về Local Bus khi chạy độc lập.
* **Lời thoại gợi ý:**
  > *"Tiếp theo, em xin trình bày phần Đường ống dữ liệu IoT và MQTT. Thay vì lấy trực tiếp các con số lý tưởng từ mô hình toán học, nhóm em xây dựng một tầng Cảm biến ảo cộng thêm nhiễu Gaussian và giả lập các lỗi thực tế ngoài đồng ruộng như đứt dây (Missing Packet) hay kẹt giá trị (Stuck-at Fault). Đặc biệt, cảm biến áp dụng cơ chế lấy mẫu thích ứng: ban ngày lấy mẫu mỗi 10 phút, nhưng ban đêm giãn ra 60 phút, giúp tiết kiệm gần 39% băng thông và năng lượng."*

### Slide 2: Cầu nối Sự kiện kích hoạt Serverless FaaS (Closed-Loop Control)
* **Nội dung đặt lên Slide:**
  * Sơ đồ nhánh quyết định ở Consumer: Bình thường (Lưu DB) vs. Bất thường `< 22%` (Gọi Knative FaaS $\rightarrow$ Tự động tưới).
  * Bảng kết quả thực nghiệm kịch bản `drought` (11 lần gọi FaaS / 24 giờ, 11 lần tự động tưới cứu cây).
* **Lời thoại gợi ý:**
  > *"Điểm kết nối quan trọng nhất giữa phần IoT của em và phần Serverless trong Seminar là bộ lọc sự kiện ở MQTT Consumer. Nếu mỗi bản tin cảm biến gửi về đều gọi FaaS thì Pod Knative sẽ phải bật 24/7, làm mất ý nghĩa Scale-to-Zero. Do đó, Consumer của em đóng vai trò một người gác cổng: ở các bước bình thường, nó chỉ âm thầm lưu SQLite. Chỉ khi phát hiện độ ẩm vùng đất tụt dưới 22% và thỏa mãn thời gian Cooldown, Consumer mới bắn HTTP request đánh thức Knative FaaS. Khi FaaS trả về khuyến nghị tưới nhỏ giọt, Consumer lập tức kích hoạt lệnh tưới 250 lít nước về lại nông trại, tạo thành vòng lặp điều khiển tự động hoàn chỉnh."*

---

## 4. Bộ câu hỏi Vấn đáp (Q&A) giảng viên rất hay hỏi phần của bạn

**Câu 1: Tại sao phải tự viết code giả lập lỗi cảm biến (`missing`, `stuck`, `noisy`) mà không để chạy tự nhiên trên mạng?**
* **Trả lời:** Vì giao thức MQTT chạy trên nền TCP và các container nằm trong cùng mạng nội bộ Cloud nên gần như không bao giờ tự rớt gói tin. Hơn nữa, lỗi phần cứng ngoài đồng ruộng như cảm biến bị bùn bám gây **kẹt một giá trị cố định (`STUCK_AT_FAULT`)** thì mạng hoàn toàn bình thường nhưng số đo lại sai. Việc chủ động giả lập giúp nhóm kiểm chứng được bộ lọc của Consumer không bị đánh lừa (không báo hạn hán giả khi cảm biến bị kẹt ở con số thấp) và chủ động bật lỗi ngay trong 5 phút demo.

**Câu 2: Nếu độ ẩm đất đang ở mức 20% (hạn hán), nước tưới chưa kịp ngấm ngay thì ở các phút tiếp theo Consumer có gọi FaaS dồn dập liên tục không?**
* **Trả lời:** Dạ không, vì em đã thiết kế bộ lọc **`Cooldown`** tính theo phút mô phỏng (mặc định 60 phút cho mỗi cặp `(zone_id, lý do)`). Khi vùng `Z-01` vừa gọi FaaS xong, các bản tin tiếp theo của `Z-01` sẽ được đếm vào biến `suppressed` (bị chặn tạm thời) để chờ nước tưới ngấm vào đất, trong khi vùng khác như `Z-02` nếu bị hạn hán thì vẫn được gọi FaaS bình thường.

**Câu 3: Nếu dịch vụ Serverless FaaS trên Cloud đang bị quá tải hoặc mất kết nối thì hệ thống mô phỏng nông trại có bị treo hay sập không?**
* **Trả lời:** Dạ hoàn toàn không. Trong `faas_client.py` và `consumer.py`, toàn bộ lệnh gọi mạng đều có `timeout` và bắt ngoại lệ an toàn. Khi FaaS không phản hồi (như nhóm đã test thực tế 20 lần lỗi kết nối liên tiếp), Consumer vẫn ghi nhận một bản ghi `success = 0` vào bảng `faas_events` để Dashboard hiển thị cảnh báo lỗi hạ tầng, còn vòng lặp mô phỏng nông trại vẫn chạy đến hết 100% số bước.

**Câu 4: Nhóm thuê cụm Google Cloud trả tiền theo tháng (Node luôn bật), vậy việc Consumer lọc sự kiện để FaaS Scale-to-Zero có lợi ích gì?**
* **Trả lời:** Khi thuê gói tháng trên GKE, dung lượng RAM và CPU của cụm là cố định và hạn chế. Các thành phần chạy 24/7 như Simulator, MQTT Broker và Dashboard đã chiếm phần nền tài nguyên. Nhờ Consumer chỉ gọi FaaS khi có sự kiện bất ngờ (chỉ 11 lần trong suốt 24 giờ mô phỏng hạn hán), các Pod xử lý sự kiện bình thường co về 0 (chiếm 0 MB RAM, 0 CPU), nhường toàn bộ tài nguyên cụm cho Simulator và Dashboard chạy mượt mà.
