# KỊCH BẢN PHẢN BIỆN BẢO VỆ ĐỒ ÁN EE4552 — NHÓM 04

> **Đề tài:** Thiết kế và đánh giá mạng cảm biến không dây đa chặng dạng cây (Wi-Fi 2,4 GHz Tree 2-hop) giám sát nhiệt độ & độ ẩm trong tòa nhà  
> **Lớp:** 173686 | **Học kỳ:** 2026.1 | **Giảng viên hướng dẫn / Hội đồng:** PGS. TS. Lê Minh Thùy  
> **Thành viên:**
> - **SV1 — Nguyễn Bá Tú (`20232349`):** Cảm biến SHT30, phần cứng, nguồn, ngân sách năng lượng, Link Budget, BOM (30%)
> - **SV2 — Hà Quốc Cường (`20231952`):** RF, kiến trúc Tree, giao thức gói tin, Relay AP+STA, firmware ESP-IDF (40%)
> - **SV3 — Bùi Hải Anh (`20231894`):** Gateway, Web Dashboard Python, cảnh báo T6, Test Plan thực địa, CSV/biểu đồ (30%)

---

## BẢNG TRA CỨU NHANH THÔNG SỐ THỰC TẾ TRONG CODE (ĐỌC TRƯỚC KHI VÀO PHÒNG)

| Hạng mục | Giá trị thực trong Firmware / Dashboard | Nguồn xác minh |
|---|---|---|
| **Địa chỉ logic 1 byte (4+4 bit)** | `0x00` = `1` (GW), `0x10` = `1.1` (Relay), `0x11` = `1.1.1` (N1), `0x12` = `1.1.2` (N2) | `common/wsn_link/wsn_link.h` |
| **Mạng & Kênh Wi-Fi** | GW: `WSN-GW` (`192.168.4.1/24`), Relay: `WSN-RELAY-1` (`192.168.5.1/24`), cùng **Channel 6**, WPA2-PSK, UDP `:5000` | `wsn_link.h`, `relay_node.c`, `gateway.c` |
| **Công suất phát & Power Save** | `+20 dBm` (`CONFIG_ESP_PHY_MAX_WIFI_TX_POWER=20`); GW & Relay chạy `esp_wifi_set_ps(WIFI_PS_NONE)` | `gateway.c`, `relay_node.c` |
| **4 loại bản tin (Big-Endian)** | `DATA (0xD1, 27B)`, `ACK (0xA1, 13B)`, `STOP (0xE1, 30B)`, `STOP_ACK (0xE2, 9B)` | `wsn_link.h`, `dashboard.py` |
| **Giới hạn cấu trúc** | `WSN_MAX_NODES = 5` (STA/SoftAP), `WSN_MAX_HOPS = 3`, `WSN_DEDUP_SLOTS = 8` | `wsn_link.h` |
| **Timeout & Retry** | Leaf: `ACK_TIMEOUT_MS = 1000 ms`, `WIFI_WAIT_MS = 5000 ms`, `MAX_RETRIES = 0..2`; Relay forward: `FWD_ACK_TIMEOUT_MS = 500 ms` (blocking); Relay self: `SELF_ACK_TIMEOUT_MS = 1000 ms` | `sensor_node.c`, `relay_node.c` |
| **Cảm biến SHT30 (I2C)** | `SDA=GPIO6`, `SCL=GPIO7`, `100 kHz`, dò `0x44/0x45`, lệnh `0x24 0x00`, chờ `20 ms`, kiểm **CRC-8** (đa thức `0x31`) | `sht3x.c` |
| **Dashboard & Watchdog T6** | Gửi `HELLO_DASHBOARD` mỗi `5 s` tới `192.168.4.1:5000`, nhận mirror UDP `:5001`; `watchdog_loop` quét mỗi **`0,5 s`**, ngưỡng **`NODE_OFFLINE_S = 20,0 s`** (`< 30 s` theo FR-05) | `dashboard.py`, `gateway.c` |
| **Kết quả thực nghiệm đã chốt** | **T2 (1-hop):** 110/110 (PDR 100%), RTT avg `7,871 ms` (`3,596–26,551 ms`), RSSI avg `-59,67 dBm`. **Test 4 bo gần nhất:** PDR 100%, RTT 1-hop `4–9 ms`, RTT 2-hop `6,6–14 ms`. | Báo cáo Mục 5, `HANDOFF.md` |

---

## PHẦN 1. 6 CÂU HỎI PHẢN BIỆN TRỌNG TÂM (PHONG CÁCH PGS. TS. LÊ MINH THÙY)

---

### Q1. Phát hiện mất nút/Relay, lỗi cảm biến SHT30 & Thay đổi khi mở rộng >500 nút

#### (a) Câu hỏi dự kiến
> *"Hệ thống của các em phát hiện mất nút/mất Relay theo cơ chế polling hay event-driven? Nếu cảm biến SHT30 bị tuột dây I2C hoặc hỏng nhưng ESP32 vẫn chạy Wi-Fi bình thường thì Dashboard có phân biệt được với mất nút không? Khi mở rộng mạng lên >500 nút thì cơ chế hiện tại gãy ở đâu và phải thiết kế lại thế nào?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV3 (Bùi Hải Anh)** (cơ chế Watchdog/Dashboard) + **SV2 (Hà Quốc Cường)** (sự kiện Wi-Fi/SHT30 trong firmware & kiến trúc mở rộng).
- **Bọc lót:** **SV1 (Nguyễn Bá Tú)** (cơ chế CRC-8 của SHT30).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, hệ thống của nhóm em kết hợp cả hai cơ chế: ở **tầng Dashboard** dùng **polling watchdog** quét định kỳ mỗi **0,5 giây**, nếu nút quá **20 giây** không gửi bản tin `DATA` mới (và chưa gửi `STOP`) thì bật cảnh báo đỏ `OFFLINE` đạt ngưỡng `< 30 s` của FR-05; còn khi có gói tin mới gửi về thì khôi phục tức thì theo **event-driven**. Ở **tầng firmware Wi-Fi**, ESP-IDF xử lý **event-driven** qua `WIFI_EVENT_STA_DISCONNECTED` và `AP_STADISCONNECTED` để tự kết nối lại.*
>
> *Về lỗi cảm biến **SHT30**, firmware kiểm tra I2C và **CRC-8**; khi đọc lỗi sẽ hủy handle I2C để tự dò lại ở chu kỳ sau và **không gửi dữ liệu rác**. Tuy nhiên, nhóm em thẳng thắn nhìn nhận: phiên bản hiện tại chưa gửi gói báo lỗi cảm biến riêng nên nếu SHT30 hỏng kéo dài >20 giây, Dashboard chỉ báo `OFFLINE` chung chứ chưa phân biệt được lỗi cảm biến với lỗi mất nguồn/mất sóng — hướng khắc phục là thêm trường `status_flags` hoặc gói `HEARTBEAT/SENSOR_FAULT`.*
>
> *Khi mở rộng **>500 nút**, kiến trúc hiện tại sẽ vỡ ở 3 điểm: không gian địa chỉ 1 byte chỉ chứa tối đa **225 nút lá** (`15×15`), nghẽn đồng kênh 6 gây báo **OFFLINE giả**, và bão cảnh báo khi mất 1 Relay. Lúc đó cần mở rộng địa chỉ lên 2 byte, chuyển sang chuẩn công suất thấp như IEEE 802.15.4/Thread/LoRaWAN hoặc nhiều Gateway chia kênh 1–6–11, và bổ sung gom cảnh báo theo cây cha–con."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Cơ chế phát hiện mất nút & khôi phục trong code thực tế:**
   - **Polling Watchdog (`dashboard.py`):** luồng `watchdog_loop()` chạy `store.check_offline_watchdog()` mỗi **`0,5 s`**. Điều kiện kích hoạt: `last_seen_ts is not None`, `stop_summary is None`, và `now - last_seen_ts >= 20.0 s` (`NODE_OFFLINE_S`). Sai số phát hiện tối đa `+0,5 s`.
   - **Event-driven Recovery (`dashboard.py`):** ngay khi `ingest_packet()` nhận được gói UDP mới của nút đang `is_offline = True`, lập tức chuyển về `ONLINE`, tính thời gian gián đoạn `outage_s` và ghi sự kiện `RECOVERY` vào `<session>_events.csv`.
   - **Tầng Wi-Fi Firmware (`relay_node.c`, `sensor_node.c`):** dùng `esp_event` bắt `WIFI_EVENT_STA_DISCONNECTED` (xóa `WIFI_READY_BIT`, gọi ngay `esp_wifi_connect()`) và `WIFI_EVENT_AP_STADISCONNECTED` (trên Relay ghi log MAC nút con rời mạng). *Lưu ý:* `gateway.c` hiện chưa đăng ký callback `WIFI_EVENT_AP_STADISCONNECTED` mà phát hiện mất nút hoàn toàn qua timeout tầng ứng dụng ở Dashboard.
   - **Quan hệ bắt buộc giữa chu kỳ gửi $T_{\text{send}}$ và ngưỡng $T_{\text{offline}}$:**
     $$T_{\text{offline}} \ge k \cdot T_{\text{send}} + \Delta_{\text{margin}} \quad (k = 2 \text{ hoặc } 3)$$
     Với $T_{\text{send}} = 10\text{ s}$ (cấu hình test thực tế), $T_{\text{offline}} = 20\text{ s}$ tương ứng cho phép rớt 1 gói liên tiếp (`k = 2`). Nếu chuyển sang $T_{\text{send}} = 60\text{ s}$ thì bắt buộc phải đổi $T_{\text{offline}} \ge 130\text{–}185\text{ s}$, nếu giữ `20 s` sẽ báo `OFFLINE` giả liên tục.

