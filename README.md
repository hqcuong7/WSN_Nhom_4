# EE4552 — Mạng Cảm Biến Không Dây Đa Chặng Dạng Cây (WSN Tree 2-Hop)

Dự án môn học **EE4552** (Đại học Bách khoa Hà Nội — Trường Điện - Điện tử):  
**Thiết kế và đánh giá mạng cảm biến không dây đa chặng dạng cây để giám sát nhiệt độ & độ ẩm trong tòa nhà** (Wi-Fi 2,4 GHz, ESP-IDF v6.1).

- **Nhóm:** 04 — **Lớp:** 173686 — **Học kỳ:** 2026.1
- **Giảng viên hướng dẫn:** PGS. TS. Lê Minh Thùy
- **Thành viên:**
  - **SV1 — Nguyễn Bá Tú** (`20232349`): Cảm biến, phần cứng, nguồn, tổng hợp báo cáo
  - **SV2 — Hà Quốc Cường** (`20231952`): RF, topology, relay, firmware ESP-IDF
  - **SV3 — Bùi Hải Anh** (`20231894`): Gateway, Web Dashboard, kế hoạch đo & xử lý dữ liệu

---

## 1. Cấu trúc thư mục

```text
D:\Studyspace\WSN\
├── README.md                    # Tài liệu tổng quan dự án (file này)
├── GEMINI.md                    # Quy tắc lưu trữ file phụ trợ cho dự án
├── sht3x_wifi_espidf\           # Demo 1-hop Star (đối chứng, bài thử T2)
│   ├── common\wsn_link\         # Header giao thức chung (27B DATA / 30B STOP / địa chỉ 1.x.y)
│   ├── gateway\                 # Firmware Gateway (ESP32 DevKit V1)
│   ├── sensor_node\             # Firmware Sensor Node 1-hop (ESP32-C6)
│   └── dashboard\               # Web Dashboard offline (Python 3 stdlib)
├── sht3x_wifi_2hop_espidf\      # Demo 2-hop Tree chính thức (bài thử T3–T8)
│   ├── common\wsn_link\         # Giao thức 2-hop + tách 2 subnet + lọc nhánh Private Network
│   ├── gateway\                 # Firmware Gateway 1 (ESP32, SoftAP WSN-GW 192.168.4.1/24)
│   ├── relay_node\              # Firmware Relay 1.X (ESP32-C6, APSTA WSN-RELAY-<X> 192.168.5.1/24)
│   ├── sensor_node\             # Firmware Leaf 1.X.Y (ESP32-C6, 2-hop qua Relay)
│   └── dashboard\               # Multi-Node Dashboard offline (3+ đường màu, T6 watchdog, CSV session)
├── diagrams\                    # Sơ đồ khối Tree (HTML/SVG) cho Kịch bản A & Kịch bản B
└── Note\                        # Tài liệu phụ trợ (phân công, nhận xét báo cáo, góp ý, ghi chú)
```

---

## 2. Phần cứng & Đấu dây SHT30

| Vai trò | Bo mạch | Target ESP-IDF | Địa chỉ logic (Hex) | Wi-Fi / Subnet |
|---|---|---|---|---|
| **Gateway (`GW`)** | ESP32 DOIT DevKit V1 | `esp32` | `1` (`0x00`) | SoftAP `WSN-GW` (`192.168.4.1/24`, Ch 6) |
| **Relay (`R`)** | ESP32-C6-WROOM-1 + SHT30 | `esp32c6` | `1.1` (`0x10`) | `APSTA`: STA→`WSN-GW`, AP→`WSN-RELAY-1` (`192.168.5.1/24`, Ch 6) |
| **Leaf `N1`** | ESP32-C6-WROOM-1 + SHT30 | `esp32c6` | `1.1.1` (`0x11`) | STA→`WSN-RELAY-1` (`192.168.5.x`) |
| **Leaf `N2`** | ESP32-C6-WROOM-1 + SHT30 | `esp32c6` | `1.1.2` (`0x12`) | STA→`WSN-RELAY-1` (`192.168.5.x`) |
| **Relay phụ / Kịch bản B** *(tùy chọn)* | ESP32-C6-WROOM-1 + SHT30 | `esp32c6` | `1.2` (`0x20`) | `APSTA`: STA→`WSN-GW`, AP→`WSN-RELAY-2` |

**Đấu dây cảm biến SHT30** (áp dụng cho cả `relay_node` và `sensor_node`; `gateway` không cần cảm biến):

| Chân SHT30 | Chân ESP32-C6 |
|---|---|
| `VCC` / `VDD` | `3V3` |
| `GND` / `VSS` | `GND` |
| `SDA` | `GPIO6` |
| `SCL` | `GPIO7` |

---

## 3. Giao thức bản tin & Quy ước mạng

- **Mạng riêng 2 lớp (Private Network):**
  - Lớp 1 (L2): WPA2-PSK riêng biệt giữa tầng Gateway (`WSN-GW`) và tầng Relay (`WSN-RELAY-<X>`).
  - Lớp 2 (L7): Địa chỉ logic phân cấp 1 byte (`4 bit Relay | 4 bit Leaf`), giới hạn `WSN_MAX_NODES = 5`. Relay `1.X` chỉ chấp nhận và chuyển tiếp gói có tiền tố con `1.X.Y`.
