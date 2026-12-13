# Demo 1-Hop: Đo nhiệt độ và độ ẩm WSN với ESP-IDF

Workspace này là phiên bản **1-hop (Star đối chứng / Test T2)** cho đề tài EE4552. Các nút cảm biến ESP32-C6 đọc SHT30 qua I²C, đóng gói bản tin đầy đủ header (`src_id`, `sender_id`, `dest_id`, `hop_count`, `run`, `seq`, `timestamp_ms`) và gửi trực tiếp qua Wi-Fi/UDP đến Gateway ESP32 DOIT DevKit V1. Gateway kiểm tra trùng lặp, trả ACK và in log qua UART (115200 baud).

| Firmware | Bo | Target ESP-IDF | Vai trò |
|---|---|---|---|
| `sensor_node` | ESP32-C6-WROOM-1 | `esp32c6` | Đọc SHT30, kết nối SoftAP Gateway (`WSN-SHT3X`), gửi UDP 1-hop, retry khi timeout ACK, đo RTT/RSSI |
| `gateway` | ESP32 DOIT DevKit V1 | `esp32` | Phát SoftAP `WSN-SHT3X` (`192.168.4.1`), nhận UDP cổng `5000`, lọc trùng, trả ACK, xuất log UART |

## Đấu dây SHT30 (ESP32-C6)

| Chân module SHT30 | Nối vào ESP32-C6 DevKit |
|---|---|
| `VCC` / `VDD` | `3V3` |
| `GND` / `VSS` | `GND` |
| `SDA` | `GPIO6` |
| `SCL` | `GPIO7` |
| `ADDR` (nếu có) | `GND` (`0x44`), firmware tự dò `0x44` và `0x45` |

## Định dạng bản tin UDP (22 byte DATA / 13 byte ACK)

Định nghĩa tại `common/wsn_link/wsn_link.h`:
- **DATA (22 byte):** `type (1B=0xD1)` | `src_id (1B)` | `sender_id (1B)` | `dest_id (1B=0)` | `hop_count (1B=1)` | `run (4B)` | `seq (4B)` | `timestamp_ms (4B)` | `payload_len (1B=4)` | `T_RAW (2B)` | `RH_RAW (2B)`
- **ACK (13 byte):** `type (1B=0xA1)` | `src_id (1B)` | `sender_id (1B)` | `dest_id (1B)` | `hop_count (1B)` | `run (4B)` | `seq (4B)`

## Cấu hình & Nạp firmware

Mở `sht3x_wifi.code-workspace` trong VS Code và dùng **ESP-IDF Terminal**.

### 1. Gateway (ESP32 DOIT DevKit V1)
```powershell
cd gateway
idf.py set-target esp32
idf.py -p COM5 flash monitor
```

### 2. Sensor Node (ESP32-C6)
Nếu nạp nhiều nút để test Star đối chứng, đặt `Node ID` khác nhau (`1`, `2`, `3`) trong `menuconfig`:
```powershell
cd sensor_node
idf.py set-target esp32c6
idf.py menuconfig   # WSN 1-Hop Node Configuration -> Node ID / Sample period / Max retries
idf.py -p COM6 flash monitor
```

### 3. Chạy Web Dashboard (Python)
1. Kết nối Wi-Fi của máy tính vào SoftAP **`WSN-SHT3X`** (mật khẩu `wsn-sht3x-lab`).
2. Chạy dashboard (dùng hoàn toàn thư viện chuẩn Python 3, không cần cài thêm package):
```powershell
python dashboard/dashboard.py
```
Dashboard sẽ tự gửi gói `HELLO_DASHBOARD` đến Gateway `192.168.4.1:5000`, nhận bản tin mirror qua UDP port `5001`, hiển thị biểu đồ thời gian thực tại `http://127.0.0.1:8888` và lưu tự động ra `dashboard/wsn_sht3x_log.csv`.

## Log mẫu

**Gateway:**
```text
I (...) GATEWAY: SoftAP WSN-SHT3X (1-hop) | ch=6 | IP=192.168.4.1 | UDP port=5000
I (...) GATEWAY: T2 RX src=1 sender=1 hop=1 run=f9d980dd seq=1 ts_ms=10520 | T=26.45 C | RH=68.12 %
```

**Sensor Node:**
```text
I (...) SHT3X_NODE: T2 TX src=1 hop=1 run=f9d980dd seq=1 attempt=1 rssi_dbm=-58
I (...) SHT3X_NODE: T2 ACK src=1 hop=1 run=f9d980dd seq=1 attempt=1 rtt_us=7420
```