2. **Xử lý lỗi cảm biến SHT30 (`sht3x.c`, `sensor_node.c`, `relay_node.c`):**
   - Dò 2 địa chỉ I2C `0x44` và `0x45` (`i2c_master_probe`, timeout `100 ms`, `100 kHz`, `glitch_ignore_cnt = 7`).
   - Đọc lệnh Single-shot High Repeatability (`0x24 0x00`), chờ `SHT3X_CONVERSION_MS = 20 ms`, đọc 6 byte và kiểm tra **CRC-8** (đa thức `0x31`, init `0xFF`) cho cả `T_raw` lẫn `RH_raw`.
   - Khi `sht3x_read()` trả lỗi (`ESP_ERR_TIMEOUT`, `ESP_ERR_INVALID_CRC`, NACK): firmware gọi `i2c_master_bus_rm_device(sensor)`, đặt `sensor = NULL`, **bỏ qua gửi UDP** (không làm bẩn dữ liệu Dashboard) và tự `sht3x_find()` lại ở chu kỳ sau (**self-healing** nếu chỉ lỏng dây tạm thời).
   - **Cải tiến để phân biệt lỗi cảm biến vs lỗi mạng:** thêm 1 byte `status_flags` (bit 0 = `SHT30_ERR`, bit 1 = `LOW_BAT`) vào gói `DATA`, khi cảm biến lỗi vẫn gửi giá trị sentinel (`0xFFFF`) kèm cờ `SHT30_ERR = 1` để Dashboard hiện cảnh báo vàng *"LỖI CẢM BIẾN"* thay vì đỏ *"MẤT KẾT NỐI"*.

3. **Phân tích gãy hệ thống & Giải pháp khi mở rộng >500 nút:**
   | Nút thắt ở kiến trúc hiện tại | Nguyên nhân định lượng | Giải pháp cho mạng >500 nút |
   |---|---|---|
   | **Cạn không gian địa chỉ** | Địa chỉ 1 byte (`4+4 bit`) chỉ chứa tối đa $15 \times 15 = 225$ Leaf + $15$ Relay + $1$ GW = **241 thiết bị** (`wsn_link.h`). | Mở rộng `src_id / sender_id / dest_id` lên **2 byte (`uint16_t`, 65.535 nút)** hoặc dùng địa chỉ IPv6/6LoWPAN. |
   | **Nghẽn đồng kênh 6 & False-positive OFFLINE** | 500 nút gửi `10 s/lần` = `50 pkt/s` → 2-hop nhân đôi `≥ 100 pkt/s` (+ ACK + Beacon của hàng chục SoftAP trên cùng kênh 6) → xung đột CSMA/CA, rớt gói dây chuyền làm báo **OFFLINE giả** hàng loạt. | Chuyển lớp truy cập sang **IEEE 802.15.4 (Zigbee/Thread)** hoặc **Sub-GHz (LoRaWAN/Wi-SUN)**; hoặc tách nhiều Gateway Wi-Fi trên **3 kênh không chồng lấn (1, 6, 11)** nối backbone Ethernet/PoE. |
   | **Bão cảnh báo (Alert Storm)** | 1 Relay hỏng làm 30–50 nút con đồng loạt vượt ngưỡng `20 s` → Dashboard nổ 50 cảnh báo đỏ cùng lúc. | Áp dụng **Root-Cause Correlation / Alert Suppression** theo topology cây: nếu nút cha `1.X` `OFFLINE` thì gom nhóm cảnh báo gốc tại `1.X` và gắn nhãn nút con là `UNREACHABLE_VIA_PARENT`. |
   | **Nút thắt UDP mirror đơn lẻ** | `gateway.c` chỉ mirror tới 1 địa chỉ PC (`dashboard_addr`) lưu trên RAM, không lưu trữ đệm. | Dùng **MQTT Broker (Mosquitto/EMQX)** + cơ sở dữ liệu chuỗi thời gian (**InfluxDB/TimescaleDB**) + cơ chế **Last Will & Testament (LWT)** phát hiện rớt kết nối tức thì. |

---

### Q2. Chu trình tái thiết lập mạng Tree khi Relay 1.1 hoặc Gateway mất nguồn rồi bật lại & Scale >500 nút

#### (a) Câu hỏi dự kiến
> *"Mô tả chính xác từng bước chu trình tái thiết lập mạng từ lúc Relay 1.1 bị rút nguồn rồi cắm lại cho đến khi Dashboard nhận được bản tin DATA 2-hop đầu tiên. Nếu tắt nguồn Gateway thay vì Relay thì khác gì? Khi mạng có >500 nút mà mất điện cục bộ rồi có lại thì hiện tượng gì xảy ra?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV2 (Hà Quốc Cường)** (chu trình Wi-Fi/DHCP/UDP trong firmware & phân tích scale).
- **Bọc lót:** **SV3 (Bùi Hải Anh)** (cơ chế `HELLO_DASHBOARD` 5s & đo thời gian khôi phục T6 trên Dashboard).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, khi rút nguồn Relay `1.1`, hai nút lá `1.1.1` và `1.1.2` mất Beacon của `WSN-RELAY-1` nên kích hoạt `WIFI_EVENT_STA_DISCONNECTED` và tự động gọi `esp_wifi_connect()` quét tìm lại liên tục; trên Dashboard sau **20 giây** cả 3 nút báo đỏ `OFFLINE`. Khi cắm lại nguồn Relay `1.1`, mạng tự phục hồi hoàn toàn không cần reset các nút khác theo 5 bước: (1) Relay boot và khởi chạy `WIFI_MODE_APSTA` (~0,5 s), (2) nhánh STA của Relay quét `WSN-GW`, bắt tay WPA2 4-way và xin IP DHCP `192.168.4.x` (~1–2 s), (3) SoftAP `WSN-RELAY-1` phát Beacon trở lại, (4) các Leaf tự kết nối lại, xác thực WPA2 và nhận IP DHCP `192.168.5.x` (~1–3 s), và (5) đến đúng mốc chu kỳ tiếp theo Leaf gửi `DATA` qua Relay về Gateway. Tổng thời gian khôi phục thực tế khoảng **3 đến 15 giây** tùy độ lệch pha chu kỳ `10 s`.*
>
> *Nếu mất nguồn **Gateway**, thời gian phục hồi hiển thị lâu hơn vì **PC Dashboard** cũng mất Wi-Fi `WSN-GW`, phải tự nối lại mạng và gửi lại gói **`HELLO_DASHBOARD`** (chu kỳ 5 giây) để Gateway đăng ký lại địa chỉ mirror trên RAM.*
>
> *Khi scale **>500 nút**, mất điện rồi có lại sẽ gây **bão kết nối (Thundering Herd)**, độ trễ hội tụ tăng theo độ sâu cây $O(H)$ và lộ nhược điểm **Single Point of Failure (SPoF)** của cây tĩnh — bắt buộc phải thêm random backoff, Fast Connect + IP tĩnh, và nâng cấp lên Mesh/DAG có nút cha dự phòng."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Timeline từng bước khi mất nguồn & bật lại Relay `1.1` (đối chiếu `relay_node.c` & `sensor_node.c`):**
   - **Pha mất kết nối:**
     - `t = 0 s`: Rút nguồn Relay `1.1`.
     - `t ≈ 1–3 s`: Leaf `1.1.1`, `1.1.2` hết Beacon timeout → `WIFI_EVENT_STA_DISCONNECTED` → xóa `WIFI_READY_BIT`, lặp lại `esp_wifi_connect()`. Trong vòng lặp `app_main`, `xEventGroupWaitBits(..., WIFI_WAIT_MS = 5000 ms)` hết hạn → in `T3 NODE_SKIP ... reason=no_relay_wifi` (lưu ý: `stats.tx_total++` vẫn tăng nên PDR phản ánh trung thực gói bị mất trong thời gian đứt mạng).
     - `t = 20,0–20,5 s`: Watchdog Dashboard kích hoạt cảnh báo đỏ `OFFLINE` đồng loạt cho `1.1`, `1.1.1`, `1.1.2`.
   - **Pha tái thiết lập sau khi cắm nguồn lại Relay `1.1` (`t_on = 0`):**
     1. **Boot & Init (`0 → ~0,5 s`):** `nvs_flash_init()` → cấu hình 2 netif (`STA` + `SoftAP 192.168.5.1/24`) → `esp_wifi_set_mode(WIFI_MODE_APSTA)` → `esp_wifi_start()` → `esp_wifi_set_ps(WIFI_PS_NONE)` → tạo task `relay_forward_task` + init I2C (`sht3x_find`).
     2. **Relay STA → GW (`~0,5 → ~2,0 s`):** `WIFI_EVENT_STA_START` gọi `esp_wifi_connect()` → quét tìm `WSN-GW` (Ch 6) → 802.11 Auth/Assoc → **WPA2-PSK 4-way Handshake (EAPOL)** → **DHCP DORA** nhận IP `192.168.4.x` → `IP_EVENT_STA_GOT_IP` bật `WIFI_READY_BIT`.
     3. **Relay SoftAP bật sóng (`ngay sau bước 1`):** `WSN-RELAY-1` phát Beacon trên kênh 6. *(Chi tiết nhỏ trong code: SoftAP bật trước khi STA có IP GW; nếu Leaf kịp gửi gói trong khe 1–2 giây này, Relay drop với log `reason=no_gw_wifi` chứ không treo).*
     4. **Leaf reconnect (`~1,5 → ~4,0 s`):** Leaf đang retry bắt được Beacon `WSN-RELAY-1` → Auth/Assoc → **WPA2-PSK 4-way Handshake** → **DHCP** nhận IP `192.168.5.x` → `IP_EVENT_STA_GOT_IP` bật `WIFI_READY_BIT` (Relay log `WIFI_EVENT_AP_STACONNECTED`).
     5. **Gói `DATA` đầu tiên về GW & Dashboard:**
        - Relay tự đo & gửi `src=1.1, hop=1` với `run` mới sinh từ `esp_random()`, `seq=1` → Dashboard tự gọi `reset_for_new_run()` cho `1.1` và chuyển `ONLINE`.
        - Leaf chờ tới tick kế tiếp của `xTaskDelayUntil` (tối đa `0..10 s`) → gửi `DATA` (giữ nguyên `run` cũ, `seq` nối tiếp) → Relay forward (`hop=2`) → GW trả `ACK` + mirror sang Dashboard → Dashboard chuyển `ONLINE` (event-driven).