- **Định dạng gói UDP (cổng `:5000`, Big-Endian `>`):**
  - **`DATA` (27 byte, `0xD1`):** `type(1) + src(1) + sender(1) + dst(1) + hop(1) + run(4) + seq(4) + ts_ms(4) + len(1) + t_raw(2) + rh_raw(2) + rssi_dbm(1) + prev_rtt_us(4)`
  - **`ACK` (13 byte, `0xA1`):** `type(1) + src(1) + sender(1) + dst(1) + hop(1) + run(4) + seq(4)` *(trả từ GW → Relay → Leaf để đo RTT 2-hop đầu-cuối)*
  - **`STOP` (30 byte, `0xE1`):** `type(1) + src(1) + sender(1) + dst(1) + hop(1) + run(4) + tx_total(4) + ack_ok(4) + rtt_avg_us(4) + rtt_min_us(4) + rtt_max_us(4) + rssi_avg(1)`
  - **`STOP_ACK` (9 byte, `0xE2`):** `type(1) + src(1) + sender(1) + dst(1) + hop(1) + run(4)`
  - **Dashboard handshake:** PC gửi chuỗi `"HELLO_DASHBOARD"` định kỳ mỗi `5s` tới `192.168.4.1:5000` để Gateway mirror các gói `DATA`/`STOP` về PC (cổng mặc định `:5001`).

---

## 4. Hướng dẫn nạp firmware nhanh (Demo 2-Hop)

1. Mở **VS Code ESP-IDF Terminal** (hoặc trong PowerShell chạy `. "C:\Espressif\tools\Microsoft.v6.1.PowerShell_profile.ps1"`).
2. Xóa biến môi trường `IDF_TARGET` nếu chuyển qua lại giữa `esp32` và `esp32c6`:
   ```powershell
   Remove-Item Env:IDF_TARGET -ErrorAction SilentlyContinue
   ```
3. **Nạp Gateway (`GW 1` — `esp32`):**
   ```powershell
   cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\gateway
   idf.py -p COM_GW flash monitor
   ```
4. **Nạp Relay (`R 1.1` — `esp32c6`):**
   *(Chỉnh `CONFIG_WSN_RELAY_INDEX=1`, `CONFIG_WSN_SAMPLE_PERIOD_MS`, `CONFIG_WSN_MAX_RETRIES` trong `idf.py menuconfig` hoặc `relay_node/sdkconfig`)*
   ```powershell
   cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\relay_node
   idf.py -p COM_RELAY flash monitor
   ```
5. **Nạp Leaf `N1 (1.1.1)` và `N2 (1.1.2)` (`esp32c6`):**
   *(Trong `sensor_node/sdkconfig` hoặc `idf.py menuconfig`: đặt `WSN_LEAF_INDEX=1` cho `N1`, nạp xong đổi `WSN_LEAF_INDEX=2` cho `N2`; đặt `WSN_TEST_TX_COUNT=50` hoặc `100`, `WSN_MAX_RETRIES=0` để đo PLR thô)*
   ```powershell
   cd D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\sensor_node
   idf.py -p COM_NODE flash monitor
   ```

---

## 5. Chạy Web Dashboard (100% Offline)

Kết nối Wi-Fi laptop vào **`WSN-GW`** (mật khẩu `wsn-sht3x-lab`), sau đó chạy bằng Python 3 (không cần cài thêm thư viện ngoài):

```powershell
# Xem trên chính laptop (http://127.0.0.1:8888)
python D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\dashboard\dashboard.py

# Mở thêm cho điện thoại cùng Wi-Fi WSN-GW (truy cập http://<IP-laptop-192.168.4.x>:8888)
python D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\dashboard\dashboard.py --http-host 0.0.0.0

# Chạy chế độ mô phỏng ở nhà không cần phần cứng (có nút test ngắt Relay T6)
python D:\Studyspace\WSN\sht3x_wifi_2hop_espidf\dashboard\dashboard.py --simulate
```

File CSV tự động lưu theo từng bài test (`T3.csv`, `T6.csv`, `T4_1node.csv`, `T5_pos1.csv`, ... kèm `*_events.csv`) trong `sht3x_wifi_2hop_espidf\dashboard\data\`.

---

## 6. Lưu ý thực tế khi triển khai & đo

- **Tắt Wi-Fi Power Save:** `gateway.c` và `relay_node.c` đã bật `esp_wifi_set_ps(WIFI_PS_NONE)` để tránh nhảy RTT `~310 ms` theo chu kỳ DTIM.
- **Nguồn cho nút lá khi chạy độc lập:** Một số cục sạc dự phòng tự ngắt khi ESP32-C6 chạy chu kỳ gửi chậm (`10s/gói`, dòng nghỉ thấp) làm nút bị reset liên tục. Nên dùng củ sạc điện thoại 5V, chế độ sạc dòng thấp (Low-current mode), hoặc giảm chu kỳ gửi xuống `2000 ms`.
- **Khoảng cách tối thiểu khi test trên bàn:** Đặt `GW` và `Relay` cách nhau tối thiểu `0,5–1 m` để tránh bão hòa tín hiệu gần ở mức phát `+20 dBm`.
- **Lỗi khóa file `build/` trên Windows:** Nếu `idf.py` báo `PermissionError`, chạy `taskkill /F /IM clangd.exe` rồi build lại.
