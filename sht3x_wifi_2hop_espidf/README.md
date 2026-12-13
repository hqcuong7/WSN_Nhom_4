# Demo 2-Hop Tree: WSN Giám sát Nhiệt độ & Độ ẩm (ESP-IDF)

Workspace này triển khai kiến trúc **Tree 2-hop** cho đề tài EE4552 (`N1, N2 → R → GW`), phục vụ các bài kiểm thử **T3 (2-hop), T4 (tải đa nút), T5 (vị trí/vật cản), T6 (mất relay/khôi phục)** và tích hợp đầu-cuối **T8**.

## Kiến trúc mạng & Quy hoạch IP

| Thư mục | Bo | Target | Vai trò & Wi-Fi | Node ID mặc định | Dải IP |
|---|---|---|---|---|---|
| `gateway` | ESP32 DOIT DevKit V1 | `esp32` | **GW** — SoftAP `WSN-GW` (Ch 6) | `0` | `192.168.4.1/24` |
| `relay_node` | ESP32-C6-WROOM-1 | `esp32c6` | **Relay `R`** — `APSTA`: STA→`WSN-GW`, AP→`WSN-RELAY-1` (Ch 6). Tự đo SHT30 (1-hop) + chuyển tiếp `N1/N2` (2-hop) | `10` | STA: `192.168.4.x`<br>AP: `192.168.5.1/24` |
| `sensor_node` | ESP32-C6-WROOM-1 | `esp32c6` | **Leaf `N1` / `N2`** — STA→`WSN-RELAY-1`, gửi UDP đến `192.168.5.1:5000` | `1` (N1) / `2` (N2) | `192.168.5.x` |

> **Tại sao tách `192.168.4.1/24` và `192.168.5.1/24`?**
> Relay chạy đồng thời `STA + SoftAP`. Nếu cả 2 giao diện cùng nằm trên subnet `192.168.4.0/24` sẽ gây xung đột bảng định tuyến trong lwIP. Tách SoftAP của Relay sang `192.168.5.1/24` giúp luồng `N1/N2 -> 192.168.5.1` và `R -> 192.168.4.1` hoàn toàn tách biệt.

## Đấu dây SHT30 (cho cả `relay_node` và `sensor_node`)

| Chân SHT30 | ESP32-C6 DevKit |
|---|---|
| `VCC` / `VDD` | `3V3` |
| `GND` / `VSS` | `GND` |
| `SDA` | `GPIO6` |
| `SCL` | `GPIO7` |

## Cơ chế chuyển tiếp, chống trùng & đo RTT 2-hop

1. `N1` (`src=1, sender=1, hop=1`) gửi gói 22 byte đến Relay (`192.168.5.1:5000`).
2. Relay kiểm tra chống trùng theo `(src_id, run, seq)` và kiểm tra `hop_count < WSN_MAX_HOPS`.
   - Nếu trùng: không forward lại lên GW, nhưng trả ACK ngay về `N1` để `N1` dừng retry.
   - Nếu mới: cập nhật `sender_id = 10`, tăng `hop_count = 2`, giữ nguyên `src_id, run, seq, timestamp_ms, sample`, rồi chuyển tiếp lên GW (`192.168.4.1:5000`).
3. GW nhận gói, lọc trùng, trả ACK cho Relay và in log `T3 GW_RX src=1 sender=10 hop=2 ...`.
4. Relay nhận ACK từ GW thì trả ACK về cho `N1`. Nhờ vậy, `rtt_us` trên log của `N1/N2` là **RTT toàn tuyến 2-hop thực tế** (`N1 → R → GW → R → N1`).

## Build, nạp & monitor

Mở `sht3x_wifi_2hop.code-workspace` trong VS Code và dùng **ESP-IDF Terminal**.

### 1. Nạp Gateway (`GW`)
```powershell
cd gateway
idf.py set-target esp32
idf.py -p COM5 flash monitor
```

### 2. Nạp Relay (`R`, mặc định ID = 10)
```powershell
cd relay_node
idf.py set-target esp32c6
idf.py -p COM6 flash monitor
```

### 3. Nạp Sensor Node `N1` (ID = 1) và `N2` (ID = 2)
```powershell
cd sensor_node
idf.py set-target esp32c6
idf.py menuconfig   # WSN 2-Hop Leaf Node Configuration -> Leaf Node ID = 1 (cho N1) hoặc 2 (cho N2)
idf.py -p COM7 flash monitor
```

### 4. Chạy Web Dashboard (Python)
1. Kết nối Wi-Fi của máy tính vào SoftAP **`WSN-GW`** của Gateway (mật khẩu `wsn-sht3x-lab`).
2. Chạy dashboard (dùng thư viện chuẩn Python 3, không cần cài thêm package):
```powershell
python dashboard/dashboard.py
```
Dashboard sẽ tự gửi `HELLO_DASHBOARD` đến Gateway `192.168.4.1:5000`, nhận bản tin mirror qua UDP port `5001` (gồm cả nút lá `hop=2` và Relay `hop=1`), hiển thị tại `http://127.0.0.1:8888` và lưu ra `dashboard/wsn_sht3x_log.csv`.

## Log mẫu minh chứng 2-hop (Test T3)

**Tại Leaf Node `N1`:**
```text
I (...) LEAF_NODE: T3 NODE_TX src=1 run=a1b2c3d4 seq=5 attempt=1 rssi_dbm=-54
I (...) LEAF_NODE: T3 NODE_ACK src=1 via=10 hop=2 run=a1b2c3d4 seq=5 attempt=1 rtt_us=18420
```

**Tại Relay `R`:**
```text
I (...) WSN_RELAY: T3 RELAY_FWD_OK src=1 sender=1->10 hop=2 run=a1b2c3d4 seq=5 gw_rtt_us=8120
I (...) WSN_RELAY: T3 RELAY_SELF_TX src=10 hop=1 run=55667788 seq=3 attempt=1 rssi_dbm=-59
I (...) WSN_RELAY: T3 RELAY_SELF_ACK src=10 hop=1 run=55667788 seq=3 attempt=1 rtt_us=7650
```

**Tại Gateway `GW`:**
```text
I (...) GATEWAY: T3 GW_RX src=1 sender=10 hop=2 run=a1b2c3d4 seq=5 ts_ms=50210 | T=26.80 C | RH=64.50 %
I (...) GATEWAY: T3 GW_RX src=10 sender=10 hop=1 run=55667788 seq=3 ts_ms=30105 | T=27.15 C | RH=62.30 %
```