2. **Điểm khác biệt quan trọng khi tắt nguồn Gateway `1` rồi bật lại:**
   - SoftAP `WSN-RELAY-1` vẫn hoạt động bình thường, nhưng nhánh STA của Relay mất `WIFI_READY_BIT` nên mọi gói Leaf gửi lên bị Relay hủy (`reason=no_gw_wifi`).
   - **Điểm chí mạng trên `gateway.c`:** biến `has_dashboard` và `dashboard_addr` nằm trên **RAM**, bị xóa trắng khi mất điện GW. Do đó sau khi GW bật lại, ngoài thời gian Relay nối lại `WSN-GW`, **PC Dashboard** cũng phải chờ hệ điều hành tự kết nối lại Wi-Fi `WSN-GW` (`~5–15 s`) rồi luồng `hello_keepalive_loop()` gửi lại bản tin `HELLO_DASHBOARD` (chu kỳ **`5 s`**) thì dữ liệu mới xuất hiện lại trên giao diện web.

3. **Phân tích khi mở rộng >500 nút:**
   - **Giới hạn STA/SoftAP & Độ sâu cây $O(H)$:** ESP32 SoftAP chỉ hỗ trợ tối đa ~10 STA (hiện đặt `WSN_MAX_NODES = 5`). Với $N = 500$ nút và hệ số nhánh $b = 5\text{–}10$, chiều sâu cây bắt buộc là:
     $$H = \lceil \log_b N \rceil \implies H = 3 \text{ (với } b=10) \text{ hoặc } H = 4 \text{ (với } b=5, \; 5^4=625)$$
     Mỗi tầng cần $t_{\text{join}} \approx 2\text{–}4\text{ s}$ để lên mạng trước khi tầng dưới có tuyến lên gốc → độ trễ hội tụ tăng tuyến tính $O(H)$ (và vượt quá `WSN_MAX_HOPS = 3` hiện tại).
   - **Thundering Herd (Bão tái kết nối):** Hàng trăm nút con gọi `esp_wifi_connect()` đồng loạt không có delay ngẫu nhiên sẽ dội Probe Request / Auth / EAPOL / DHCP cùng lúc trên kênh 6 → tràn hàng đợi SoftAP, timeout dây chuyền.
   - **Single Point of Failure (SPoF):** Mạng Tree tĩnh không tự định tuyến lại (đã tuyên bố rõ ở R7); hỏng 1 Relay là cô lập toàn bộ nhánh con, hỏng GW là sập toàn mạng.
   - **Hướng nâng cấp:**
     1. **Exponential Backoff + Random Jitter** (ví dụ `100 ms` → `200 ms` → ... + `rand(0..2s)`) trước khi gọi `esp_wifi_connect()`.
     2. **Fast Connect (lưu BSSID/Channel) + IP tĩnh** để bỏ qua Scan toàn dải và DHCP DORA.
     3. **Self-healing Mesh / RPL (DODAG)** với danh sách *Backup Parent* (như Thread/Zigbee/ESP-WIFI-MESH) + kiến trúc **Multi-Gateway** (Border Router dự phòng nối Ethernet).

---

### Q3. Nghẽn cổ chai AP+STA đơn-radio đồng kênh 6 & Blocking `FWD_ACK_TIMEOUT_MS = 500 ms`

#### (a) Câu hỏi dự kiến
> *"Relay ESP32-C6 của các em chạy đồng thời AP+STA trên cùng một chip đơn-radio kênh 6 thì xảy ra hiện tượng gì về thông lượng và xung đột? Trong `relay_node.c`, các em đang chờ ACK từ Gateway kiểu blocking 500 ms — điều đó gây hậu quả gì khi nhiều nút lá cùng gửi và cách sửa như thế nào?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV2 (Hà Quốc Cường)** (tác giả `relay_node.c` và kiến trúc AP+STA).
- **Bọc lót:** **SV3 (Bùi Hải Anh)** (số liệu RTT/PDR trong phép đo tải đa nút T4).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, vì ESP32-C6 là chip **đơn-radio**, hai giao diện `SoftAP` và `STA` bắt buộc chạy đồng kênh 6 và chia sẻ thời gian bán song công (**half-duplex**). Mỗi gói 2-hop phải chiếm kênh 2 lần cho chiều `DATA` và 2 lần cho chiều `ACK`, nên **thông lượng hiệu dụng tối đa giảm ít nhất 50%** so với 1-hop; đồng thời dễ phát sinh **nút ẩn (Hidden Node)** khi Leaf ở phòng xa không nghe thấy Gateway đang phát nên phát đè gây va chạm tại Relay.*
>
> *Về phần mềm trong `relay_node.c`, đúng là tác vụ `relay_forward_task` hiện xử lý tuần tự với socket **blocking `FWD_ACK_TIMEOUT_MS = 500 ms`**, có nguy cơ gây **Head-of-Line (HoL) Blocking**: nếu gói của Leaf `1.1.1` bị rớt phải chờ đủ `500 ms` timeout thì gói của `1.1.2` đến trong lúc đó bị chặn nằm chờ trong buffer. Với mô hình 2 nút lá chu kỳ `10 s` (0,2 gói/giây) và RTT thực tế chỉ `~5–10 ms`, nút thắt này chưa ảnh hưởng; nhưng khi tăng mật độ nút, nhóm sẽ chuyển sang **1 persistent socket non-blocking (`select/poll`) kèm bảng Pending Transaction Table**, kết hợp **lệch pha TDMA nhẹ** giữa các nút lá."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Nghẽn vật lý ở lớp MAC/PHY (AP+STA đơn-radio đồng kênh 6):**
   - **Half-Duplex Throughput Halving:** Một chuỗi truyền 2-hop có end-to-end ACK tiêu tốn **4 khung UDP** (`Leaf→R DATA`, `R→GW DATA`, `GW→R ACK`, `R→Leaf ACK`) + **4 khung 802.11 MAC ACK** = **8 lần chiếm kênh** trên cùng miền xung đột kênh 6. Do radio không thể thu-phát đồng thời (không có cách ly tự nhiễu), thông lượng bão hòa tối đa của Relay giảm tối thiểu **$\ge 50\%$** (thực tế còn `~35–45%` sau khi trừ DIFS/SIFS/Backoff).
   - **Hidden Node Problem (Nút ẩn):** Leaf `1.1.1` đặt sau 2 bức tường không nằm trong vùng Carrier Sense của `GW (1)`. Khi GW phát `ACK` về Relay, Leaf cảm nhận kênh rảnh (CCA idle) và phát `DATA` → **va chạm trực tiếp tại anten Relay**. Do gói UDP chỉ `27 B` (khung 802.11 rất ngắn, dưới ngưỡng RTS threshold mặc định), cơ chế RTS/CTS không tự kích hoạt.
   - **Hiệu ứng tắt Power Save (`WIFI_PS_NONE`):** Trong thử nghiệm đêm 14/12, trước khi thêm `esp_wifi_set_ps(WIFI_PS_NONE)`, chế độ `WIFI_PS_MIN_MODEM` làm radio STA trên Relay ngủ theo chu kỳ Beacon/DTIM (`~102,4 ms × DTIM`), khiến RTT nhảy vọt **`310–410 ms`**. Sau khi tắt PS trên GW & Relay, RTT 2-hop giảm xuống ổn định **`6,6–14 ms`**.

