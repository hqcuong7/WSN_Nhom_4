# Kế hoạch & Phân công công việc — Báo cáo tiến độ Tuần 10–11 (EE4552)

- **Nhóm:** 04 (Lớp 173686)
- **Mục tiêu:** Hoàn thiện báo cáo tiến độ đến **Tuần 10–11** (T3 2-hop, T4 tải đa nút, T5 vị trí/vật cản, T6 mất Relay & khôi phục, Dashboard đa nút, và cập nhật 6 góp ý của cô).
- **Phạm vi tuần này:** Tạm bỏ qua lắp phần cứng pin 18650 / hàn mạch — chạy đo bằng nguồn USB & sạc dự phòng. Đo 2-hop quay video + lấy bảng kết quả & log (không cần demo trực tiếp trên lớp).
- **Mốc thời gian:**
  - **Cuối tuần (Thứ 7 – Chủ nhật):** Làm song song theo phân công.
  - **Sáng Thứ 2:** Gặp mặt đo thực địa tại trường (~60–75 phút) + quay video T3, T6.
  - **Trưa Thứ 2:** Đổ số liệu, vẽ đồ thị, ghép hoàn chỉnh file báo cáo `.docx`.
  - **Chiều Thứ 2:** Báo cáo tiến độ với giảng viên.

---

## 1. Phân công chi tiết cho 3 thành viên

### SV1 — Nguyễn Bá Tú (Báo cáo lý thuyết, So sánh MCU/Datasheet, Hỗ trợ đo T5)

**Cuối tuần (làm trước trên file báo cáo `.docx`):**
- [ ] **Sửa Bảng 1 (So sánh Wi-Fi vs Zigbee) theo datasheet có trích dẫn `[1], [2]`:** Dùng thông số thực tế của module **ESP32-C6-WROOM-1** (`P_TX = +20 dBm`, `I_TX Wi-Fi ≈ 280–340 mA` thay cho `70 mA`, `I_sleep ≈ 14–20 µA`, `802.15.4 TX ≈ 29–80 mA`).
- [ ] **Bổ sung bảng so sánh & biện luận chọn MCU** (`ESP32-C6-WROOM-1` & `ESP32 DOIT DevKit V1` — xem Phụ lục A bên dưới).
- [ ] **Hoàn thiện Mục 7 (Bảng lựa chọn phương án):** Thêm bảng xếp hạng tiêu chí có trọng số (PDR 25%, Hỗ trợ 2-hop & dễ kiểm chứng 25%, Phạm vi xuyên tường 20%, Chi phí/phần cứng sẵn có 15%, Năng lượng 15%) và chốt rõ **mục tiêu ưu tiên của mạng** (ưu tiên độ tin cậy `PDR ≥ 90%` & phạm vi 2-hop `~50 m`, đánh đổi năng lượng ở Relay cắm nguồn USB).
- [ ] **Tính giả thiết Link Budget (2,4 GHz):** Tính suy hao không gian tự do `FSPL(d)` + suy hao tường bê tông + dự phòng fading để chứng minh 1-hop vs 2-hop.
- [ ] **Hoàn thiện Mục 8 (Bảng topology & vai trò nút):** Điền đầy đủ theo địa chỉ logic phân cấp `1` (GW), `1.1` (Relay), `1.1.1` (N1), `1.1.2` (N2), giải thích giới hạn số thiết bị tối đa (`WSN_MAX_NODES = 5` / không gian địa chỉ `15×15`) và cơ chế **Private Network** (WPA2-PSK + lọc nhánh địa chỉ logic `1.1.y`).
- [ ] **Sửa các lỗi mâu thuẫn trong báo cáo:**
  - Thống nhất dải đo nhiệt độ giữa R1 (`0°C–60°C`) và NFR-01a (`-10°C–60°C`), sửa lỗi chính tả `00C` → `°C`, `"nhiệt độ và nhiệt độ"` → `"nhiệt độ và độ ẩm"`.
  - Bỏ **DHT11** làm thiết bị tham chiếu T1 ở bảng BOM (vì sai số `±2°C` kém hơn SHT30 `±0.2°C`).
  - Cộng lại đúng tổng chi phí BOM và đồng bộ con số giữa R3, BOM và NFR-05.
  - Cập nhật bảng định dạng bản tin Mục 3 theo chuẩn mới **27 byte DATA** (có `Humidity`, `RSSI`, `Prev RTT`) và **30 byte STOP**.
  - Đồng nhất R8: Gateway vừa xuất log UART (115200 baud) vừa mirror UDP lên Web Dashboard (xuất CSV mở bằng Excel).

