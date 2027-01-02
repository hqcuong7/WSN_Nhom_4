# HANDOFF — Dự án WSN Đa chặng Tree 2-Hop (EE4552 — Nhóm 04)

- **Cập nhật lần cuối** 02/01/2027 (GMT+7)
- **Đề tài:** Thiết kế và đánh giá mạng cảm biến không dây đa chặng dạng cây (Wi-Fi 2,4 GHz Tree 2-hop) giám sát nhiệt độ & độ ẩm trong tòa nhà — Lớp 173686, GVHD: PGS. TS. Lê Minh Thùy.
- **Thành viên:**
  - **SV1 — Nguyễn Bá Tú (`20232349`):** Cảm biến, phần cứng, năng lượng, tổng hợp báo cáo lý thuyết (30%).
  - **SV2 — Hà Quốc Cường (`20231952`):** RF, topology, relay, firmware ESP-IDF (40%).
  - **SV3 — Bùi Hải Anh (`20231894`):** Gateway, dashboard, test plan thực địa, xử lý số liệu & video (30%).
- **Báo cáo Google Docs (live, 36 trang):** `Template_Bao_cao_EE4552_WSN_Nhiet_do_Tree_Mesh_Cap_nhat`
  - URL: https://docs.google.com/document/d/1OrLc5C4Ci8krVk5yZ9kjj37jJohVnfgHxc2iGQUlCjc/edit?tab=t.0
  - Doc ID: `1OrLc5C4Ci8krVk5yZ9kjj37jJohVnfgHxc2iGQUlCjc`


## Kết quả thực địa ngày 02/01/2027

Ưu tiên [hướng dẫn đọc số liệu](../Test_Result/README.md) khi làm báo cáo. Các mục thiếu trong checklist bên dưới phản ánh tình trạng bản báo cáo lúc rà soát. Dữ liệu đo đã có trong Test_Result, chưa xác nhận đã đưa vào Google Docs.

- T4 dùng T2 cho 1 nguồn, T3 cho 2 nguồn, T4_3node cho 3 nguồn. Relay tự phát DATA tính là một nguồn. PDR theo STOP lần lượt có 64% và 88% cho 1 và 3 nguồn. Hai nguồn ghi nhận 157 gói, chưa có STOP để chốt mẫu số.
- T5 dùng lại T8. Đối chiếu video hoặc nhật ký vị trí relay với ba khoảng trong README trước khi gán phòng, khoảng cách và vật cản. Chưa đủ căn cứ kết luận nguyên nhân mất gói.
- Khi làm báo cáo, thay số T5 cũ bằng số đo có nguồn, bổ sung sơ đồ vị trí và đồ thị RSSI theo thời gian. Không cộng các bản CSV xuất lặp. T8 vẫn cần minh chứng dashboard và video tích hợp.
- Dữ liệu T1 nằm ở T1/data. Chưa thấy bộ T6, T7 riêng trong Test_Result. Không dùng dữ liệu mẫu của dashboard thay phiên đo.

---

## 0. Toàn bộ quá trình đã thực hiện (Timeline)

1. **Thiết lập 1-hop & 2-hop cơ bản:**
   - Hoàn thiện demo 1-hop (`sht3x_wifi_espidf`) và tạo workspace 2-hop (`sht3x_wifi_2hop_espidf`).
   - Tích hợp `dashboard.py` vào cả 2 workspace; fix lỗi đăng ký lặp Dashboard (`HELLO_DASHBOARD`) và lỗi socket `WinError 10048`.
   - Áp dụng địa chỉ phân cấp 1 byte (`4+4 bit`): `1` (`0x00`), `1.1` (`0x10`), `1.1.1` (`0x11`), `1.1.2` (`0x12`), `1.2` (`0x20`).
   - Cập nhật kịch bản thực nghiệm T2 theo gợi ý của cô (`M` gói TX, gói `STOP`, PLR, RSSI, RTT).
   - Xử lý lỗi môi trường build ESP-IDF v6.1 (`idf.py` mở nhầm bằng Node.js, lệch `IDF_TARGET` giữa `esp32`/`esp32c6`, `clangd.exe` khóa `build/`).
2. **Rà soát góp ý, phân công & review SV3:**
   - Đối chiếu báo cáo với góp ý của giảng viên (thông số datasheet/ref, tiêu chí có trọng số, private network, link budget, mục tiêu mạng).
   - Xuất phân công Tuần 10–11 (`Phan_cong_tuan_10_11.md`) và review bản `dashboard.py` độc lập của SV3 (phát hiện sai `pkt_type`, thiếu `HELLO_DASHBOARD`, sai Little-Endian) → xuất `Gop_y_Dashboard_SV3.md`.
   - Giải đáp phần cứng nguồn (ESP32-C6 + SHT30 + pin 18650 + LDO/Boost) và công suất phát TX mặc định/max.