2. **Nghẽn phần mềm trong `relay_node.c` — Blocking & Head-of-Line (HoL) Blocking:**
   - Vị trí chính xác trong code: hàm `forward_packet_to_gw()` (dòng 122–167) được gọi trực tiếp trong vòng lặp đơn luồng `relay_forward_task()` (dòng 169–314):
     - Mỗi gói phải mở/đóng 1 socket UDP mới (`socket()` → `setsockopt(SO_RCVTIMEO = 500 ms)` → `connect()` → `send()` → **block cứng tại `recv()`** → `close()`).
   - **Đánh giá định lượng HoL Blocking:**
     - **Bình thường (`gw_rtt ≈ 5–10 ms`):** tốc độ phục vụ `~100–200 pkt/s`, tải thực tế của 2 nút lá ở `T = 10 s` là `0,2 pkt/s` → hệ số sử dụng $\rho < 0,2\%$, gần như không có hàng đợi.
     - **Khi chặng Relay→GW bị rớt gói hoặc GW sập:** mỗi gói bị timeout giữ chặt task đúng **`500 ms`** → tốc độ xử lý tụt xuống **2 gói/giây** (`1000 / 500`). Nếu có 20 nút gửi đồng thời, gói thứ 20 chịu trễ hàng đợi lên tới $19 \times 500\text{ ms} = \mathbf{9,5\text{ s}}$, vượt xa `ACK_TIMEOUT_MS = 1000 ms` của Leaf → kích hoạt retry hàng loạt và làm sập hiệu năng mạng!

3. **Giải pháp nâng cấp cụ thể:**
   - **Non-blocking Event Loop (`select()` / `poll()`):** Giữ cố định 2 socket (`leaf_fd` bound `:5000` và `gw_fd` persistent tới `192.168.4.1:5000`). Duy trì bảng `pending_tx[MAX_PENDING]` lưu `(src_id, run, seq, leaf_sockaddr, expire_us)`. Khi nhận gói từ Leaf thì đẩy ngay sang `gw_fd` và quay về `select()` ngay lập tức — gói của `1.1.1` bị timeout không bao giờ chặn gói của `1.1.2`.
   - **Lập lịch TDMA / Phase Staggering:** Phân khe phát lệch pha theo `LEAF_INDEX` (ví dụ `offset = (LEAF_INDEX - 1) * 2000 ms` + jitter nhỏ) để 2 nút lá không phát cùng lúc, giảm va chạm và Hidden Node.
   - **Gộp gói (Packet Aggregation) & Dual-Radio:** Gom nhiều mẫu 27B thành 1 gói UDP khi mật độ cao; ở mạng công nghiệp dùng Relay 2-radio (2 kênh khác nhau hoặc 2,4 GHz + 5 GHz) để triệt tiêu half-duplex.

---

### Q4. Bảng chống trùng lặp `WSN_DEDUP_SLOTS = 8` ô khi mở rộng & Lỗi đo nhầm RTT 1-hop từ `dup_ack`

#### (a) Câu hỏi dự kiến
> *"Trong `wsn_link.h`, bảng chống trùng lặp `WSN_DEDUP_SLOTS` của các em chỉ có 8 ô và cơ chế ghi đè vòng. Nếu mở rộng mạng lên trên 8 nút (hoặc 500 nút) thì chuyện gì xảy ra với cả dedup lẫn thống kê PDR? Ngoài ra, khi Relay trả `dup_ack` cục bộ lúc Leaf retry thì số đo RTT tại Leaf có còn đúng là RTT 2-hop không?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV2 (Hà Quốc Cường)** (tác giả `wsn_link.h`, `relay_node.c`, `sensor_node.c`).
- **Bọc lót:** **SV3 (Bùi Hải Anh)** (cơ chế dedup độc lập `seen_seqs` trên `dashboard.py` bảo vệ dữ liệu CSV).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, đây là hai giới hạn kỹ thuật rất tinh tế mà nhóm em đã rà soát kỹ trong mã nguồn:*
>
> *Thứ nhất, bảng `wsn_dedup_table_t` và `wsn_rx_stats_table_t` trong `wsn_link.h` hiện chỉ cấp phát tĩnh **8 ô (`WSN_DEDUP_SLOTS = 8`)** với cơ chế đẩy vòng FIFO (`next_evict`), vốn chỉ đủ cho quy mô đồ án `WSN_MAX_NODES = 5`. Nếu vượt quá 8 nút, sẽ xảy ra hiện tượng **thrashing (đẩy đuổi liên tục)**: nút thứ 9 xóa mất vết của nút thứ 1, khiến gói phát lại bị nhận nhầm là gói mới (lọt trùng lên Dashboard) và bộ đếm `count_rx` trên Gateway bị xóa trắng làm sai lệch `GW_SUMMARY`. Khi mở rộng lên 500 nút, chỉ cần tăng bảng lên Hash Table 512 ô (tốn chưa tới ~8 KB trên 512 KB SRAM) và đổi điều kiện kiểm tra sang `seq <= last_seq` kèm cửa sổ trượt bitmap.*
>
> *Thứ hai, khi `MAX_RETRIES >= 1` và gói `ACK` chặng Relay→Leaf bị rơi, Leaf phát lại sẽ nhận được **`dup_ack` trả ngay từ Relay** (chỉ 1 chặng). Vì Leaf bấm lại đồng hồ `sent_us` ở mỗi lần retry, giá trị `rtt_us` đo được lúc đó là **RTT 1-hop (~4–7 ms) bị trộn lẫn vào thống kê RTT 2-hop**, làm giảm giả tạo `rtt_min` và `rtt_avg`. Rất may trong chế độ đo chuẩn raw link (`MAX_RETRIES = 0`) hiện tượng này không xảy ra; để vá triệt để cho chế độ có retry, chỉ cần gán mã riêng `WSN_PKT_DUP_ACK = 0xA2` (hoặc cờ bit) để Leaf loại gói `dup_ack` khỏi thống kê RTT 2-hop."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Phân tích lỗi bảng `WSN_DEDUP_SLOTS = 8` (`wsn_link.h`, dòng 112–261):**
   - **Cấu trúc hiện tại:** Mỗi entry gồm `{bool used, uint8_t src_id, uint32_t run, uint32_t seq}` (~12 bytes/ô). Khi nhận gói từ nút thứ 9, `wsn_dedup_record()` chọn `slot = table->next_evict % 8` và ghi đè lên nút lâu nhất.
   - **3 hệ quả khi có $N > 8$ nút:**
     1. **Lọt gói trùng (Dedup Thrashing):** Nút 1 vừa gửi `seq=k`, nút 2..9 lần lượt gửi qua làm đẩy slot của nút 1 ra ngoài. Nút 1 retry `seq=k` → `wsn_dedup_is_duplicate()` trả `false` → Relay forward lại lần 2 lên GW, GW cũng đã mất slot của nút 1 → **cộng đúp `count_rx` và mirror đúp lên Dashboard** (may mắn trên `dashboard.py` có `set seen_seqs` riêng nên CSV Dashboard vẫn lọc được `is_dup = 1`, nhưng UART `GW_SUMMARY` sẽ sai!).
     2. **Mất bộ đếm `rx_stats_table` trên Gateway:** `wsn_rx_stats_table_t` cũng dùng chung `WSN_DEDUP_SLOTS = 8` (`wsn_link.h:135`). Nút thứ 9 vào là `count_rx` của nút thứ 1 bị reset về `0` → khi nút 1 gửi `STOP`, PDR trên `GW_SUMMARY` tụt thê thảm sai thực tế.
     3. **Chỉ so sánh bằng (`==`) thay vì thứ tự (`<=`):** `table->entries[i].seq == seq` chỉ lọc được gói trùng liền kề, không chặn được gói cũ đến trễ (out-of-order replay).
   - **Chi phí RAM khi mở rộng lên 500 nút:**
     - `512 slots × 16 bytes/slot = 8.192 bytes (8 KB)` — chỉ chiếm **`1,56%`** tổng `512 KB SRAM` của ESP32-C6 (`520 KB` trên ESP32 Gateway). Kết hợp hàm băm `src_id % 512` (tra cứu $O(1)$ thay vì duyệt tuyến tính $O(N)$) và cửa sổ trượt **32-bit bitmap** (`last_seq` + `uint32_t mask`) cho phép chống trùng cả gói đảo thứ tự.

2. **Giải phẫu lỗi đo nhầm RTT 1-hop khi Relay trả `dup_ack` (`relay_node.c:277-286` & `sensor_node.c:129-206`):**
   - **Chuỗi sự kiện chính xác từng dòng code:**
     1. `attempt = 1`: Leaf gửi `DATA(seq=k)` → Relay forward lên GW → GW trả `ACK` → Relay gọi `wsn_dedup_record(&relay_dedup, src_id, run, k)` → Relay gửi `ACK` về Leaf nhưng **gói ACK này bị rớt trên chặng Relay→Leaf**.
     2. Leaf chờ hết `ACK_TIMEOUT_MS = 1000 ms` → vào vòng lặp `attempt = 2` → **reset lại mốc giờ `sent_us = esp_timer_get_time()`** (`sensor_node.c:151`) → gửi lại `DATA(seq=k)`.
     3. Relay thấy `wsn_dedup_is_duplicate() == true` (`relay_node.c:277`) → **không gọi `forward_packet_to_gw()`**, mà sao chép header (vẫn để `hop_count = 2`, `sender_id = RELAY_ID`) và trả ngay `dup_ack` (`WSN_PKT_ACK = 0xA1`) về Leaf!
     4. Leaf nhận `dup_ack` chỉ sau 1 hop (~4–7 ms), không phân biệt được với ACK từ GW, cộng thẳng `rtt_us` 1-hop vào `stats->rtt_sum_us`, `rtt_min_us` và gán vào `last_rtt_us` (gửi lên Dashboard ở trường `prev_rtt_us` của gói `k+1`).
   - **Tác động:** Vừa làm sai bản chất RTT 2-hop thành RTT 1-hop, vừa **che giấu mất `1000 ms`** độ trễ thực do timeout ở lần gửi 1!
   - **Cách vá dứt điểm (2 bước):**
     - Định nghĩa mã `WSN_PKT_DUP_ACK = 0xA2` (13B) cho ACK cục bộ từ Relay: Leaf vẫn đếm `ack_ok++` và thoát vòng retry, nhưng **không cập nhật `rtt_min/avg/max` 2-hop** (chỉ cập nhật khi nhận `0xA1` End-to-End từ GW).
     - Muốn đo **Effective Latency** (tổng thời gian giao nhận có tính retry): lưu thêm `first_sent_us` ngoài vòng `for (attempt...)` để báo cáo song song *RTT mạng 1 lần thử* và *Độ trễ giao nhận đầu-cuối*.