**Sáng Thứ 2 (tại trường):**
- [ ] Quay clip điện thoại 4 bo đang chạy cho **T3**; bấm giờ & rút/cắm nguồn USB Relay cho **T6**.
- [ ] Cầm nút lá (cấp nguồn sạc dự phòng) di chuyển ra 3 mốc đo khoảng cách/vật cản cho **T5**.

**Trưa Thứ 2:**
- [ ] Chèn 2 sơ đồ Tree (của SV2) + bảng số liệu, đồ thị & ảnh Dashboard (của SV3) vào bản `.docx` hoàn chỉnh.

---

### SV2 — Hà Quốc Cường (Firmware 4 bo, Test trước 2-hop, Vẽ 2 sơ đồ Tree)

**Cuối tuần (tại nhà — đang giữ đủ 4 bo):**
- [ ] **Nạp firmware bản mới (`27B DATA + 30B STOP + địa chỉ 1.x.y`) cho đủ 4 bo** trong `D:\Studyspace\WSN\sht3x_wifi_2hop_espidf`:
  - `GW (1)` (`0x00`): `gateway` (`esp32`)
  - `Relay R (1.1)` (`0x10`): `relay_node` (`esp32c6`, `WSN_RELAY_INDEX = 1`)
  - `Leaf N1 (1.1.1)` (`0x11`): `sensor_node` (`esp32c6`, `PARENT=1`, `LEAF=1`, `M = 50`, `SAMPLE_PERIOD_MS = 2000`, `MAX_RETRIES = 0`)
  - `Leaf N2 (1.1.2)` (`0x12`): `sensor_node` (`esp32c6`, `PARENT=1`, `LEAF=2`, `M = 50`, `SAMPLE_PERIOD_MS = 2000`, `MAX_RETRIES = 0`)
- [ ] **Chạy test thông trước T3 (2-hop) ở nhà:** Đảm bảo không lỗi Wi-Fi/I²C, log 3 phía hiện đúng `src=1.1.1 sender=1.1 hop=2`, gói `STOP` in đủ bảng `GW_SUMMARY` (`M=50`, `count_rx`, `PDR`, `PLR`, `RTT`, `RSSI`).
- [ ] **Chuẩn bị sẵn cấu hình Kịch bản B** (nếu cần test nhanh): Nút `1.2` (`0x20`) nối thẳng `WSN-GW` (`192.168.4.1`) song song với nhánh 2-hop `1.1.1 → 1.1 → 1`.
- [ ] **Vẽ lại 2 sơ đồ khối dạng Tree** bằng repo `D:\Workspace\Apps\diagram-design`:
  1. **Kịch bản A (2-hop thuần):** `1 (GW) ← 1.1 (Relay) ← {1.1.1, 1.1.2}`
  2. **Kịch bản B (Tree hỗn hợp 1-hop & 2-hop):** `1 (GW) ← {1.1 (Relay), 1.2 (Node 1-hop)}` và `1.1 ← 1.1.1`
  *(Ghi rõ trên sơ đồ: SSID `WSN-GW` / `WSN-RELAY-1`, subnet `192.168.4.x` / `192.168.5.x`, Channel 6, UDP `:5000`, tuyến 1-hop/2-hop và vị trí tường cản.)*

**Sáng Thứ 2 (tại trường):**
- [ ] Mang đầy đủ 4 bo + 3 cảm biến SHT30 + dây USB.
- [ ] Điều khiển nạp/reset các nút qua từng lượt đo **T3, T6, T4, T5**; lưu toàn bộ log thô UART của Gateway và Relay.

**Trưa Thứ 2:**
- [ ] Rà soát chéo toàn bộ số liệu kỹ thuật (địa chỉ `1.x.y`, `GW_SUMMARY`, Link Budget, log thô) trong file báo cáo trước khi nộp.

---

### SV3 — Bùi Hải Anh (Test Plan thực địa Sáng T2, Dashboard 3 đường, Xử lý dữ liệu & Video)

