# Góp ý sửa `dashboard.py` & việc cần chuẩn bị thêm — Gửi SV3 (Bùi Hải Anh)

Bản Dashboard mới bạn viết có giao diện, bộ đếm T6 (`NODE_OFFLINE_S = 20.0`), Session Manager tách CSV (`T3`, `T6`, `T4_*`, `T5_*`) và chế độ `--simulate` **rất tốt**.  
Tuy nhiên, **phần giải mã gói tin và kết nối UDP với Gateway ESP32 hiện đang bị lệch hoàn toàn so với firmware của SV2** (`wsn_link.h` và `gateway.c`). Nếu chạy bản này ở buổi đo thực địa sẽ **không nhận được gói tin nào**.

Dưới đây là chi tiết các lỗi cần sửa trong `dashboard.py` và các việc còn thiếu để bạn hoàn thiện trước khi đo.

---

## Phần A — 4 lỗi kỹ thuật bắt buộc phải sửa trong `dashboard.py`

### 1. Thiếu gói bắt tay `HELLO_DASHBOARD` tới Gateway (`192.168.4.1:5000`)
- **Hiện trạng trong firmware (`gateway.c`):**  
  Gateway SoftAP (`WSN-GW`, IP `192.168.4.1`, cổng `5000`) **không tự broadcast** dữ liệu. Gateway chỉ mirror gói `DATA`/`STOP` về laptop **sau khi nhận được chuỗi `"HELLO_DASHBOARD"`** từ laptop gửi tới `192.168.4.1:5000`, và gửi trả về đúng IP:Port đã gửi bản tin `HELLO_DASHBOARD` đó.
- **Lỗi hiện tại ở `dashboard.py` của bạn:**  
  Chỉ gọi `sock.bind((host, port))` ngồi chờ `recvfrom(...)` mà không gửi `"HELLO_DASHBOARD"`, nên Gateway không biết địa chỉ của laptop để gửi gói về.
- **Cách sửa:**
  - Dùng mặc định cổng PC là `5001` (kèm fallback sang cổng động `0` nếu `5001` bị chiếm bởi tiến trình cũ `WinError 10048`), tránh đặt trùng số cổng `5000` của Gateway gây nhầm lẫn.
  - Mở **1 socket UDP duy nhất** dùng chung cho cả gửi `HELLO_DASHBOARD` và `recvfrom`.
  - Tạo thread hoặc timer cứ mỗi **5 giây** gửi `sock.sendto(b"HELLO_DASHBOARD", ("192.168.4.1", 5000))` (bọc `try/except OSError` để khi chạy `--simulate` ở nhà không bị crash nếu chưa kết nối Wi-Fi `WSN-GW`).

---

### 2. Sai mã định danh loại gói (`pkt_type`)
- **Firmware (`wsn_link.h`):**
  - `DATA`: `0xD1` (`209`)
  - `STOP`: `0xE1` (`225`)
- **Code của bạn đang để:**
  - `PKT_TYPE_DATA = 1`
  - `PKT_TYPE_STOP = 2`
- **Cách sửa:** Đổi thành `PKT_TYPE_DATA = 0xD1` và `PKT_TYPE_STOP = 0xE1`.

---

### 3. Sai Endianness (`<` vs `>`) và sai cấu trúc struct 27B `DATA` / 30B `STOP`
Firmware ESP-IDF đóng gói theo **Big-Endian (`>`)**, `seq` là **4 byte (`uint32`)**, dữ liệu cảm biến là **raw ADC SHT30 (`uint16`)** chứ không phải `float32`, và RTT tính theo **microgiây (`uint32`)**:

#### a) Gói `DATA` (27 bytes) — Format chuẩn: `">BBBBBIIIBHHbI"`
| Thứ tự | Trường | Kiểu | Giá trị / Cách quy đổi |
|---|---|---|---|
| 0 | `pkt_type` | `B` (1B) | `0xD1` |
| 1 | `src_id` | `B` (1B) | `0x10`=`1.1`, `0x11`=`1.1.1`, `0x12`=`1.1.2`, `0x20`=`1.2` |
| 2 | `sender_id` | `B` (1B) | ID nút vừa gửi/chuyển tiếp |
| 3 | `dst_id` | `B` (1B) | `0x00` (`1` = GW) |
| 4 | `hop_count` | `B` (1B) | `1` hoặc `2` |
| 5 | `run_id` | `I` (4B) | Mã phiên chạy (`uint32`) |
| 6 | `seq` | `I` (4B) | Số thứ tự gói (`uint32`) |
| 7 | `ts_ms` | `I` (4B) | Timestamp node (ms) |
| 8 | `payload_len` | `B` (1B) | Phải bằng `4` (`WSN_SAMPLE_SIZE`) |
| 9 | `t_raw` | `H` (2B) | `temp_c = -45.0 + 175.0 * t_raw / 65535.0` |
| 10 | `rh_raw` | `H` (2B) | `rh_pct = 100.0 * rh_raw / 65535.0` |
| 11 | `rssi_dbm` | `b` (1B) | `-128` (`WSN_RSSI_NA`) → coi là `None` |
| 12 | `prev_rtt_us` | `I` (4B) | `0` → `None` (gói `seq=1` chưa có RTT); ngược lại `prev_rtt_us / 1000.0` (ms) |