---

### Q5. Ngân sách năng lượng (Mục 3.5): `t_awake = 25 ms` vs thực tế Wi-Fi Deep Sleep, Nghịch lý Boost 5 V → LDO 3,3 V & Tuổi thọ pin Relay

#### (a) Câu hỏi dự kiến
> *"Trong Mục 3.5, các em giả định thời gian thức `t_awake = 25 ms` để tính tuổi thọ pin 107–149 ngày — ESP32-C6 thức từ Deep Sleep kết nối lại Wi-Fi WPA2 + DHCP có làm được trong 25 ms không? Tại sao pin 3,7 V lại nâng lên Boost 5 V (tốn `I_q = 0,5 mA`) rồi hạ qua LDO 3,3 V chỉ còn hiệu suất 54% thay vì dùng LDO MCP1700 trực tiếp như ghi ở R3? Và nếu lắp pin 18650 cho nút Relay đang chạy `WIFI_PS_NONE` thì chạy được bao lâu?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV1 (Nguyễn Bá Tú)** (phần cứng, nguồn, tính toán Mục 3.5).
- **Bọc lót:** **SV2 (Hà Quốc Cường)** (cơ chế `WIFI_PS_NONE`, `xTaskDelayUntil`, Fast Connect/ESP-NOW trong firmware).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, nhóm em xin giải trình thẳng thắn cả 3 điểm này:*
>
> *Thứ nhất, con số **`t_awake = 25 ms`** ở Mục 3.5 chỉ phản ánh phần lõi đọc SHT30 và giao dịch UDP trên kết nối sẵn có; thực tế **Wi-Fi Deep Sleep** phải boot, quét kênh, bắt tay WPA2 và xin DHCP nên mất khoảng **1,5 đến 3 giây** (nếu tối ưu **Fast Connect + IP tĩnh** vẫn mất khoảng **300–500 ms**). Khi tính lại ở mức tối ưu `400 ms` và chu kỳ `60 s`, tuổi thọ pin giảm từ 149 ngày xuống còn khoảng **60 ngày** (vẫn đạt mục tiêu `≥ 30 ngày` của NFR-03); còn nếu không tối ưu (`2 s`) thì chỉ đạt khoảng **17 ngày**.*
>
> *Thứ hai, việc dùng **Boost 5 V → LDO DevKit 3,3 V** đúng là nghịch lý về hiệu suất (chỉ **54%** và dòng tĩnh `I_q = 0,5 mA` lớn gấp **33 lần** dòng Deep Sleep `15,2 µA`, chiếm gần 88% điện năng tiêu thụ ở `T = 60 s`). Nhóm dùng mạch này ở bản prototype để tận dụng sẵn bo DevKit mà không phải tháo mạch nạp USB-UART/LDO trên bo; còn nếu thiết kế PCB hoàn chỉnh sẽ dùng LDO dòng lớn `I_q` thấp (như AP2112K/HT7333 hoặc Buck-Boost TPS63020 — lưu ý `MCP1700` chỉ chịu tối đa `250 mA` nên dễ sụt áp khi Wi-Fi phát xung `300 mA`).*
>
> *Thứ ba, nút **Relay** chạy `WIFI_PS_NONE` thu liên tục (~80 mA tải → ~132 mA tại pin qua Boost) nên 1 viên pin 18650 (`C_eff = 2040 mAh`) chỉ chạy được khoảng **15–17 giờ**. Vì vậy Relay trong thực tế bắt buộc cấp **nguồn lưới USB/Adapter 5 V**, pin chỉ đóng vai trò nguồn thử nghiệm di động hoặc UPS dự phòng ngắn hạn."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Tại sao `t_awake = 25 ms` không thực tế cho Wi-Fi Deep Sleep & Bảng tính lại trung thực:**
   - Khi thoát Deep Sleep trên ESP32-C6, toàn bộ tầng Wi-Fi phải khởi tạo lại:
     - Boot ROM + FreeRTOS + PHY RF cal: `~150–300 ms`
     - Scan + 802.11 Auth/Assoc + WPA2-PSK 4-way Handshake: `~500–1500 ms`
     - DHCP DORA: `~300–1000 ms`
     - Đọc SHT30 (`20 ms` trong `sht3x.c`, lưu ý bảng 3.5a đang ghi `15 ms`!) + gửi UDP 27B + nhận ACK 13B (`~10–20 ms`).
     - **Tổng `t_awake` thực tế:** **`1,5–3,0 s`** (mặc định) hoặc **`300–500 ms`** (Fast Connect lưu BSSID/Channel + Static IP).
   - **Công thức quy đổi dòng tải sang dòng pin (qua Boost 5 V $\eta = 0,82$, $I_q = 0,5\text{ mA}$, $V_{\text{bat}} = 3,7\text{ V}$):**
     $$I_{\text{bat}}(k) = \frac{5,0 \times I_{\text{load}}(k)}{3,7 \times 0,82} + 0,5 \approx 1,648 \cdot I_{\text{load}}(k) + 0,5 \text{ (mA)}$$
     Với dòng tải trung bình pha thức Wi-Fi $I_{\text{load,awake}} \approx 80\text{ mA} \implies I_{\text{bat,awake}} \approx \mathbf{132,3\text{ mA}}$; pha ngủ sâu $I_{\text{bat,sleep}} \approx \mathbf{0,525\text{ mA}}$; dung lượng khả dụng $C_{\text{eff}} = 2400 \times 0,85 = \mathbf{2040\text{ mAh}}$:

   | Kịch bản vận hành Leaf (Pin 18650 `2400 mAh`, `C_eff = 2040 mAh`) | $t_{\text{awake}}$ | $T = 10\text{ s}$ ($I_{\text{bat,avg}}$ / Tuổi thọ) | $T = 60\text{ s}$ ($I_{\text{bat,avg}}$ / Tuổi thọ) | Đánh giá mục tiêu NFR-03 (`≥ 30 ngày`) |
   |---|---|---|---|---|
   | **Bảng 3.5b trong báo cáo** *(lõi đo + UDP, chưa tính reconnect)* | `25 ms` | `0,80 mA` / **107 ngày** | `0,57 mA` / **149 ngày** | Lý tưởng hóa (quá lạc quan) |
   | **Deep Sleep + Fast Connect + Static IP** *(Boost 5 V)* | `400 ms` | `5,80 mA` / **14,7 ngày** | `1,40 mA` / **60,5 ngày** | **Đạt** ở `T = 60 s` |
   | **Deep Sleep chuẩn (Scan + WPA2 + DHCP)** *(Boost 5 V)* | `2.000 ms` | `26,89 mA` / **3,2 ngày** | `4,92 mA` / **17,3 ngày** | **Không đạt** nếu không tối ưu |
   | **Deep Sleep + Fast Connect + Static IP** *(LDO trực tiếp `I_q=1,6µA`)* | `400 ms` | `3,22 mA` / **26,4 ngày** | `0,55 mA` / **154,5 ngày** | **Vượt trội** (gấp **2,55×** Boost 5 V) |

   - *Trung thực về firmware hiện tại:* Phiên bản 2-hop hiện dùng `xTaskDelayUntil()` (chưa bật Deep Sleep) để đo liên tục T3–T6; cần bổ sung phép đo dòng thực tế (T7) bằng đồng hồ vạn năng / INA219 để kiểm chứng thay vì chỉ tính từ datasheet.

2. **Phân tích nghịch lý nguồn Boost 5 V → LDO 3,3 V vs LDO trực tiếp (`MCP1700`):**
   - **Tổn hao kép:** Pin `3,7 V` → Boost lên `5,0 V` ($\eta = 82\%$) → LDO trên DevKit đốt nhiệt hạ xuống `3,3 V` ($\eta = 3,3/5,0 = 66\%$) $\implies \eta_{\text{total}} = 0,82 \times 0,66 = \mathbf{54,1\%}$ (mất gần một nửa công suất!).
   - **Dòng tĩnh giết chết Deep Sleep:** `I_q,boost = 500 µA` lớn gấp **33 lần** dòng Deep Sleep của toàn mạch ESP32-C6 + SHT30 (`15,2 µA`). Ở `T = 60 s` (bảng 3.5b), riêng `I_q,boost` chiếm $0,5 / 0,5704 = \mathbf{87,7\%}$ tổng điện năng tiêu thụ!
   - **Đánh giá `MCP1700-3302E` (phản biện ngược thông minh):** Dù `MCP1700` có $I_q = 1,6\text{ }\mu\text{A}$ và hiệu suất $\approx 3,3/3,7 = \mathbf{89,2\%}$, nhưng **dòng định mức tối đa chỉ `250 mA`** — nhỏ hơn đỉnh dòng phát Wi-Fi `+20 dBm` của ESP32-C6 (`280–340 mA`) nên rất dễ gây **Brownout Reset** nếu thiếu tụ xả lớn. Giải pháp phần cứng đúng cho bản sản phẩm là dùng **LDO dòng lớn dropout thấp (`AP2112K-3.3` 600 mA, $I_q = 55\text{ }\mu\text{A}$ hoặc `XC6220` 1 A, $I_q = 8\text{ }\mu\text{A}$)** hoặc **Buck-Boost đồng bộ (`TPS63020` / `TPS63070`, $\eta > 90\%$)** cấp thẳng vào chân `3V3` của module ESP32-C6 rời (không qua bo DevKit).