**Cuối tuần:**
- [ ] **Lên Kế hoạch đo thực địa Sáng Thứ 2** (chốt cụ thể địa điểm trong trường):
  - Chọn tòa nhà, tầng, hành lang/phòng học cụ thể (ưu tiên nơi có ổ cắm điện cho GW & Laptop, ít người qua lại).
  - Vẽ sơ đồ phác thảo mặt bằng đặt `GW (1)`, `Relay (1.1)` và 3 mốc đo `N1 (1.1.1)` / `N2 (1.1.2)` (ước lượng khoảng cách mét & số tường cản).
  - Lập danh sách đồ mang theo và nhắn chốt giờ tập trung cho cả nhóm.
- [ ] **Chuẩn bị Laptop & `dashboard.py` bản mới (3 đường màu + PDR/RSSI/RTT + cảnh báo):**
  - Chỉnh `NODE_OFFLINE_S = 20.0` (thay vì `30.0`) trong `dashboard.py` để khi test **T6** (rút nguồn Relay), cảnh báo đỏ hiện ra chắc chắn dưới ngưỡng `< 30s` (FR-05).
  - Cài/kiểm tra phần mềm quay màn hình (OBS hoặc Xbox Game Bar).
- [ ] **Chuẩn bị sẵn file Excel / script Python vẽ đồ thị** để sáng T2 đổ số liệu vào là có hình ngay:
  - Đồ thị **T4:** So sánh PDR (%) và RTT (ms) khi chạy `1 / 2 / 3 nút`.
  - Đồ thị **T5:** So sánh RSSI (dBm) và PDR (%) theo 3 vị trí/vật cản (LOS gần / 1 tường / 2 tường).

**Sáng Thứ 2 (tại trường):**
- [ ] Vận hành Laptop kết nối Wi-Fi `WSN-GW`, chạy `dashboard.py`, lưu riêng từng file CSV cho mỗi bài test (`T3.csv`, `T4_1node.csv`, `T4_2node.csv`, `T4_3node.csv`, `T5_pos1..3.csv`, `T6.csv`).
- [ ] Quay màn hình Dashboard cho **video T3 (2-hop)** và **video T6 (ngắt Relay hiện cảnh báo `OFFLINE` → cắm lại phục hồi)**.

**Trưa Thứ 2:**
- [ ] Tổng hợp bảng số liệu (Mục 5 & Mục 10), xuất đồ thị T4/T5, chụp ảnh Dashboard 3 đường rõ nét và cắt gọn 2 video demo gửi SV1 ghép vào báo cáo.

---

## 2. Kịch bản đo gom Sáng Thứ 2 (~60–75 phút)

> **Cấu hình đo nhanh:** `M = 50` gói/lượt, `SAMPLE_PERIOD_MS = 2000` (2 giây/gói → mỗi lượt 50 gói chỉ tốn ~1 phút 40 giây), `MAX_RETRIES = 0` (để đo PLR thô chính xác).

| Bước | Bài test | Cách thực hiện | Thời gian | Minh chứng đầu ra |
|---|---|---|---|---|
| **1** | **T3 — Truyền 2-hop** | Chạy Kịch bản A (`1 ← 1.1 ← 1.1.1, 1.1.2`), reset nút chạy đủ `M=50` gói; chạy thêm 1 lượt ngắn Kịch bản B nếu kịp | ~15 phút | Log 3 phía (`1.1.1`, `1.1`, `1`), `GW_SUMMARY`, ảnh Dashboard 3 đường, **video T3** |
| **2** | **T6 — Mất Relay & Khôi phục** | Đang chạy ổn định 2-hop → rút nguồn USB Relay `1.1` → bấm giờ đến lúc Dashboard báo đỏ `OFFLINE` (`< 30s`) → cắm lại nguồn Relay → đo thời gian phục hồi | ~10 phút | Thời gian phát hiện lỗi, thời gian khôi phục, **video T6** + log |
| **3** | **T4 — Tải đa nút** | Chạy 3 lượt `M=50` gói: (1) 1 nút `1.1.1`, (2) 2 nút `1.1.1 + 1.1.2`, (3) 3 nút `1.1 + 1.1.1 + 1.1.2` | ~15 phút | Bảng so sánh PDR/PLR/RTT/RSSI của 1/2/3 nút + đồ thị |
| **4** | **T5 — Vị trí & vật cản** | Di chuyển nút lá (cấp nguồn sạc dự phòng) qua 3 mốc: (1) LOS ~5 m, (2) 1 tường ~15 m, (3) 2 tường ~25–30 m (so sánh 1-hop vs 2-hop qua Relay), mỗi mốc `M=50` gói | ~25 phút | Sơ đồ 3 vị trí + bảng & đồ thị RSSI/PDR theo vật cản |