#### b) Gói `STOP` (30 bytes) — Format chuẩn: `">BBBBBIIIIIIb"`
| Thứ tự | Trường | Kiểu | Giá trị / Cách quy đổi |
|---|---|---|---|
| 0..4 | `pkt_type, src_id, sender_id, dst_id, hop_count` | `BBBBB` (5B) | `pkt_type = 0xE1` |
| 5 | `run_id` | `I` (4B) | Mã phiên chạy |
| 6 | `tx_total` | `I` (4B) | Tổng gói đã phát `M` |
| 7 | `ack_ok` | `I` (4B) | Số ACK node nhận được |
| 8 | `rtt_avg_us` | `I` (4B) | `rtt_avg_us / 1000.0` (ms) |
| 9 | `rtt_min_us` | `I` (4B) | `rtt_min_us / 1000.0` (ms) |
| 10 | `rtt_max_us` | `I` (4B) | `rtt_max_us / 1000.0` (ms) |
| 11 | `rssi_avg` | `b` (1B) | `-128` → `None` |

*(Khuyến nghị giữ thêm nhánh tương thích ngược gói 22B `">BBBBBIIIBHH"` và 13B `">BIIHH"` nếu cần test lại demo 1-hop cũ.)*

#### c) Đoạn code mẫu thay thế cho mục 2 & 3 trong file của bạn
```python
GATEWAY_IP = "192.168.4.1"
GATEWAY_LISTEN_PORT = 5000
PC_LISTEN_PORT = 5001
PING_INTERVAL_S = 5.0
WSN_DASHBOARD_HELLO = b"HELLO_DASHBOARD"

WSN_SAMPLE_SIZE = 4
WSN_RSSI_NA = -128
PKT_TYPE_DATA = 0xD1
PKT_TYPE_STOP = 0xE1

DATA_PKT_SIZE = 27
DATA_STRUCT_FMT = ">BBBBBIIIBHHbI"

STOP_PKT_SIZE = 30
STOP_STRUCT_FMT = ">BBBBBIIIIIIb"

# Khi decode DATA 27B:
(
    pkt_type, src_id, sender_id, dst_id, hop_count,
    run_id, seq, ts_ms, payload_len, t_raw, rh_raw, rssi_dbm, prev_rtt_us
) = struct.unpack(DATA_STRUCT_FMT, data)
if payload_len != WSN_SAMPLE_SIZE:
    return None
temp_c = round(-45.0 + 175.0 * t_raw / 65535.0, 2)
rh_pct = round(100.0 * rh_raw / 65535.0, 2)
rssi_val = None if rssi_dbm == WSN_RSSI_NA else int(rssi_dbm)
rtt_val = round(prev_rtt_us / 1000.0, 3) if prev_rtt_us > 0 else None
```

*(Nhớ sửa cả `simulator_loop` để đóng gói `struct.pack(...)` theo đúng 27B/30B Big-Endian ở trên, và encode `temp_c`, `rh_pct` ngược lại `t_raw`, `rh_raw` thì `--simulate` mới kiểm tra đúng đường parse thật!)*

---

### 4. Đồng bộ ngưỡng cảnh báo & `prev_rtt_ms = None`
- **`THRESHOLDS["rh_high"]`:** Bạn đang để `85.0`, bản trước của nhóm để `80.0` — thống nhất 1 con số với báo cáo (nên để `80.0` hoặc ghi rõ vào Mục 1/4 báo cáo).
- **`prev_rtt_ms` ở gói `seq = 1`:** Khi `prev_rtt_us == 0`, trả về `None` thay vì `0.0` để biểu đồ RTT không bị cắm một điểm `0 ms` xuống đáy mỗi đầu lượt đo.

---

## Phần B — Các việc còn thiếu theo phân công Tuần 10–11 (ngoài code Dashboard)

Kiểm tra bản báo cáo update 24 trang hiện tại, phần việc của SV3 còn các mục sau chưa có:

1. **Chốt Kế hoạch đo thực địa (trước khi đi đo):**
   - Ghi rõ **tên tòa nhà, tầng, phòng/hành lang** dự kiến đặt `GW (1)`, `Relay (1.1)` và **3 mốc đo của T5** (LOS ~5 m / 1 tường ~15 m / 2 tường ~25–30 m).
   - Phác thảo sơ đồ vị trí (càng rõ ràng càng dễ đưa vào Mục 5 & Mục 9 báo cáo).
2. **Chuẩn bị sẵn template Excel / script vẽ đồ thị cho buổi đo:**
   - Đồ thị **T4:** So sánh PDR (%) và RTT (ms) khi chạy `1 / 2 / 3 nút`.
   - Đồ thị **T5:** So sánh RSSI (dBm) và PDR (%) theo 3 vị trí/vật cản.
3. **Thay ảnh Dashboard ở trang 15 báo cáo:**
   - Trang 15 vẫn đang để ảnh cũ từ `12/7/2026` (chỉ có 2 đồ thị, 1 node). Sau khi sửa xong `dashboard.py` và test với `--simulate` (hoặc sau khi chạy thật T3), chụp lại ảnh mới có đủ **3 đường màu + KPI RSSI/RTT/PDR + log T6** để gửi SV1 thay thế vào báo cáo.