3. **Tuổi thọ pin 18650 cho nút Relay chạy `WIFI_PS_NONE`:**
   - Do `esp_wifi_set_ps(WIFI_PS_NONE)` bật bộ thu Wi-Fi 100% thời gian (`AP+STA`), dòng tải trung bình $I_{\text{load,Relay}} \approx 75\text{–}85\text{ mA}$ (lấy trung bình `80 mA`, gồm RX liên tục + TX chuyển tiếp + LED/chip USB trên DevKit).
   - Qua Boost 5 V + LDO DevKit: $I_{\text{bat,Relay}} = 1,648 \times 80 + 0,5 \approx \mathbf{132,3\text{ mA}}$ (dải `124–141 mA`).
   - Tuổi thọ thực tế với pin `2400 mAh`:
     $$T_{\text{Relay}} = \frac{C_{\text{eff}}}{I_{\text{bat,Relay}}} = \frac{2040}{132,3} \approx \mathbf{15,4\text{ giờ}} \quad (\text{dải } \mathbf{14,5\text{–}16,5\text{ giờ}}; \text{ tính theo } 2400\text{ mAh danh định cũng chỉ } \sim 17\text{–}19\text{ giờ})$$
   - **Kết luận:** Nút Relay Wi-Fi AP+STA bắt buộc cấp nguồn cố định (Adapter 5 V / PoE) trong triển khai thực tế; nếu buộc phải chạy Relay bằng pin nhiều tháng thì phải chuyển sang **IEEE 802.15.4 / Zigbee / Thread** (hoặc **Wi-Fi 6 Target Wake Time — TWT** có đồng bộ lịch ngủ).

---

### Q6. Đối chiếu Link Budget 2,4 GHz (50 m, 3 tường) với thực nghiệm thực tế tại D9 P307 (T2, T4, T5)

#### (a) Câu hỏi dự kiến
> *"Ở Mục 2.1, các em tính Link Budget cho cự ly 50 m xuyên 3 tường (mỗi hop 25 m xuyên 2 tường) để chứng minh 1-hop đứt và 2-hop sống. Nhưng sang Mục 10, phép đo thực tế T4 và T5 tại phòng D9 P307 lại chỉ đo ở khoảng cách 4 m qua 1 bức tường bê tông 0,6 m, còn T2 đặt gần phòng mà RSSI trung bình đã xuống `-59,67 dBm`. Tại sao lý thuyết và thực nghiệm lại lệch nhau như vậy?"*

#### (b) Người chịu trách nhiệm
- **Trả lời chính:** **SV1 (Nguyễn Bá Tú)** (công thức Link Budget Mục 2.1) + **SV3 (Bùi Hải Anh)** (bối cảnh đo thực địa D9 P307 ở T4, T5).
- **Bọc lót:** **SV2 (Hà Quốc Cường)** (tham số TX power / RSSI / kết quả T2).

#### (c) Câu trả lời ngắn gọn nói trực tiếp trước hội đồng (30–45 giây)
> *"Thưa cô, nhóm em xin giải thích rõ sự khác biệt giữa mô hình thiết kế và phép đo thực địa tại D9 P307:*
>
> *Thứ nhất, Link Budget `50 m – 3 tường` ở Mục 2.1 là **kịch bản biên xấu nhất (worst-case design)** để chứng minh về mặt vật lý vì sao kiến trúc 2-hop cải thiện tới **`+18,02 dB`** (hơn 63 lần công suất thu) so với 1-hop. Khi thực nghiệm tại lớp học **D9 P307**, do giới hạn không gian phòng học nên nhóm mới thực hiện phép đo vật cản nặng ở cự ly **`4 m` xuyên tường bê tông cốt thép dày `0,6 m`** — đây là một hạn chế về mặt bằng thực nghiệm mà nhóm thẳng thắn ghi nhận.*
>
> *Thứ hai, quy đổi về suy hao: một bức tường **bê tông cốt thép dày `0,6 m`** gây suy hao `20–30 dB` (tương đương ~2 tường gạch `20 cm` trong mô hình lý thuyết), nhưng suy hao không gian tự do `FSPL(4 m) = 52,09 dB` vẫn nhỏ hơn `FSPL(25 m) = 68,01 dB` khoảng **`15,9 dB`** — nên thực nghiệm tại 4 m vẫn cho biên tín hiệu rất cao (PDR 98–100%, RTT ~7,8 ms).*
>
> *Thứ ba, ở **T2**, dù đặt gần nhưng RSSI đo được `-59,67 dBm` thấp hơn tính toán không gian tự do lý tưởng vì: (1) anten PCB của ESP32 không đẳng hướng (lệch góc/đặt sát mặt bàn giảm `5–10 dB`), (2) công suất phát ở tốc độ cao (802.11n/ax) thấp hơn mức đỉnh `+20 dBm` của 802.11b từ `3–6 dB`, và (3) phản xạ đa đường cùng nhiễu đồng kênh 2,4 GHz trong tòa nhà."*

#### (d) Chi tiết kỹ thuật & công thức/con số dẫn chứng (khi cô hỏi xoáy thêm)

1. **Bảng đối chiếu định lượng Lý thuyết (Mục 2.1) vs Thực nghiệm (T2, T4, T5 tại D9 P307):**

   | Kịch bản | Khoảng cách $d$ | Vật cản | $\text{FSPL}(d)$ (dB) | Suy hao tường (dB) | $P_{\text{RX}}$ lý thuyết *(không tính fading 15 dB)* | Kết quả đo thực tế |
   |---|---|---|---|---|---|---|
   | **Mục 2.1 — 1-hop biên** | `50 m` | 3 tường gạch 20 cm | `74,03` | `36,0` | `-86,03 dBm` (`-101,03 dBm` khi trừ 15 dB fading → **đứt**) | *Chưa đo được đủ 50 m* |
   | **Mục 2.1 — 2-hop biên** | `2 × 25 m` | 2 tường/hop | `68,01` | `24,0` | `-68,01 dBm` (`-83,01 dBm` khi trừ 15 dB fading → **margin +4,99 dB**) | *Chưa đo được đủ 2×25 m* |
   | **T2 (1-hop thực tế)** | Trong phòng (~3–5 m) | Không tường (LOS/bàn ghế) | `~50–54` | `0` | `~-26` đến `-30 dBm` *(lý tưởng)* | **RSSI avg = `-59,67 dBm`** (`-68..-56`), PDR **100%**, RTT **`7,871 ms`** |
   | **T4 / T5 (D9 P307)** | `4 m` | 1 tường bê tông `0,6 m` | **`52,09`** | `~20–30` *(ITU-R P.2040)* | `~-48` đến `-58 dBm` *(trừ thêm mất mát anten/đa đường → `-65..-75 dBm`)* | T5 mới ghi **Relay 1.1: `49/50` (98%), RTT `7,8 ms`** *(chưa chốt bảng Leaf & RSSI)* |

2. **Giải thích khoa học cho khoảng chênh `~25–30 dB` của T2 (`-59,67 dBm` vs FSPL lý tưởng):**
   - **Anten PCB không đẳng hướng & detuning:** Thông số `+2 dBi` trong datasheet là độ lợi **đỉnh (peak gain)** trong buồng không phản xạ (anechoic chamber). Khi đặt bo DevKit trên bàn học/breadboard, gần dây USB và thân người, độ lợi thực tế giảm xuống `-3` đến `-6 dBi` ở hướng bất lợi (mất `10–15 dB` cho cả 2 đầu TX+RX).
   - **TX Power Backoff theo tốc độ bit (MCS):** Theo ESP32-C6 Datasheet, mức `+20 dBm` chỉ đạt ở 802.11b `1–11 Mbps`; ở 802.11n/ax tốc độ cao (MCS7), công suất phát thực tế tự hạ xuống `+15..+17 dBm` (mất `3–5 dB`).
   - **Fading đa đường trong phòng học hẹp (Multipath):** Phản xạ từ tường bê tông, bảng từ, bàn ghế khung sắt tạo giao thoa triệt tiêu cục bộ (`5–15 dB`) — minh chứng ngay trong T2 là RSSI dao động rộng tới **`12 dB`** (`-68` đến `-56 dBm`) dù 2 nút đứng yên!

3. **Hành động gỡ điểm cực mạnh nếu còn thời gian trước buổi bảo vệ:**
   - Ra hành lang nhà D9 đo nhanh **1 lượt T5 so sánh trực tiếp 1-hop vs 2-hop** ở cự ly lớn hơn (`20–35 m`, rẽ góc hành lang/xuyên 2 tường phòng học), lấy đúng cặp số liệu `PDR_1hop` (tụt mạnh hoặc đứt) đối chiếu `PDR_2hop ≥ 90%` để lấp khoảng trống giữa Mục 2.1 và Mục 10.
   - Nếu không kịp đo thêm trước khi bảo vệ: tuyệt đối **không bịa số**, trình bày trung thực giới hạn không gian D9 P307 và dùng bảng quy đổi $\text{FSPL}(4\text{ m}) = 52,09\text{ dB}$ vs $\text{FSPL}(25\text{ m}) = 68,01\text{ dB}$ như trên.