### Checklist đồ cần mang Sáng Thứ 2
- [ ] 4 bo ESP32 (3× ESP32-C6 + 1× ESP32 DOIT DevKit V1) + 3 cảm biến SHT30 (SV2)
- [ ] 4 cáp USB truyền dữ liệu + ổ cắm chia điện (SV2 & SV3)
- [ ] 2 cục sạc dự phòng để cấp nguồn di động cho nút lá khi đo T5 (SV1 & SV3)
- [ ] 2 Laptop (1 máy chạy Dashboard + quay màn hình, 1 máy monitor UART) (SV2 & SV3)
- [ ] Thước dây hoặc app đo khoảng cách trên điện thoại (SV1)

---

## Phụ lục A — Bảng so sánh & biện luận chọn MCU (cho SV1 đưa vào báo cáo)

| Tiêu chí | **ESP32-C6-WROOM-1** *(Node & Relay)* | **ESP32 DOIT DevKit V1** *(Gateway)* | **ESP8266 (NodeMCU)** *(Đối chứng)* | **STM32F103 + nRF24L01** *(Đối chứng)* |
|---|---|---|---|---|
| **Kiến trúc & Xung nhịp** | RISC-V 32-bit lõi đơn, 160 MHz | Xtensa LX6 lõi kép, 240 MHz | Tensilica L106, 80–160 MHz | ARM Cortex-M3, 72 MHz + RF rời |
| **Radio tích hợp** | Wi-Fi 6 (802.11ax/b/g/n), BLE 5, IEEE 802.15.4 (Zigbee/Thread) | Wi-Fi 4 (802.11b/g/n), Bluetooth 4.2 | Wi-Fi 4 (802.11b/g/n) | RF 2,4 GHz rời qua SPI (không có Wi-Fi/TCP-IP) |
| **Chế độ `AP + STA` (Relay)** | Hỗ trợ tốt trên ESP-IDF, 512 KB SRAM | Hỗ trợ tốt SoftAP + LwIP, 520 KB SRAM | SRAM nhỏ (~80 KB), dễ tràn bộ nhớ khi chạy APSTA | Phải tự xây dựng toàn bộ stack mạng |
| **Công suất phát / Dòng ngủ** | Tối đa `+20 dBm`; Deep Sleep `~14–20 µA` | Tối đa `+20 dBm`; cắm USB cố định làm Gateway | `+20 dBm`; Deep Sleep `~20 µA` | `0 dBm` (bản thường), tầm ngắn hơn nếu không có PA/LNA |
| **Hệ sinh thái & Chi phí** | **Nhóm đã có sẵn 3 bo**; dùng chung 1 framework ESP-IDF | **Nhóm đã có sẵn 1 bo**; có sẵn USB-UART tiện đẩy log | Phải mua mới, SDK cũ không còn hỗ trợ chính | Phải mua thêm MCU, module RF, mạch nạp ST-Link |

**Lý do lựa chọn:**
1. **Tận dụng phần cứng sẵn có & tối ưu BOM:** Nhóm có sẵn 3 bo ESP32-C6 và 1 bo ESP32 DevKit V1, giảm chi phí triển khai.
2. **Hiệu năng Wi-Fi mạnh & đồng nhất phần mềm:** Tích hợp sẵn Wi-Fi 2,4 GHz công suất đến `+20 dBm`, chạy chung ESP-IDF, hỗ trợ mượt SoftAP (Gateway) và `Station + SoftAP` tách subnet (Relay).
3. **Khả năng mở rộng:** ESP32-C6 tích hợp sẵn cả Wi-Fi 6 và IEEE 802.15.4 (Zigbee/Thread), thuận tiện mở rộng hoặc so sánh đa chuẩn mà không đổi phần cứng.
