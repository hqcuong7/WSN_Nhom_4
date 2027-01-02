# Hướng dẫn Triển khai, Thực nghiệm & Viết Báo cáo cho T6 (Tự định tuyến) và T7 (Deep Sleep)

> **Tài liệu bàn giao cho thành viên & AI Agent thực hiện T6, T7 — EE4552 Nhóm 04**
> Code firmware cho cả T6 và T7 **đã được tích hợp sẵn** vào workspace `D:\Studyspace\WSN\sht3x_wifi_2hop_espidf` dưới dạng cờ **Kconfig** (mặc định tắt để không ảnh hưởng T2–T5/T8) kèm sẵn 3 file preset `sdkconfig.defaults.t6` / `sdkconfig.defaults.t7`.

---

## 0. Tóm tắt nhanh cho AI Agent của thành viên

- **Gateway (`gateway/main/gateway.c`):** **Không cần sửa.** Đã tự chấp nhận mọi gói hợp lệ (`hop=1` hoặc `hop=2`) từ `1.1`, `1.2`, `1.1.1`.
- **Relay (`relay_node/main/relay_node.c`):** Đã thêm cờ `CONFIG_WSN_RELAY_ALLOW_FAILOVER` (mặc định `n`). Khi bật `y`, Relay `1.2` chấp nhận chuyển tiếp Leaf failover (`src_id = 1.1.1`), giữ nguyên `src_id = 1.1.1` trên Dashboard và in log `T6 RELAY_FWD_FAILOVER`.
- **Leaf (`sensor_node/main/sensor_node.c`):**
  - **T6 (`CONFIG_WSN_AUTO_FAILOVER=y`):** Quét Wi-Fi trên Channel `6` theo thứ tự ưu tiên:
    1. Relay cha gốc `WSN-RELAY-<CONFIG_WSN_PARENT_RELAY_INDEX>` (`WSN-RELAY-1`)
    2. Relay dự phòng `WSN-RELAY-*` có RSSI mạnh nhất (`WSN-RELAY-2`)
    3. Gateway trực tiếp `WSN-GW` (`192.168.4.1:5000`, `hop=1`) nếu không còn Relay nào
    - **Failback tự động:** Khi đang chạy trên tuyến dự phòng, cứ mỗi `CONFIG_WSN_FAILBACK_CHECK_INTERVAL` gói (mặc định `3` gói ≈ `30 s`), Leaf tự quét lại Channel `6`; nếu thấy `WSN-RELAY-1` hồi phục (`RSSI ≥ -85 dBm`), tự chuyển ngược về `WSN-RELAY-1` (`T6 FAILBACK_TRIGGERED`).
  - **T7 (`CONFIG_WSN_ENABLE_DEEP_SLEEP=y`):** Lưu `run`, `seq`, `count_tx`, `stats` vào **`RTC_DATA_ATTR`** (không mất sau reset Deep Sleep), tắt LED RGB (`CONFIG_WSN_DEEP_SLEEP_DISABLE_LED=y`), tắt Wi-Fi (`esp_wifi_stop()`) sau mỗi lần gửi/nhận ACK, in log `T7 SLEEP_ENTER seq=... awake_ms=... sleep_ms=...` rồi gọi `esp_deep_sleep(sleep_us)` cho phần thời gian còn lại của chu kỳ `SAMPLE_PERIOD_MS`.

---

## PHẦN 1 — TEST T6: CẢNH BÁO OFFLINE & TỰ ĐỊNH TUYẾN LẠI (FAILOVER + FAILBACK)

### 1.1. Sơ đồ phần cứng (1 GW + 2 Relay + 1 Leaf)
- **GW (`1`):** `ESP32 DevKit V1` — phát `WSN-GW` (`192.168.4.1/24`, Ch 6).
- **Relay chính (`1.1`):** `ESP32-C6 #1 + SHT30` — phát `WSN-RELAY-1` (`192.168.5.1/24`, Ch 6).
- **Relay dự phòng (`1.2`):** `ESP32-C6 #2 + SHT30` — phát `WSN-RELAY-2` (`192.168.5.1/24`, Ch 6).
- **Leaf (`1.1.1`):** `ESP32-C6 #3 + SHT30` — ban đầu nối vào `WSN-RELAY-1`.