---

## PHẦN 2. PHÂN VAI PHẢN BIỆN NHANH & MẸO ỨNG XỬ CÂU KHÓ

### 2.1. Ma trận phân vai — "Ai trả lời câu nào?"

| Thành viên | Sân nhà (Trả lời chính) | Từ khóa nhận diện câu hỏi của cô | Người bọc lót |
|---|---|---|---|
| **SV1 — Nguyễn Bá Tú** *(Phần cứng, Cảm biến, Năng lượng, Link Budget)* | • Lựa chọn **SHT30** vs DHT11 (I2C, CRC-8, sai số ±0,2°C)<br>• Chọn **ESP32-C6 + ESP32 DevKit V1** vs ESP8266/STM32<br>• **BOM** chi phí & nguồn cấp (Pin 18650, Boost 5 V, MCP1700/LDO)<br>• **Ngân sách năng lượng Mục 3.5** (**Q5**)<br>• **Link Budget 2,4 GHz** (`FSPL`, suy hao tường, **Q6**)<br>• Các chỉ tiêu R1–R10 & FR/NFR | *"cảm biến"*, *"sai số"*, *"CRC SHT30"*, *"pin"*, *"dòng ngủ"*, *"tuổi thọ"*, *"Boost 5V"*, *"MCP1700"*, *"Link Budget"*, *"FSPL"*, *"50m"*, *"BOM"* | **SV2** (khi hỏi sang Deep Sleep/WIFI_PS_NONE), **SV3** (khi đối chiếu T1/T5) |
| **SV2 — Hà Quốc Cường** *(RF, Tree, Giao thức, Firmware, Relay)* | • So sánh **Wi-Fi Tree vs Zigbee**<br>• **Địa chỉ phân cấp 1 byte** (`0x00 / 0x10 / 0x11 / 0x12`), Private Network 2 lớp<br>• **4 bản tin nhị phân** (27B/13B/30B/9B, Big-Endian)<br>• **Relay AP+STA** kênh 6, tách subnet `.4.1`/`.5.1`, `WIFI_PS_NONE` (**Q3**)<br>• **Forwarding, chống lặp `WSN_DEDUP_SLOTS`, lỗi `dup_ack` RTT** (**Q4**)<br>• **Tái thiết lập mạng Tree & Scale >500 nút** (**Q1, Q2**) | *"firmware"*, *"ESP-IDF"*, *"AP+STA"*, *"subnet"*, *"kênh 6"*, *"blocking 500ms"*, *"dedup"*, *"RTT"*, *"vòng lặp"*, *"hop_count"*, *"reconnect"*, *"500 nút"* | **SV1** (nếu hỏi về RF/Link Budget), **SV3** (nếu hỏi về log GW/Dashboard) |
| **SV3 — Bùi Hải Anh** *(Gateway, Dashboard, Test Plan, CSV)* | • Luồng **Gateway → PC Dashboard** (`HELLO_DASHBOARD` 5 s, UDP `:5001`)<br>• **Watchdog 0,5 s**, ngưỡng **`NODE_OFFLINE_S = 20 s`**, cảnh báo & khôi phục **T6** (**Q1**)<br>• Cách tính **PDR / PLR / RTT / RSSI** trên Dashboard (`denom_m()`) & xuất **CSV/Excel**<br>• Kịch bản thực địa **T1–T8 tại D9 P307** (**Q6**), demo video & quản lý phiên đo | *"dashboard"*, *"HTML/Python"*, *"CSV"*, *"watchdog"*, *"cảnh báo mất nút 20s"*, *"PDR tính thế nào"*, *"test plan T1–T8"*, *"D9 P307"*, *"video"* | **SV2** (nếu cô hỏi sâu vào `gateway.c` hoặc gói nhị phân) |

### 2.2. Kịch bản chuyển bóng (Handoff) mượt giữa 3 thành viên
- **Nguyên tắc 5 giây:** Khi cô hỏi câu thuộc phần bạn mình, người đang cầm mic **không im lặng lúng túng** mà nói gọn: *"Thưa cô, phần thiết kế [mạch nguồn / firmware Relay / Dashboard T6] do bạn [Tú/Cường/Hải Anh] trực tiếp thực hiện, em xin mời bạn trình bày chi tiết ạ."*
- **Nguyên tắc hỗ trợ (không cắt lời):** Nếu đồng đội trả lời thiếu 1 con số quan trọng (ví dụ quên `I_q = 0,5 mA` hay quên `HELLO_DASHBOARD` 5s), chỉ giơ tay xin phép bổ sung **sau khi bạn nói xong**: *"Thưa cô, em xin phép bổ sung thêm một ý ngắn về phía [firmware/Dashboard] ạ..."*

### 2.3. Mẹo ứng xử câu khó / câu bẫy trước PGS. TS. Lê Minh Thùy
1. **Tuyệt đối không dùng số datasheet để "lấp liếm" số đo thực nghiệm:** Câu cửa miệng trong đề bài là *"không thay thế kết quả bằng datasheet"*. Với hạng mục chưa đo thực tế (như **T7 đo dòng thực tế** hoặc **T5 ở đủ 50 m**), phải nói rõ: *"Đây là ước tính lý thuyết từ datasheet/schematic; hạn chế của nhóm là chưa kịp đo thực tế bằng đồng hồ dòng/trên hành lang 50 m, nhóm xin ghi nhận để hoàn thiện."* — Thừa nhận trung thực luôn được điểm cao hơn cố cãi.
2. **Công thức trả lời 3 bước cho mọi câu hỏi xoáy ("Cắt – Đáp – Nâng"):**
   - **Cắt thẳng vào kết luận (5–10 s):** Trả lời ngay *Có/Không* hoặc *Con số/Cơ chế chính* (đừng rào đón dài dòng).
   - **Đáp bằng dẫn chứng code/số liệu (15–20 s):** Nêu đúng tên hằng số, dòng logic, công thức hoặc kết quả đo.
   - **Nâng cấp giải pháp (10–15 s):** Nếu có nhược điểm (blocking 500 ms, 8 ô dedup, Boost 54%, không phân biệt lỗi SHT30), chủ động nêu ngay cách sửa ngắn gọn — chứng tỏ nhóm **làm chủ toàn bộ hệ thống**.
3. **Cảnh giác các câu hỏi "vặn định nghĩa":**
   - *"Tại sao không lấy `RTT / 2` làm độ trễ một chiều?"* → Trả lời: Vì 2 chiều không đối xứng (chiều lên mang `DATA 27B` + xử lý Relay/I2C/log, chiều về `ACK 13B` + khác biệt hàng đợi CSMA/CA), đồng thời 2 nút không đồng bộ đồng hồ mức mili-giây (không có PTP/NTP), nên nhóm chỉ báo cáo **RTT đo tại cùng 1 đồng hồ `esp_timer_get_time()`** của nút nguồn.
   - *"PDR của các em tính theo mẫu số nào?"* → Trả lời: Trên Gateway (`GW_SUMMARY`) tính $\text{PDR} = \frac{\text{count\_rx}}{M} \times 100\%$ với $M = \text{tx\_total}$ nhận từ gói `STOP` (chống trùng bằng `dedup_table`); trên Dashboard khi chạy live giữa chừng dùng `max_seq - min_seq + 1` và chốt theo `M` khi nhận `STOP`.
4. **Chuẩn bị sẵn trên máy tính trước giờ bảo vệ:**
   - Mở sẵn 3 tab: (1) `dashboard.py` chạy live hoặc `--simulate`, (2) File log thô UART của **T2** & **T3/T6** (có dòng `src=1.1.1 sender=1.1 hop=2`), (3) Sơ đồ `D:\Studyspace\WSN\diagrams\wsn-tree-architecture.png` (và `wsn-tree-architecture.html`, `wsn-tree-3nodes.html`).

---

## PHẦN 3. CHECKLIST VÁ GẤP CÁC LỖI MÂU THUẪN NỘI TẠI TRONG GOOGLE DOC BÁO CÁO

> **Cảnh báo:** Hội đồng đọc lướt báo cáo sẽ phát hiện ngay các lỗi mâu thuẫn số liệu giữa Phần 1, Phần 2 và Phần 3. Nhóm **bắt buộc vá hết nhóm P0 và P1** trước khi xuất PDF nộp/in.

### Mức P0 — Lỗi mâu thuẫn chí mạng (Phải sửa ngay lập tức)

- [ ] **1. Mâu thuẫn chu kỳ gửi R4 (`60 s`) vs ngưỡng mất nút `20 s` (R7, R8, FR-05) vs thực nghiệm (`10 s`)** *(Phụ trách: SV1 + SV3)*
  - **Đang sai ở báo cáo:** `R4` (Phần 1 Mục 1) ghi *"Chu kỳ lấy mẫu: 10 giây/lần. Chu kỳ gửi: 60 giây/lần"*, trong khi `R7`, `R8`, `FR-05`, Mục 3 ghi mất nút sau **`20 s`**, còn Mục 7 và Mục 10 lại đo ở chu kỳ **`10 s`**. (Gửi 60 s mà timeout 20 s là vô lý!)
  - **Cách sửa:** Đổi `R4` thành: *"Chu kỳ lấy mẫu & gửi thử nghiệm: **10 s/lần** (cấu hình được `60 s/lần` khi đánh giá năng lượng T7; khi đó ngưỡng timeout điều chỉnh tương ứng `≥ 130 s` theo quy tắc $T_{\text{offline}} \ge 2 T_{\text{send}} + 10\text{ s}$)."*