3. **Nâng cấp Dashboard, sửa firmware 2-hop & test thực tế (14/12):**
   - Gộp UX của SV3 (4 đồ thị HTML5 Canvas offline, `NODE_OFFLINE_S = 20.0s`, Session Manager + `*_events.csv`, T6 detect/recover, `--simulate`) với giao thức thật Big-Endian `27B`/`30B` vào `sht3x_wifi_2hop_espidf/dashboard/dashboard.py`.
   - Test thực tế 4 bo trên bàn: `Relay 1.1` và `Leaf N2 1.1.2` đạt **PDR thực tế 100%** (`24/24` gói), RTT 1-hop `4–9 ms`, 2-hop `6.6–14 ms`.
   - Tìm ra đủ 3 nguyên nhân kết quả xấu lúc đầu: `N1` reset do powerbank auto-shutoff; RTT nhảy `~310–410 ms` do `WIFI_PS_MIN_MODEM`; PDR ảo thấp do bug `denom_m()`.
   - Sửa code: thêm `esp_wifi_set_ps(WIFI_PS_NONE)` (`gateway.c`, `relay_node.c`), SSID động `WSN-RELAY-<X>` (`relay_node.c`, `sensor_node.c`), sửa `denom_m()` và hướng dẫn xem Dashboard trên điện thoại (`--http-host 0.0.0.0`).
   - Tạo `D:\Studyspace\WSN\GEMINI.md` (quy tắc lưu file phụ trợ vào `Note\`) và `D:\Studyspace\WSN\README.md`.
4. **Sơ đồ Tree 1 GW + 3 Nodes & cập nhật T8 (21/12):**
   - Vẽ `wsn-tree-scenario-a.html`, `wsn-tree-scenario-b.html`, và sơ đồ cuối **1 GW + 3 Nodes** (`wsn-tree-3nodes.html` & `.svg`, bỏ 2 dòng chú thích dưới cùng).
   - Giải thích công thức `Prev RTT`, cơ chế phát hiện lỗi/OFFLINE (polling + event), và `relay_dedup`/forwarding.
   - Thêm preset **`T8`** vào `dashboard.py` (chỉ bản 2-hop) và hướng dẫn kill `python.exe` cũ + `Ctrl+F5`.
5. **Báo cáo Google Docs, Slide & chuẩn bị bảo vệ (28/12):**
   - Soạn nội dung Mục **`4.2`** (`4.2.1` Bảo mật 2 lớp, `4.2.2` Forwarding & chống vòng lặp, `4.2.3` Dedup 2 tầng) đã được chèn vào tr. 25–26.
   - Chuẩn hóa **10 heading** trên Google Docs live (`Heading 3`: `3.1–3.5`, `4.1`, `4.2`; `Heading 4`: `4.2.1–4.2.3`, `Times New Roman 10.5 pt`, đen, in đậm) để hiện đầy đủ trên Document Outline.
   - Rà soát toàn diện **36 trang** Google Docs và **29 slide** `D:\Downloads\WSN.pptx` (liệt kê đủ ở Mục 4 & 5 bên dưới).
   - Viết & sửa lỗi `"p:extLst"` cho script [insert_forwarding_dedup_slide.py](file:///D:/Studyspace/WSN/Note/insert_forwarding_dedup_slide.py) để chèn Slide 22 Forwarding & Dedup theo đúng template Slide 20 vào `D:\Downloads\WSN_updated.pptx`.
   - Chuẩn bị câu trả lời phản biện bảo vệ: WPA2-PSK vs địa chỉ phân cấp `1.x.y`, các câu hỏi phản biện nếu chỉ dùng WPA2-PSK, và bản chất Dedup 2 tầng (hop-by-hop + end-to-end).
6. **LED báo gửi, dự án Test T1 (3× SHT30) & chuẩn hóa `M = 100` (30/12–02/01/2027):**
   - Lập khung chuẩn 10 mục cho 8 kịch bản Test Plan (`T1–T8`).
   - Thêm module nháy **LED RGB onboard (WS2812 trên `GPIO8`)** dùng trực tiếp `esp_driver_rmt` (`wsn_led.h/.c`, không cần component ngoài) cho cả **2-hop** (`sensor_node`, `relay_node`) và **1-hop** (`sensor_node`): nháy `120 ms` sau khi gửi xong (không ảnh hưởng RTT) — Leaf nháy **xanh lá** (ACK OK) / **đỏ** (lỗi/mất Wi-Fi), Relay nháy **xanh dương** (self-ACK OK) / **đỏ** (lỗi/mất Wi-Fi).
   - Tạo dự án độc lập **Test T1** tại `D:\Studyspace\WSN\T1\` (không Wi-Fi, 1× ESP32-C6 đọc đồng thời 3× SHT30 trên 3 cặp GPIO `6/7`, `4/5`, `2/3`, `M = 100` mẫu, xuất UART `T1_CSV,...` + LED báo trạng thái) và script `logger\t1_serial_logger.py` xuất CSV, bảng báo cáo Markdown (`Điều kiện đo`, `Độ lặp lại`, `Sai số đối chiếu Consensus Mean / --ref-temp`, `Pearson r`, `Bảng mẫu 10 mốc`) và 2 ảnh biểu đồ (`.png` / `.svg`).
   - Đồng bộ **`M = 100` bản tin** cho toàn bộ các test case: T1 (`CONFIG_T1_SAMPLE_COUNT=100`), 1-hop (`100`), 2-hop Leaf (`100`), 2-hop Relay (`CONFIG_WSN_TEST_TX_COUNT=100` — gửi `STOP` sau 100 gói cảm biến của Relay trong khi `relay_forward_task` vẫn chạy nền liên tục), và Dashboard 2-hop (`DEFAULT_EXPECTED_M = 100`, `mInput = 100`).
   - Chốt nguyên tắc calib sau T1: **không calib tuyệt đối** khi thiếu thiết bị tham chiếu chuẩn (SHT30 đã hiệu chuẩn nhà máy); giữ raw nếu `Max |ΔT| ≤ 0,5 °C`, chỉ cân nhắc bù lệch tương đối (*relative offset alignment*) nếu 1 cảm biến lệch hằng số rõ rệt so với 2 cảm biến còn lại.
   - **Fix lỗi LED RMT `flush timeout` & kiểm tra phần cứng T1 (02/01/2027):**
     - Đã sửa `rmt_tx_wait_all_done(s_led_chan, pdMS_TO_TICKS(50))` → `rmt_tx_wait_all_done(s_led_chan, 50)` trên cả **4 file `wsn_led.c`** (`T1`, `2-hop sensor_node`, `2-hop relay_node`, `1-hop sensor_node`) để hết hẳn lỗi `E (...) rmt: rmt_tx_wait_all_done(588): flush timeout`.
     - Đã xác nhận `GPIO 4, 5, 6, 7, 10, 11` trên ESP32-C6 DevKitC-1 đều an toàn cho I²C (không đụng Flash/USB/UART/LED).
     - Test thực tế T1: `S1 (GPIO6/7)` và `S2 (GPIO4/5)` đọc ổn định (`~23,6–24,2 °C`, `~60% RH`); `S3 (GPIO10/11)` báo `probe device timeout` (nghi lỗi nguồn `3V3` / ngắt đôi rail breadboard 830 lỗ / dây nối S3 — đang kiểm tra phần cứng).

7. **Báo cáo Word và đồng bộ Dashboard (02/01/2027)**
   - Bản Word cục bộ `Note/Báo Cáo Nhóm 4 WSN.docx` đã bổ sung T1 (100/100 lượt hợp lệ, max |ΔT| so với trung bình ba đầu đo 0,14 °C, chưa xác minh độ chính xác tuyệt đối), ảnh setup và hai ảnh prototype. Mục 4 bên dưới mô tả lần rà soát Google Docs cũ, chưa xác nhận đồng bộ từ Word.
   - Đã cập nhật giao diện 2-hop, sau đó đồng bộ sang 1-hop. Khi đo thực địa cần ghi rõ phiên bản firmware, chu kỳ gửi và max_retries.
8. **Tích hợp firmware T6 (Tự định tuyến Failover/Failback) & T7 (Deep Sleep + RTC RAM) + Playbook bàn giao (02/01/2027):**
   - `relay_node`: thêm cờ Kconfig `CONFIG_WSN_RELAY_ALLOW_FAILOVER` (mặc định `n`; bật `y` cho T6 để Relay `1.2` forward Leaf `1.1.1` giữ nguyên `src_id = 1.1.1` và in log `T6 RELAY_FWD_FAILOVER`).
   - `sensor_node`: thêm cờ `CONFIG_WSN_AUTO_FAILOVER` (quét Ch 6 ưu tiên `WSN-RELAY-1` → `WSN-RELAY-*` mạnh nhất → `WSN-GW` 1-hop, kèm failback tự động mỗi `3` gói) và cờ `CONFIG_WSN_ENABLE_DEEP_SLEEP` (lưu `run/seq/count_tx/stats` vào `RTC_DATA_ATTR`, tắt LED, `esp_wifi_stop()` + `esp_deep_sleep()`).
   - Tạo sẵn 3 file preset (`relay_node/sdkconfig.defaults.t6`, `sensor_node/sdkconfig.defaults.t6`, `sensor_node/sdkconfig.defaults.t7`) và tài liệu bàn giao chi tiết cho thành viên & AI Agent tại `D:\Studyspace\WSN\Note\Huong_dan_T6_T7.md`.

---

## 1. Cấu trúc thư mục & file chính

| Đường dẫn | Nội dung |
|---|---|
| `D:\Studyspace\WSN\sht3x_wifi_espidf` | Workspace **1-hop (Star đối chứng / T2)** — đã hoàn thiện & có LED báo gửi (`GPIO8`) |
| `D:\Studyspace\WSN\sht3x_wifi_2hop_espidf` | Workspace **2-hop Tree (T3–T8)** — workspace chính đang dùng (có LED `GPIO8` + `M = 100` cho cả Leaf & Relay) |
| `D:\Studyspace\WSN\T1` | Workspace **Test T1** (không Wi-Fi): 1× ESP32-C6 đọc 3× SHT30 (`GPIO 6/7, 4/5, 2/3`), 100 mẫu + `logger\t1_serial_logger.py` xuất CSV, bảng báo cáo & ảnh biểu đồ |
| `D:\Studyspace\WSN\README.md` | Tổng quan dự án, đấu dây, giao thức 27B/30B, lệnh nạp & chạy Dashboard |
| `D:\Studyspace\WSN\GEMINI.md` | Quy tắc: mọi file ghi chú/nhận xét phụ trợ phải lưu vào `D:\Studyspace\WSN\Note\` |
| `D:\Studyspace\WSN\diagrams\wsn-tree-scenario-a.html` | Sơ đồ Tree Kịch bản A: `1 (GW) ← 1.1 (Relay) ← {1.1.1, 1.1.2}` |
| `D:\Studyspace\WSN\diagrams\wsn-tree-scenario-b.html` | Sơ đồ Tree Kịch bản B: `1 (GW) ← {1.1 ← 1.1.1, 1.2}` |
| `D:\Studyspace\WSN\diagrams\wsn-tree-3nodes.html` & `.svg` | Sơ đồ cuối **1 GW + 3 Nodes** (`1020×492`, đã bỏ 2 dòng chú thích dưới cùng; chưa xuất `.png`) |
| `D:\Studyspace\WSN\Note\handoff.md` | File bàn giao hiện tại |
| `D:\Studyspace\WSN\Note\Huong_dan_T6_T7.md` | Tài liệu hướng dẫn chi tiết (lệnh nạp, quy trình đo, văn bản mẫu báo cáo/slide) cho thành viên & AI Agent làm T6 (tự định tuyến) và T7 (Deep Sleep) |
| `D:\Studyspace\WSN\Note\insert_forwarding_dedup_slide.py` | Script `python-pptx` chèn Slide 22 (Forwarding & Dedup) theo template Slide 20 vào `D:\Downloads\WSN_updated.pptx` (đã fix lỗi `"p:extLst"`) |
| `D:\Studyspace\WSN\Phan_cong_tuan_10_11.md` | Phân công Tuần 10–11 *(chưa di chuyển vào `Note\`)* |
| `D:\Studyspace\WSN\Gop_y_Dashboard_SV3.md` | Góp ý giao thức Dashboard SV3 *(chưa di chuyển vào `Note\`)* |
| `D:\Downloads\WSN.pptx` | Bộ slide thuyết trình hiện tại (**29 slide**) |

---

## 2. Trạng thái Firmware (`sht3x_wifi_2hop_espidf`)

### Giao thức & Địa chỉ (`common/wsn_link/wsn_link.h`)
- **Endianness:** **Big-Endian (`>`)** cho toàn bộ trường nhiều byte.
- **4 loại bản tin:**
  - `DATA` (`27B`, `0xD1`): `>BBBBBIIIBHHbI` (`type, src, sender, dest, hop, run, seq, ts_ms, payload_len=4, t_raw, rh_raw, rssi_dbm, prev_rtt_us`).
  - `ACK` (`13B`, `0xA1`): `type, src, sender, dest, hop, run, seq`.
  - `STOP` (`30B`, `0xE1`): `>BBBBBIIIIIIb` (`type, src, sender, dest, hop, run, tx_total, ack_ok, rtt_avg_us, rtt_min_us, rtt_max_us, rssi_avg`).
  - `STOP_ACK` (`9B`, `0xE2`): `type, src, sender, dest, hop, run`.
- **Địa chỉ logic phân cấp (1 byte = 4+4 bit):** `0x00` → `1` (GW), `0x10` → `1.1` (Relay 1), `0x11` → `1.1.1` (Leaf 1), `0x12` → `1.1.2` (Leaf 2), `0x20` → `1.2` (Relay 2).
- **Mạng & Bảo mật 2 lớp:**
  - Lớp 1 (L2): WPA2-PSK (`WSN-GW` `192.168.4.1/24`, `WSN-RELAY-<X>` `192.168.5.1/24`, Channel `6`, UDP `:5000`, `WSN_MAX_NODES = 5`).
  - Lớp 2 (L3/L7): Lọc nhánh `wsn_addr_is_child_of_relay(src_id, RELAY_ID)` + `WSN_MAX_HOPS = 3`.
- **Chống trùng lặp (Dedup — FR-03):** **Kết hợp 2 tầng**:
  - *Hop-by-hop tại Relay (`1.1`):* `relay_dedup` (`8 slot`), trùng `(src_id, run, seq)` → không forward lại lên GW nhưng vẫn tự trả `dup_ack 13B` cho Leaf.
  - *End-to-end tại Gateway (`1`):* Kiểm tra trùng theo `(src_id, run, seq)` trước khi log UART & mirror UDP về Dashboard.
- **Đấu dây SHT30 (Relay & Leaf ESP32-C6):** `VCC→3V3`, `GND→GND`, `SDA→GPIO6`, `SCL→GPIO7`.

### Thay đổi firmware đã sửa (cần build/nạp lại lên các bo)
1. `gateway/main/gateway.c` & `relay_node/main/relay_node.c`: Đã thêm `esp_wifi_set_ps(WIFI_PS_NONE)` sau `esp_wifi_start()` để loại bỏ cú nhảy RTT `~310–410 ms`.
2. `relay_node/main/relay_node.c` & `sensor_node/main/sensor_node.c`: SSID động `WSN-RELAY-<X>` theo `CONFIG_WSN_RELAY_INDEX` / `CONFIG_WSN_PARENT_RELAY_INDEX`.
3. `sensor_node` (1-hop & 2-hop) + `relay_node` (2-hop) + `T1`: Đã thêm `wsn_led.h/.c` (`esp_driver_rmt`, WS2812 `GPIO8`) nháy LED mỗi lần gửi bản tin (`120 ms` sau khi nhận ACK/timeout) và đã fix lỗi `rmt_tx_wait_all_done` (`50` ms thay vì `pdMS_TO_TICKS(50)`).
4. `relay_node` (2-hop): Đã thêm `CONFIG_WSN_TEST_TX_COUNT = 100` để Relay tự gửi đủ `100` gói rồi gửi `STOP` tổng kết (trong khi `relay_forward_task` vẫn chạy nền liên tục để chuyển tiếp gói của Leaf).
5. *Lưu ý:* Chưa sửa logic forwarding/dedup; khi đo PLR thô đảm bảo `CONFIG_WSN_MAX_RETRIES=0` trong `sdkconfig`.

---

## 3. Dashboard 1-hop và 2-hop

| Bản | File chạy từ thư mục WSN | Wi-Fi | Phiên và nút |
|---|---|---|---|
| Star 1-hop | `python sht3x_wifi_espidf/dashboard/dashboard.py` | WSN-SHT3X | T2 mặc định, T2_1node/2node/3node, T5_pos1/2/3_1hop. Nút 1.1, 1.2, 1.3 gửi trực tiếp, src = sender, hop = 1. |
| Tree 2-hop | `python sht3x_wifi_2hop_espidf/dashboard/dashboard.py` | WSN-GW | T3 mặc định, giữ T4, T5, T6, T3_kbB và T8. Relay 1.1, Leaf 1.1.1 và 1.1.2. |

- Hai bản chạy độc lập, mặc định dùng cùng cổng web 8888 và UDP 5001. Dừng bản đang chạy bằng Ctrl+C trước khi đổi bản, mở http://127.0.0.1:8888 và Ctrl+F5. Dùng `--http-host 0.0.0.0` để xem từ điện thoại cùng mạng. Bản 1-hop tự mở trình duyệt, có thể tắt bằng `--no-browser`.
- Gateway nhận HELLO_DASHBOARD mỗi 5 s tại 192.168.4.1:5000. DATA 27 B, STOP 30 B, Big-Endian. Dashboard hỗ trợ cả DATA 22 B và 13 B cũ.
- M mặc định 100. Màn hình chính hiển thị nhiệt độ, độ ẩm, cảnh báo RSSI < −80 dBm, OFFLINE sau 20 s và sự kiện khôi phục. Mở **Thông số mạng** để xem RX/M, gói trùng, PDR, PLR, RSSI, RTT và biểu đồ.
- Mỗi bản lưu riêng trong `dashboard/data/` của chính workspace đó: `<phiên>.csv`, `<phiên>_events.csv`, `<phiên>.log`. Bản 1-hop không còn ghi vào wsn_sht3x_log.csv/.log ở thư mục cũ. File cũ vẫn giữ nguyên. Khởi động nối tiếp file đã có. **Bắt đầu phiên mới** sẽ ghi đè khi trùng tên sau xác nhận. Đặt tên riêng trước mỗi lần đo.
- `--simulate` của 1-hop dùng SIM_T2 mặc định và chỉ ngắt nút 1.1 khi bấm nút mô phỏng. Với 2-hop dùng `--simulate --session SIM_T6` để tách dữ liệu và thử ngắt Relay.
- Đã kiểm thử tách biệt bằng gói giả, socket giả và JS với DOM giả. Kiểm tra 100 DATA duy nhất + 1 trùng, OFFLINE, STOP, PDR 100%, log tổng kết và ba nút Star gửi trực tiếp. Chưa chạy server thật, trình duyệt thật hay thử với bo. Không tự khởi chạy Dashboard.
- Sao lưu trước chỉnh sửa trong `Note/dashboard_1hop_before_sync.py` và `Note/dashboard_before_ui.py` (2-hop). Hai README con có nội dung cũ, ưu tiên firmware và thông tin trên.

---

## 4. Trạng thái Báo cáo Google Docs (36 trang — đã rà soát ngày 28/12/2026)

### Đã hoàn thành
- Phần 1 Mục 1, 2, 5; Phần 2 Mục 1 (`FR-01..05`, `NFR-01..05`), Mục 2 & 2.1 (so sánh Wi-Fi/Zigbee, 4 MCU, **Link Budget 2,4 GHz** 1-hop vs 2-hop).
- Phần 2 Mục 3 (`3.1–3.5`: 4 cấu trúc bản tin `27B/13B/30B/9B`, luồng 4 pha + sequence diagram, ngân sách năng lượng Boost 5 V + LDO).
- Phần 2 Mục `4.1` (BOM tổng `974.000 VNĐ`) và Mục **`4.2`** (`4.2.1–4.2.3`: bảo mật 2 lớp, forwarding/chống vòng lặp, dedup).
- **Đã chuẩn hóa Heading trên Google Docs Outline:** `Heading 3` (`3.1–3.5`, `4.1`, `4.2`) và `Heading 4` (`4.2.1–4.2.3`), định dạng `Times New Roman 10.5 pt`, đen, in đậm.

### Việc còn thiếu / lỗi cần sửa trên Docs
- [ ] **Phần 1 Mục 3–4 (tr. 4–5):** Tuần 10–13 còn `[…]`, tuần 7–8 còn ghi nháp.
- [ ] **Phần 2 Mục 5 (tr. 26–27):** Mới chỉ có T2 (1-hop); **thiếu T1, T3, T4, T5, T6, T7, T8**, biểu đồ, ảnh minh chứng và thảo luận đánh đổi.
- [ ] **Phần 2 Mục 6 (tr. 27–28):** Thiếu ảnh prototype, link video demo, tổng kết chi phí, giới hạn & cải tiến.
- [ ] **Phần 2 Mục 10 (tr. 33–34):** Thiếu phiếu **T1, T2, T7**; T5 mới ghi `49/50` gói (< `≥ 100`) và `Rtt = 7.8ms` trùng T2; bảng tổng hợp cuối tr. 34 gần như `[…]`.
- [ ] **Phần 3 (tr. 35–36):** Trống 100% (`[…]`), 7 ô checklist chưa tích.
- [ ] **Đồng nhất kỹ thuật:**
  - Mạch nguồn: R3 ghi `MCP1700 3,3 V`; Mục 2.2 ghi nhầm `"3V3 của bo ESP32"`; Mục 3.5/BOM/7/8 dùng **Boost 5 V + LDO trên ESP32-C6**.
  - Chu kỳ gửi: R4/R6/Bảng 3.5b tính `60 s`, nhưng đo thực tế toàn chạy `10 s`.
  - Sơ đồ tr. 16: Sửa `UDP + UART` / `HOP 0: UART` → Wi-Fi UDP `:5001` (UART chỉ debug); sửa subnet trùng `192.168.5.1/24` trên các hộp Relay.
  - Mục 7 (tr. 28): Sửa lỗi copy-paste ở hàng **Năng lượng** (đang dán lý do của *Dữ liệu / chu kỳ gửi*).
  - BOM (tr. 24–25): Thiếu cột *Nơi mua* & *Đơn giá*; cộng cả `90.000 VNĐ` ESP32 DevKit V1 (SL mua = 0) vào `974.000 VNĐ`; mua 3 pin nhưng 4 mạch sạc Boost.
  - Bổ sung giá trị `max_retries`; thống nhất tên bo (`ESP32 DevKit V1`), nút `1.2` ở R8, và khoảng cách Link Budget vs đo thực tế.
- [ ] **Cấu trúc & trình bày:** Chuyển Mục 7–8 lên trước Mục 5–6; bỏ lặp `4.2.1` ở cuối Mục 8; xóa placeholder `[…]` và text template; sửa Heading lỗi (`2.2` thiếu Heading, tên bảng tr. 7–11 & dòng trống tr. 33–34 bị gán Heading); chuyển `Tài liệu tham khảo` `[1]–[3]` về cuối + bổ sung nguồn `ITU-R P.1238`, `DHT11`, `SHT30`, mạch Boost/LDO; đánh số/caption bảng & hình.

---

## 5. Trạng thái Slide `D:\Downloads\WSN.pptx` (29 slide — rà soát ngày 28/12/2026)

### Đã chuẩn bị
- Script [insert_forwarding_dedup_slide.py](file:///D:/Studyspace/WSN/Note/insert_forwarding_dedup_slide.py) đã fix lỗi `qn("p:extLst")` → `"p:extLst"`. Chạy bằng Python 3.14 (`python-pptx` đã cài sẵn ở đây):
  ```powershell
  & "C:\Users\Admin\AppData\Local\Programs\Python\Python314\python.exe" "D:\Studyspace\WSN\Note\insert_forwarding_dedup_slide.py"
  ```
  *(Xuất ra `D:\Downloads\WSN_updated.pptx`, chèn Slide 22 Forwarding & Dedup theo template Slide 20 và đổi tiêu đề Slide 22 cũ → Slide 23 `T6 / FR-05`.)*

### Lỗi còn tồn tại cần sửa trên PPTX
- [ ] Xóa **Slide 1–2** trống.
- [ ] **Slide 3 (Bìa):** Thêm `"độ ẩm"` vào tên đề tài; sửa `TS. Lê Minh Thùy` → `PGS. TS. Lê Minh Thùy`.
- [ ] **Slide 5 (Mục lục):** Sửa lỗi copy-paste ở dòng `Thí nghiệm` và cập nhật lại toàn bộ số trang cho khớp 29/30 slide.
- [ ] Phân biệt tiêu đề các cặp slide trùng tên: `9–10`, `14–15`, `18–20`, `25–26`.
- [ ] **Slide 11:** Bổ sung dòng `NFR-05` (chi phí BOM).
- [ ] **Slide 24:** Kiểm tra lại 2 bảng đè nhau ở dòng `Deep Sleep` / `t_awake /`.
- [ ] **Slide 25 (BOM):** Đồng bộ sửa lỗi tổng `974.000 VNĐ` và số lượng 3 pin / 4 Boost.
- [ ] **Slide 26:** Bổ sung `T8` (hiện chỉ ghi `T3–T6`), sửa link GitHub gãy dòng.
- [ ] **Slide 27:** Sửa `PHẦN 04 · NĂNG LƯỢNG & CHI PHÍ TRIỂN KHAI` → **`PHẦN 05 · THÍ NGHIỆM`**.
- [ ] **Slide 28 (`TEST PLAN`):** Xóa chữ nháp (`"Chưa xong"`, `"Chưa đo"`, `"Tổng hợp [...]"`, `"Số sơ bộ"`).
- [ ] **Sau Slide 29:** Bổ sung slide **Kết quả thực nghiệm T2–T8** (bảng + biểu đồ), ảnh prototype/Dashboard, **Kết luận & Đánh giá**, và **Cảm ơn / Q&A**.
- [ ] Nhúng font (Embed fonts) hoặc xuất kèm PDF để tránh lỗi tách dấu tiếng Việt khi chiếu máy khác.

---

## 6. Ghi chú bảo vệ (Q&A ngắn)
- **Vì sao cần địa chỉ `1.x.y` dù đã có WPA2-PSK?** WPA2 chỉ bảo vệ lớp Wi-Fi (ai có mật khẩu đều vào được, kể cả máy xem Dashboard); `src_id` phân cấp cần để: định danh cố định (không phụ thuộc DHCP), làm khoá dedup `(src_id, run_id, seq)`, và ép cứng cấu trúc cây (`wsn_addr_is_child_of_relay`).
- **Dedup là hop-by-hop hay end-to-end?** **Kết hợp 2 tầng**: hop-by-hop tại Relay (`relay_dedup`, 8 slot, trả `dup_ack 13B`) + end-to-end tại Gateway (chống đếm trùng PDR/log).

---

## 7. Kế hoạch nâng cấp Leaf sau đo thực địa

**Phạm vi đã chốt: sau nâng cấp chỉ đo lại T6 và T7 với cả tự chọn Relay và Deep Sleep trên Leaf.** Giữ kết quả T1–T5 và T8 theo cấu hình đã đo. Không yêu cầu đo lại các bài này hoặc dùng kết quả cũ để kết luận hiệu năng của bản nâng cấp.

**Trạng thái: đề xuất thiết kế, cần kiểm chứng trên bo.** Giữ cấu hình cây tĩnh làm mốc đối chứng. Lưu phiên bản mã, sdkconfig từng bo, vị trí, chu kỳ, M, số lần thử lại cùng CSV và log. Có thể đo T2 bằng GW + Relay tự gửi (src = sender, hop = 1), tắt Leaf, nhập tên phiên T2 trên Dashboard 2-hop trước khi bật Relay. Ghi rõ Relay vẫn chạy AP+STA. Không dùng dòng tiêu thụ của Relay để suy ra dòng của Leaf.

### 7.1. Chọn Relay và phục hồi tuyến

- Dùng kịch bản B với 4 bo gồm GW, R1 (1.1), R2 (1.2) và một Leaf. Mỗi Relay cũng tự đo SHT30. Leaf chỉ có một cha tại mỗi thời điểm. Chỉ chọn Relay kết nối trực tiếp GW, giữ giới hạn hai chặng cho tuyến Leaf. Một Relay duy nhất không đủ để thử chuyển tuyến.
- Hiện tại sensor_node/main/sensor_node.c ghép NODE_ID từ chỉ số cha và chỉ số Leaf, SSID cũng cố định theo cha. relay_node/main/relay_node.c lọc tiền tố bằng wsn_addr_is_child_of_relay cho cả DATA và STOP. Chỉ đổi SSID sẽ khiến R2 loại bản tin của 1.1.1.
- Tách ID nguồn cố định, duy nhất toàn mạng, khỏi cha đang dùng. Có thể giữ 0x11 làm ID cấp ban đầu. Trên chặng đầu src = sender = 0x11. Sau chuyển tiếp, GW thấy src = 0x11, sender = 0x10 hoặc 0x20, hop = 2. Giữ run_id, seq khi thử lại cùng mẫu. Không suy ra cha hiện tại từ src. Dùng sender tại GW để hiển thị và ghi sự kiện đổi tuyến. Dự kiến giữ định dạng DATA/ACK/STOP/STOP_ACK 27/13/30/9 B.
- Phương án tương thích: cấu hình danh sách Leaf được từng Relay phục vụ cho cả DATA và STOP, chỉ mở ngoại lệ cho ID đã cấp, giữ lọc nhánh cũ khi chạy tĩnh. Kiểm tra tuyến trả ACK và STOP_ACK sau khi đổi cha. WPA2-PSK và lọc ID không xác thực riêng từng thiết bị. Không tuyên bố chống giả mạo ID. Đối chiếu lại yêu cầu lọc nhánh trước khi thay đổi tiêu chí trong báo cáo.
- Khởi động: quét các SSID Relay đã cấu hình, ưu tiên RSSI tốt, kết nối và kiểm tra đường đến GW bằng ACK. RSSI mạnh chỉ phản ánh chặng đầu. Thử cả lỗi Relay vẫn phát AP nhưng mất đường lên GW. Rà soát dup_ack tại Relay vì ACK cục bộ cho gói trùng không chứng minh GW đang trực tuyến. Dùng gói mới để xác nhận đường truyền, đối chiếu log GW. Không cộng gói thăm dò vào M.
- Khi ổn định, giữ cha hiện tại. Mất kết nối thì thử cha dự phòng ngay. Ngưỡng thử ban đầu khi còn kết nối: RSSI dưới −75 dBm ba mẫu liên tiếp hoặc ba lần mất ACK liên tiếp thì đánh giá lại. Với đổi tuyến do RSSI, yêu cầu ứng viên tốt hơn ít nhất 8 dB và giữ tuyến 30 s nếu còn hoạt động. Các số này cần đo chỉnh. Với chu kỳ 10 s, đợi ba mẫu có thể mất 30 s hoặc hơn, không dùng làm cam kết phát hiện dưới 30 s. Không quét liên tục khi cả hai Relay đều mất.

### 7.2. Deep Sleep chỉ áp dụng cho Leaf

- GW và Relay luôn thức. Leaf thức theo timer, khôi phục trạng thái, đọc SHT30, kết nối lại cha đã lưu, gửi DATA, đợi ACK hoặc hết hạn rồi mới ngủ. Với chế độ động, chỉ quét lại khi cần. Phân biệt mất kết nối do chủ động ngủ với lỗi tuyến. Giới hạn thời gian quét, kết nối và thử lại để tránh cạn pin khi mất mạng.
- Deep Sleep khởi động lại chương trình. Lưu trong RTC_DATA_ATTR trạng thái có phiên bản và dấu hợp lệ gồm run_id, seq tiếp theo, số mẫu đã thử, số ACK, tổng/min/max RTT, prev_rtt_us, tổng và số mẫu RSSI, cha gần nhất, bộ đếm lỗi và trạng thái kết thúc. Chỉ khôi phục khi thức từ Deep Sleep và dữ liệu hợp lệ. Mất nguồn hoặc reset mới thì tạo run mới. Không ghi flash mỗi mẫu. Không dùng đồng hồ chỉ tính từ lúc boot để đo khoảng cách giữa hai lần thức.
- Giữ quy tắc một seq cho một mẫu, không tăng seq theo lần thử lại. Ghi riêng mẫu không phát được do chưa kết nối. Kiểm tra mẫu số PDR, số TX thực và số mẫu dự kiến khi có lỗi. Sau mẫu thứ M, lưu trạng thái chờ STOP_ACK, gửi STOP theo chính sách thử lại hữu hạn và kết thúc phiên rõ ràng. Không tự chạy lại từ seq 1 sau mỗi lần thức. Kiểm thử mất ACK, mất STOP_ACK và đổi cha ở mẫu cuối.
- Tính lịch theo thời điểm bắt đầu chu kỳ. Trừ thời gian thức khỏi thời gian ngủ, xử lý khi quá chu kỳ và ghi chu kỳ thực tế. Đo T7 trên cùng Leaf, cùng điểm đo nguồn, tính cả khởi động, quét, kết nối Wi-Fi, TX, RX, thời gian chờ và ngủ. So sánh 10 s và 60 s nếu khả thi. I trung bình = tổng (I từng pha × thời lượng pha) / thời gian quan sát. Chỉ kết luận tiết kiệm khi có số đo toàn chu kỳ.
- Dashboard hiện dùng OFFLINE 20 s. Chu kỳ 60 s sẽ gây báo sai. Cần ngưỡng theo chu kỳ từng nút cộng thời gian kết nối và độ dao động, hoặc cơ chế báo trước lịch thức. Tăng timeout không đáp ứng yêu cầu phát hiện mất nút dưới 30 s với chu kỳ 60 s. Đo T6 ở cấu hình chu kỳ ngắn phù hợp, báo cáo riêng giới hạn của chế độ ngủ dài. Phân biệt mất nút với STOP hợp lệ.

### 7.3. Trình tự triển khai và kiểm chứng

Đề xuất thêm hai tùy chọn Kconfig WSN_ENABLE_AUTO_ROUTING và WSN_ENABLE_DEEP_SLEEP, mặc định tắt. Chưa có hai tùy chọn này trong cấu hình đã rà soát.

| Chế độ | Chọn cha động | Deep Sleep | Kiểm chứng |
|---|---|---|---|
| A | Tắt | Tắt | Đo T2–T5 và T6a tắt rồi bật lại Relay. T5 giữ tuyến cố định để tách ảnh hưởng vật cản. |
| B | Bật | Tắt | Tùy chọn để gỡ lỗi định tuyến, không yêu cầu đo riêng. |
| C | Tắt | Bật | Tùy chọn để gỡ lỗi chế độ ngủ, không yêu cầu đo riêng. |
| D | Bật | Bật | Chỉ đo lại T6 và T7. T6b dùng hai Relay, tắt R1 và theo dõi Leaf chuyển sang R2. T7 đo dòng toàn chu kỳ ở hai chu kỳ gửi, gồm cả chi phí tìm và kết nối lại Relay. |

Ghi riêng thời điểm gây lỗi, phát hiện, đổi cha và gói mới đầu tiên đến GW qua cha mới. Đếm seq mất, trùng và số lần đổi tuyến. Dashboard có thể không báo OFFLINE nếu chuyển nhanh. Không lấy thời gian banner làm thời gian chuyển tuyến. Kiểm tra log nguồn, cả hai Relay và GW để phát hiện đếm trùng, nhất là khi ACK cũ đến muộn. Với 4 bo, chạy riêng bài hai Relay và bài một Relay hai Leaf. Ghi rõ cấu hình từng lượt, không gán số liệu A cho D. T1 không cần đo lại nếu phần cảm biến không đổi.

---

Khi so sánh A và D, ghi rõ cả hai tính năng cùng thay đổi. Chênh lệch năng lượng phản ánh tác động tổng hợp, chưa tách riêng mức tiết kiệm do Deep Sleep.

## 8. Ràng buộc kỹ thuật cho session mới
- **Quy tắc `D:\Studyspace\WSN\GEMINI.md`:** Mọi file ghi chú/nhận xét/handoff/script phụ trợ phải đặt trong **`D:\Studyspace\WSN\Note\`**.
- **`run_command` đang lỗi** vì workspace CWD `d:\Studyspace\WSN\Prj_code` không tồn tại trên máy → cần tạo lại thư mục này (hoặc đổi workspace sang `D:\Studyspace\WSN`) nếu muốn agent chạy lệnh shell/Python trực tiếp.
- Trả lời ngắn gọn bằng **tiếng Việt**, dùng link clickable `file:///...`.
- **Không** tự chạy `dashboard.py` để test (người dùng tự chạy).