```text
Trạng thái bình thường:    Leaf (1.1.1) ──► Relay 1.1 ──► Gateway (1)
Ngắt nguồn Relay 1.1:      Leaf (1.1.1) ──► Relay 1.2 ──► Gateway (1)  [Dashboard báo ĐỎ 1.1 OFFLINE < 30s; 1.1.1 đổi sender: 1.1 -> 1.2]
Cắm lại nguồn Relay 1.1:   Leaf (1.1.1) ──► Relay 1.1 ──► Gateway (1)  [Dashboard báo 1.1 RECOVERY; sau ~30s 1.1.1 tự hồi phục sender: 1.2 -> 1.1]
```

### 1.2. Lệnh build & nạp 3 bo ESP32-C6 cho T6 (ESP-IDF Terminal)
*(Thay `COM_R1`, `COM_R2`, `COM_L1` bằng cổng COM thực tế trên máy.)*

```powershell
Remove-Item Env:IDF_TARGET -ErrorAction SilentlyContinue

# 1. Nạp Relay chính 1.1 (WSN-RELAY-1, bật ALLOW_FAILOVER)
cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\relay_node
Copy-Item .\sdkconfig.defaults.t6 .\sdkconfig.defaults -Force
Remove-Item .\sdkconfig -ErrorAction SilentlyContinue
idf.py set-target esp32c6
idf.py -p COM_R1 flash

# 2. Nạp Relay dự phòng 1.2 (WSN-RELAY-2, bật ALLOW_FAILOVER)
(Get-Content .\sdkconfig) -replace '^CONFIG_WSN_RELAY_INDEX=\d+', 'CONFIG_WSN_RELAY_INDEX=2' | Set-Content .\sdkconfig
idf.py -p COM_R2 flash

# 3. Nạp Leaf 1.1.1 (bật AUTO_FAILOVER + FAILBACK)
cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\sensor_node
Copy-Item .\sdkconfig.defaults.t6 .\sdkconfig.defaults -Force
Remove-Item .\sdkconfig -ErrorAction SilentlyContinue
idf.py set-target esp32c6
idf.py -p COM_L1 flash
```

### 1.3. Quy trình đo & quay video T6 (step-by-step)
1. Cấp nguồn **GW (`1`)**, **Relay `1.1`**, **Relay `1.2`**, **Leaf `1.1.1`**.
2. Kết nối Wi-Fi laptop vào `WSN-GW`, mở Dashboard 2-hop:
   ```powershell
   python D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\dashboard\dashboard.py
   ```
   Vào `http://127.0.0.1:8888`, chọn phiên **`T6`**, bấm **Bắt đầu phiên mới**.
3. **Pha 1 — Ổn định (~60 s):** Xác nhận trên Dashboard cả `1.1`, `1.2`, `1.1.1` đều `ONLINE`, và `1.1.1` đang có `sender = 1.1 (hop = 2)`.
4. **Pha 2 — Gây lỗi (bắt đầu quay màn hình / bấm giờ `t0`):** **Rút nguồn Relay `1.1`**.
   - Quan sát trên Dashboard & log:
     - Sau khoảng **5–15 s**, Leaf `1.1.1` tự chuyển tuyến sang `WSN-RELAY-2` → cột `sender` của `1.1.1` đổi từ **`1.1` → `1.2`** (dữ liệu cảm biến của `1.1.1` **không bị đứt lâu**!).
     - Đúng mốc **`20 s` (< `30 s`, đạt FR-05)**, Dashboard bật **banner đỏ OFFLINE** cho `Relay 1.1` và ghi `t_detect` vào `T6_events.csv` + `T6.log`.
5. **Pha 3 — Khôi phục (sau khi báo đỏ thêm ~30 s):** **Cắm lại nguồn Relay `1.1`**.
   - Quan sát `Relay 1.1` chuyển lại `ONLINE` (ghi sự kiện `RECOVERY` + `outage_s`).
   - Sau khoảng **3 gói (~30 s)**, Leaf `1.1.1` tự quét thấy `WSN-RELAY-1` đã hồi phục và tự chuyển ngược `sender` từ **`1.2` → `1.1`** (`T6 FAILBACK_TRIGGERED`).
6. Lưu trọn bộ bằng chứng: `T6.csv`, `T6_events.csv`, `T6.log`, log UART của Leaf `1.1.1` (nếu cắm monitor), ảnh chụp màn hình banner đỏ + bảng đổi `sender`, và video demo.

---

## PHẦN 2 — TEST T7: ĐÁNH GIÁ NĂNG LƯỢNG VỚI DEEP SLEEP