- [ ] **2. Mâu thuẫn nguồn cấp: R3 (`MCP1700 3,3 V`) vs Mục 3.5 & BOM Mục 4.1 (`Boost 5,0 V`)** *(Phụ trách: SV1)*
  - **Đang sai ở báo cáo:** `R3` ghi *"Pin Li-ion 18650 + ổn áp MCP1700 3,3 V"*, nhưng toàn bộ Mục 3.5, BOM Mục 4.1, Mục 7, Mục 8 đều dùng *"Mạch sạc xả 18650 tích hợp Boost 5,0 V → LDO DevKit"* và không hề mua MCP1700.
  - **Cách sửa:** Sửa `R3` thành *"Pin Li-ion 18650 (3,7 V – 2200–2600 mAh) + mạch sạc xả tích hợp Boost 5,0 V cấp cho bo DevKit (GW cấp USB 5 V)"*. Chuyển ý `LDO 3,3 V dòng cao / Buck-Boost` xuống phần *Hạn chế & cải tiến năng lượng* (Mục 3.5 / Mục 6).

- [ ] **3. Lỗi cộng tiền BOM Mục 4.1 (`ESP32 DOIT DevKit V1` cần mua = `0` vẫn cộng `90.000 VNĐ`)** *(Phụ trách: SV1)*
  - **Đang sai ở báo cáo:** Dòng 2 BOM ghi `Đã có: 1 | Cần mua: 0 | Giá tiền: 90.000 VNĐ`, vẫn cộng vào tổng `974.000 VNĐ` (`450 + 90 + 145 + 139 + 60 + 90`), trong khi dòng 1 (`ESP32-C6`, đã có 1, mua 2 = `450k`) lại không cộng bo đã có → tiêu chuẩn cộng không nhất quán.
  - **Cách sửa:** Đổi dòng 2 `Giá tiền mua mới` thành **`0 VNĐ`** (ghi chú giá tham khảo bo có sẵn `90.000 VNĐ` và 1 bo ESP32-C6 có sẵn `~225.000 VNĐ`) → chốt **Tổng chi phí thực mua = `884.000 VNĐ`**, đồng bộ lại ở `R3` và `NFR-05`. *(Hoặc tách rõ 2 cột: "Chi phí mua mới: 884.000 VNĐ" và "Tổng giá trị linh kiện: ~1.199.000 VNĐ").*

- [ ] **4. Lỗi copy-paste ở Mục 7 (Bảng lựa chọn phương án — dòng `Năng lượng`)** *(Phụ trách: SV2 + SV1)*
  - **Đang sai ở báo cáo:** Cột *Phương án chọn / lý do* của dòng **Năng lượng** đang bị dán nhầm nguyên văn từ dòng *Dữ liệu / chu kỳ gửi*: *"Chọn Phương án A: Dễ dàng truyền tải bản tin chứa đầy đủ trường dữ liệu phục vụ đo lường hiệu năng mạng (PDR, độ trễ, vết đường đi) về Gateway."*
  - **Cách sửa:** Viết lại đúng nội dung năng lượng: *"Chấp nhận đánh đổi năng lượng (Zigbee tối ưu hơn) để ưu tiên độ tin cậy 2-hop và tận dụng phần cứng có sẵn; khắc phục bằng cấp nguồn cố định/USB cho GW & Relay và áp dụng Deep Sleep cho các nút lá chạy pin."*

### Mức P1 — Lỗi trống nội dung & vênh thông số lớn (Bắt buộc vá trước khi nộp)

- [ ] **5. Chèn sơ đồ mạng còn trống ở cuối Mục 8** *(Phụ trách: SV2)*
  - **Đang sai ở báo cáo:** Cuối Mục 8 vẫn còn dòng chữ template: *"Chèn sơ đồ mạng thể hiện tuyến 1-hop và 2-hop, vị trí relay, các liên kết và giao thức truyền. `[…]`"*.
  - **Cách sửa:** Chèn trực tiếp ảnh đã xuất sẵn `D:\Studyspace\WSN\diagrams\wsn-tree-architecture.png` (nguồn HTML tại `wsn-tree-architecture.html` và `wsn-tree-3nodes.html`) vào Mục 8 kèm chú thích hình thể hiện rõ tuyến 1-hop (`1.1 → 1`) và 2-hop (`1.1.1/1.1.2 → 1.1 → 1`).

- [ ] **6. Thống nhất khoảng cách triển khai (`10–15 m` vs `25 m` vs `4 m`)** *(Phụ trách: SV1 + SV3)*
  - **Đang sai ở báo cáo:** Mục 1 Phần 2 ghi Relay cách GW **`10–15 m`**; Mục 2.1 & Mục 8 ghi **`~25 m`/hop (tổng `50 m`)**; Mục 10 (T4, T5) lại ghi **`4 m` xuyên tường bê tông `0,6 m`**.
  - **Cách sửa:** Phân tách rõ 3 khái niệm trong văn bản: (1) *Kịch bản tính toán Link Budget biên*: `50 m` (`2 × 25 m`), (2) *Bố trí khuyến nghị thực tế hành lang/phòng học*: `10–25 m`/chặng, (3) *Điều kiện đo thực nghiệm tại phòng D9 P307*: `4 m` xuyên tường bê tông `0,6 m` (giải thích giới hạn mặt bằng lớp học).

- [ ] **7. Điền đầy đủ toàn bộ các ô `[…]` và bảng trống ở Phần 1, Mục 5, Mục 10 và Phần 3** *(Phụ trách: Cả 3 thành viên)*
  - **Phần 1 Mục 3 & 4 (Kế hoạch 13 tuần & Nhiệm vụ):** Sửa dòng cũ *"Chưa lắp đặt prototype"* (Tuần 5–6), *"Đang thực hiện (Hoàn thành trong hôm nay)"* (Tuần 7–8) và điền trạng thái hoàn thành cho Tuần 10–13.
  - **Phần 2 Mục 5 & Mục 10 (Kết quả T1–T8):** Hiện Mục 5 mới có mỗi `T2`; các phiếu T3/T4/T5/T6/T8 ở Mục 10 bỏ trống số gói, PDR, RTT, RSSI (chỉ có 1 mảnh `"Rtt = 7.8ms, node 1.1 49/50"` ở T5), thiếu hẳn phiếu T1, T2, T7; bảng tổng hợp T1–T8 toàn `[…]`. Cần lấy số liệu từ file CSV/log trên Google Drive điền đầy đủ (mục nào chưa đo được như T7 dòng thực tế thì ghi trung thực *"Ước tính lý thuyết từ Mục 3.5 — chưa đo thực tế"*).
  - **Phần 3 (Mục 1, 2, 3, 4, 5):** Điền bảng Tổng hợp mức đáp ứng yêu cầu, Tự đánh giá 3 thành viên, Tỷ lệ đóng góp thực tế (`30% / 40% / 30%`), Tự chấm Rubric 100 điểm, và tích `☑` các điều kiện nghiệm thu đã đạt ở Mục 5.

### Mức P2 — Lỗi chi tiết nhỏ giúp báo cáo "sạch bóng" (5 phút sửa)

- [ ] **8. Đồng bộ thời gian chuyển đổi SHT30 ở Bảng 3.5a (`15 ms` → `20 ms`)** *(SV1)*: Trong `sht3x.c`, `SHT3X_CONVERSION_MS = 20 ms` (còn datasheet tối đa `15,5 ms` ở High Repeatability). Nên chú thích rõ `15 ms` lấy theo datasheet, còn firmware chờ `20 ms` để đảm bảo an toàn chuyển đổi.
- [ ] **9. Sửa chú thích lệch giữa `R1` và `NFR-01a`** *(SV1)*: Ghi rõ `R1` (`-10..60°C`, sai số `±0,5°C`) là *yêu cầu đề bài*, còn `NFR-01a` (`-40..+125°C`, `±0,2..0,3°C`) là *thông số thực tế của SHT30 vượt chuẩn R1*.
- [ ] **10. Điền chữ bị thiếu ở cuối Mục 7** *(SV1/SV2)*: Cụm *"trong khi các nút cảm biến lá ( ) áp dụng chu kỳ..."* → sửa thành *"trong khi các nút cảm biến lá **(N1, N2)** áp dụng chu kỳ..."*.
- [ ] **11. Bổ sung câu giải thích ngắn về `t_awake` & `Relay pin` ngay dưới Bảng 3.5b** *(SV1)*: Thêm 2 dòng ghi chú ngay trong báo cáo: *(i) Bảng 3.5b chỉ tính phần lõi đo–gửi `25 ms` chưa bao gồm chi phí reconnect Wi-Fi sau Deep Sleep (`0,4–2 s`); (ii) Nút Relay chạy `WIFI_PS_NONE` tiêu thụ ~132 mA tại pin (~15–17 h/pin 18650) nên vận hành thực tế dùng nguồn USB/Adapter cố định.* — **Đón đầu trước khi cô hỏi!**