### 2.1. Kiến trúc Deep Sleep trên Leaf (`1.1.1`)
- **Chỉ Leaf dùng Deep Sleep** (Gateway và Relay phải bật SoftAP liên tục để nghe gói tin nên không Deep Sleep).
- Chu trình mỗi lần thức dậy của Leaf:
  1. Thức dậy từ Timer (`ESP_SLEEP_WAKEUP_TIMER`), khôi phục `run`, `seq`, `count_tx`, `stats` từ `RTC_DATA_ATTR`.
  2. Khởi tạo Wi-Fi STA, kết nối `WSN-RELAY-1` và lấy IP DHCP.
  3. Đọc cảm biến SHT30 (I²C ~20 ms), gửi `DATA 27B`, chờ `ACK 13B`.
  4. In dòng log `T7 SLEEP_ENTER seq=... awake_ms=... sleep_ms=...`.
  5. Tắt Wi-Fi (`esp_wifi_stop()`) và gọi `esp_deep_sleep(sleep_us)` để ngủ đúng phần còn lại của chu kỳ (`10 s` hoặc `60 s`).
  6. Đủ `M = 100` gói → gửi `STOP 30B` → vào Deep Sleep vô hạn cho tới khi bấm RESET.

### 2.2. Lệnh build & nạp Leaf cho T7
```powershell
Remove-Item Env:IDF_TARGET -ErrorAction SilentlyContinue
cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\sensor_node
Copy-Item .\sdkconfig.defaults.t7 .\sdkconfig.defaults -Force
Remove-Item .\sdkconfig -ErrorAction SilentlyContinue
idf.py set-target esp32c6

# Mốc 1: Chu kỳ T = 10 s (mặc định trong sdkconfig.defaults.t7)
idf.py -p COM_L1 flash monitor

# (Tùy chọn) Mốc 2: Chu kỳ T = 60 s (so sánh đúng Bảng 3.5b trong báo cáo)
(Get-Content .\sdkconfig) -replace '^CONFIG_WSN_SAMPLE_PERIOD_MS=\d+', 'CONFIG_WSN_SAMPLE_PERIOD_MS=60000' | Set-Content .\sdkconfig
idf.py -p COM_L1 flash monitor
```

### 2.3. Cách đo & tính năng lượng cho T7
1. **Lấy `t_awake` và `t_sleep` thực tế từ log UART của Leaf:**
   - Đọc trực tiếp từ các dòng `T7 SLEEP_ENTER seq=... awake_ms=... sleep_ms=...` (thường `awake_ms ≈ 800–1500 ms` do thời gian kết nối lại Wi-Fi + DHCP, lớn hơn nhiều so với mức `25 ms` lý thuyết chỉ tính TX/RX trong Bảng 3.5!).
2. **Đo dòng tiêu thụ thực tế (nếu có đồng hồ vạn năng / USB meter / INA219):**
   - Mắc nối tiếp ampe kế vào đường nguồn 5 V (hoặc 3,3 V sau LDO) của bo `ESP32-C6 DevKit`:
     - Ghi dòng đỉnh/trung bình khi **thức + Wi-Fi TX** ($I_{\text{awake}}$).
     - Ghi dòng nền khi **Deep Sleep** ($I_{\text{sleep}}$) *(lưu ý: trên bo DevKit có chip USB-UART + đèn LED nguồn + LDO nên dòng ngủ đo ở cổng 5 V sẽ cỡ vài mA chứ không xuống mức 15 µA như chip trần ESP32-C6)*.
3. **Công thức tính dòng trung bình và tuổi thọ pin 18650 (2200 mAh, hiệu suất khả dụng 90% ≈ 1980 mAh):**
   $$I_{\text{avg}} = \frac{I_{\text{awake}} \cdot t_{\text{awake}} + I_{\text{sleep}} \cdot t_{\text{sleep}}}{t_{\text{awake}} + t_{\text{sleep}}}, \qquad T_{\text{pin (giờ)}} = \frac{C_{\text{pin, hiệu dụng}}}{I_{\text{avg}}}$$
4. **Dữ liệu cần lưu:** Log UART có các dòng `T7 SLEEP_ENTER` & `T3 TX_SUMMARY`, CSV/LOG trên Dashboard (`T7_10s` / `T7_60s`), ảnh chụp đồng hồ đo dòng (nếu có), bảng so sánh **Lý thuyết (Mục 3.5) vs Thực đo (T7)**.

---

## PHẦN 3 — NỘI DUNG MẪU ĐƯA VÀO BÁO CÁO DOCS & SLIDE

### 3.1. Đoạn mẫu cho Mục 4 / Mục 5 — Cơ chế Tự định tuyến lại (T6)
> Để nâng cao khả năng chịu lỗi cho mạng cây 2-hop khi nút trung gian gặp sự cố (phép thử T6), nhóm triển khai cơ chế **tự định tuyến dự phòng và hồi phục (Auto-Failover & Failback)** trên nút lá (`CONFIG_WSN_AUTO_FAILOVER`). Khi mất kết nối Wi-Fi tới Relay cha gốc (`WSN-RELAY-1`) hoặc mất ACK liên tiếp quá ngưỡng (`2` chu kỳ), nút lá tự động quét kênh làm việc (Channel 6) và chọn nút cha mới theo thứ tự ưu tiên: **(1)** Relay cha gốc, **(2)** Relay dự phòng `WSN-RELAY-*` có RSSI mạnh nhất (vd. `WSN-RELAY-2`), và **(3)** kết nối trực tiếp về `WSN-GW` (1-hop) nếu không còn Relay khả dụng. Trong quá trình chuyển tuyến, địa chỉ định danh `src_id = 1.1.1` được giữ nguyên để Dashboard theo dõi liên tục, chỉ thay đổi trường `sender` (`1.1 → 1.2`). Đồng thời, Relay dự phòng bật cờ `CONFIG_WSN_RELAY_ALLOW_FAILOVER` để cho phép chuyển tiếp gói từ nút lá hợp lệ của nhánh khác sau khi đã vượt qua xác thực WPA2-PSK. Khi đang hoạt động trên tuyến dự phòng, cứ mỗi `3` bản tin (~`30 s`), nút lá chủ động quét kiểm tra Relay cha gốc và tự động hồi phục về tuyến chính (`1.2 → 1.1`) khi tín hiệu đạt ngưỡng (`RSSI ≥ -85 dBm`).

### 3.2. Đoạn mẫu cho Mục 5 / Mục 6 — Đánh giá Deep Sleep & Thảo luận Lý thuyết vs Thực tế (T7)
> Ở chế độ tiết kiệm năng lượng (`CONFIG_WSN_ENABLE_DEEP_SLEEP`), nút lá lưu toàn bộ trạng thái phiên đo (`run_id`, `seq`, `count_tx`, thống kê RTT/RSSI) vào bộ nhớ `RTC_DATA_ATTR`, tắt LED RGB onboard và tắt bộ thu phát Wi-Fi sau mỗi lần gửi/nhận ACK để đưa vi điều khiển ESP32-C6 vào trạng thái **Deep Sleep** cho phần thời gian còn lại của chu kỳ. Kết quả thực nghiệm T7 cho thấy thời gian thức thực tế mỗi chu kỳ (`t_awake ≈ ... ms`) lớn hơn đáng kể so với mô hình lý thuyết ở Mục 3.5 (`25 ms`) do chi phí khởi động lại hệ điều hành, quét/kết nối lại Wi-Fi WPA2-PSK và cấp phát IP qua DHCP sau mỗi lần thức dậy. Ngoài ra, trên bo phát triển `ESP32-C6 DevKit`, dòng tĩnh của chip chuyển đổi USB-UART, đèn báo nguồn và bộ ổn áp tuyến tính trên bo làm dòng nền khi ngủ cao hơn giá trị `15 µA` trên datasheet của chip trần. Đây là đánh đổi rõ rệt giữa **độ tiện lợi phần cứng/giao thức Wi-Fi** và **năng lượng tiêu thụ**; hướng cải tiến cho phiên bản sản phẩm là thiết kế PCB riêng lược bỏ USB-UART/LED nguồn, dùng IP tĩnh kết hợp lưu BSSID/Channel trong RTC RAM để rút ngắn thời gian thức xuống dưới `300 ms`, và tăng chu kỳ gửi lên `60 s` hoặc dài hơn.

---

## PHẦN 4 — LƯU Ý KHÔI PHỤC SAU KHI ĐO XONG T6/T7
Trước khi quay lại đo các bài thường (`T3/T4/T5/T8`), xóa file `sdkconfig.defaults` tạm (hoặc đặt lại `CONFIG_WSN_AUTO_FAILOVER=n`, `CONFIG_WSN_ENABLE_DEEP_SLEEP=n`, `CONFIG_WSN_RELAY_ALLOW_FAILOVER=n`) để hệ thống trở về đúng chế độ định tuyến tĩnh mặc định.
