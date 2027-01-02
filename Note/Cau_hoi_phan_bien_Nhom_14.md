# Bộ 3 Câu Hỏi Phản Biện Dành Cho Nhóm 14 (Mạng Mesh nRF24L01+)

- **Đối tượng phản biện:** Nhóm 14 — *Mạng mesh giám sát nhiệt độ* (Lê Việt Hoàng, Bùi Đức Anh, Đoàn Nam Khánh)
- **Tóm tắt hệ thống Nhóm 14 (từ 15 slide):** `GW0`, `R1`, `N2` dùng ESP32 (luôn thức); `N3` dùng STM32F103 (ngủ giữa các chu kỳ 10 s); radio **nRF24L01+** (2,4 GHz, `1 Mbps`, **`−6 dBm`**); cảm biến **DS18B20**; giao thức định tuyến Distance-Vector tự viết (gói `28 byte`, `path` 4 byte, `ttl = 4`, `HELLO` mỗi `5 s`, mất 3 `HELLO` coi là chết, đổi đường sau `6 lần` không có ACK).
- **Phong cách phản biện:** Đánh thẳng vào **cơ chế triển khai thực tế**, **mâu thuẫn ẩn trong số liệu slide**, và **bài toán mở rộng quy mô lên >500 nút** (sát phong cách PGS. TS. Lê Minh Thùy).

---

## Câu 1 — Giới hạn khung tin 28 Byte, bão `HELLO` và chu trình tái thiết lập khi mở rộng lên >500 nút

### Câu hỏi đặt trực tiếp cho Nhóm 14
> *"Ở Slide 8, nhóm nhận xét số gói `HELLO` tăng theo bình phương số nút chuyển tiếp, độ sâu mạng hiện chỉ tối đa 3 chặng và tăng số nút tối đa thì phải nạp lại firmware. Vậy nếu mở rộng mạng lên **>500 nút**, cấu trúc gói tin `28 byte` (`src/dst` 1 byte, `path` 4 byte trên trần `32 byte` của nRF24L01+) và chu trình tái thiết lập đường đi hiện tại (`5,1 s` đổi đường / `12,0 s` phát hiện chết / `33,9 s` quay về) sẽ gặp những nút thắt cứng nào và thay đổi ra sao? Nhóm phải sửa những gì ở tầng định tuyến để mạng vẫn chạy được ở quy mô >500 nút?"*

### Căn cứ từ slide Nhóm 14
- **Slide 5:** Khung tin cố định `28 byte` (`0..27`), trong đó `src`, `dst`, `prev`, `parent` mỗi trường chỉ **1 byte** (tối đa `255` địa chỉ nút), trường `path` chỉ **4 byte** (`16–19`) và `ttl = 4`.
- **Slide 6:** Định tuyến chủ động (proactive) bằng `HELLO` mỗi `5 s`, hỏng `3 lần` liên tiếp coi là chết; `route_pick` theo Distance-Vector.
- **Slide 8:** Tự nêu *"Tăng số nút tối đa: có, nạp lại các bo"* và *"Số gói HELLO tăng theo bình phương số nút chuyển tiếp, mạng hiện chỉ sâu tối đa 3 chặng"*.
- **Slide 12:** Đo trên bo với 4 nút: đổi đường `5,1 s`, biết hàng xóm chết `12,0 s`, quay về đường cũ `33,9 s`.

### Ý đồ phản biện & đáp án mong đợi / bẫy kỹ thuật
1. **Nút thắt trần phần cứng 32 byte của nRF24L01+:**
   - Gói tin hiện tại đã chiếm **`28 / 32 byte`** (chỉ dư đúng `4 byte`).
   - Muốn định danh **>500 nút**, các trường `src`, `dst`, `prev`, `parent` buộc phải nâng từ `1 byte` lên `2 byte` (+4 byte → vừa chạm trần **32 byte**). Khi đó **không còn byte trống** để mở rộng trường `path` (mạng >500 nút chắc chắn sâu hơn 3–4 chặng, chưa kể mỗi ID trong `path` lúc này tốn 2 byte → 4 byte chỉ chứa được 2 relay!).
   - *Đáp án tốt:* Phải **bỏ trường `path` trong gói dữ liệu** (chuyển sang chống lặp bằng bảng `(src, boot_id, seq)` + `ttl` / *split horizon*) hoặc phân cụm địa chỉ phân cấp (Cluster-Tree) kết hợp phân mảnh ở tầng mạng.
2. **Bùng nổ `HELLO` & thời gian hội tụ khi scale >500 nút:**
   - Do `nRF24L01+` không có CSMA/CA phần cứng và toàn mạng dùng chung 1 kênh RF, khi số nút chuyển tiếp tăng mạnh, mật độ `HELLO` mỗi `5 s` (tăng theo $O(N_{\text{relay}}^2)$ về số cặp trao đổi/nghe hoặc $O(N)$ broadcast gây xung đột đồng kênh) sẽ gây **nghẽn kênh & mất `HELLO` giả (false neighbor death)** → kéo theo hàng loạt nút đổi đường dây chuyền (**route oscillation**).
   - Ở Distance-Vector nhiều chặng, khi một nhánh gần Gateway chết, quá trình lan truyền tin chết và hội tụ lại tăng theo độ sâu $H$ (có nguy cơ **count-to-infinity** nếu chỉ dựa vào timeout 3 `HELLO` ≈ `12–15 s` mà không có *poison reverse* / *route sequence number*), khiến thời gian tái thiết lập tăng từ `5–34 s` lên **hàng chục giây đến vài phút**.
3. **Hướng giải quyết kỳ vọng:** Giãn chu kỳ `HELLO` thích nghi (Trickle timer như RPL), phân cụm (multi-cluster / nhiều kênh RF khác nhau cho từng cụm), tách bảng định tuyến tĩnh ra khỏi địa chỉ cứng, và bổ sung nhiều Gateway thay vì 1 `GW0` duy nhất (Slide 15 thừa nhận hỏng 1 GW là mất toàn mạng).

---

## Câu 2 — Mâu thuẫn tiêu chí chọn đường, nguyên nhân mẫu trễ `8 giây` và hiện tượng `R1 ↔ N2` đi vòng qua nhau

### Câu hỏi đặt trực tiếp cho Nhóm 14
> *"Có hai điểm nhóm cần làm rõ ở cơ chế chọn đường và kết quả chạy 60 phút:*
> *1. Slide 4 ghi chọn đường theo tiêu chí **'ít chặng nhất, bằng nhau thì chọn link ít phải phát lại'**, nhưng Slide 15 lại thừa nhận **'chọn đường theo số chặng, chưa theo chất lượng link'** — vậy thực tế trong hàm `route_pick`, nhóm có thật sự dùng chỉ số chất lượng link (ETX / số lần phát lại) không?*
> *2. Ở Slide 11 (các bo đặt ngay gần nhau), tại sao trong 60 phút lại có 3 lần 'sóng hụt' khiến **`R1` và `N2` đi vòng qua nhau** (lúc 10:33 và 10:49) và xuất hiện **mẫu trễ tới `8 giây` chờ ở nút chuyển tiếp** — gấp ~1.400 lần RTT 2 chặng (`5,7 ms` ở Slide 12)? Cơ chế nào đảm bảo `R1` và `N2` không đẩy gói lặp qua lại nhau và nhóm lý giải nguyên nhân 'sóng hụt' là gì?"*

### Căn cứ từ slide Nhóm 14
- **Slide 4:** *"Chọn đường: Ít chặng nhất. Bằng nhau thì chọn link ít phải phát lại."*
- **Slide 6:** `up_send`: *"6 lần không có ACK thì gửi lại gói đó qua nút khác; hết nút thì chờ 2, 5, 10, 30 giây"*; `wsn_on_rx`: *"bỏ gói trùng, gói chạy vòng, gói hết ttl; ghi tên nút vào path, xếp hàng, gửi tiếp"*.
- **Slide 11:** Chạy 60 phút (`1.080/1.080` mẫu, các bo đặt gần nhau): có **11 mẫu đi đường vòng** (`10:28` N3 qua N2; `10:33` và `10:49` **R1, N2 đi vòng qua nhau**), **mẫu trễ nhất `8 giây` chờ ở nút chuyển tiếp**, và ghi chú *"chưa rõ vì sao sóng hụt"*.
- **Slide 12:** RTT 1 chặng `3,6 ms`, RTT 2 chặng `5,7 ms`.
- **Slide 15:** *"Hạn chế của thiết kế: Chọn đường theo số chặng, chưa theo chất lượng link."*

### Ý đồ phản biện & đáp án mong đợi / bẫy kỹ thuật
1. **Bắt mâu thuẫn Slide 4 vs Slide 15:**
   - Buộc nhóm làm rõ: `route_pick` thực sự chỉ dùng số lần phát lại làm *tie-breaker* cục bộ (khi số hop bằng nhau) nên **không hề chọn được đường 2-hop chất lượng tốt thay cho đường 1-hop chập chờn** (đó là lý do Slide 15 tự nhận chưa tối ưu theo chất lượng link như ETX/RSSI). Nếu nhóm không có cơ chế đánh giá ETX mà chỉ ưu tiên `1-hop < 2-hop`, thì trong tòa nhà một nút rìa nghe loáng thoáng `GW0` (PDR 20%) vẫn có thể cố bám 1-hop thay vì đi 2-hop sạch!
2. **Giải phẫu mẫu trễ `8 giây` & hiện tượng `R1 ↔ N2` đi vòng:**
   - Khi `R1` (hoặc `N2`) gửi trực tiếp lên `GW0` bị mất đủ `6 lần ACK` (do can nhiễu Wi-Fi 2,4 GHz, đụng độ khung `HELLO`/`DATA` vì nRF24 không có CSMA/CA, hoặc sụt áp nguồn 3,3 V trên breadboard dây jump dài), `up_send` đẩy gói sang **nút dự phòng** (`R1 → N2 → GW0` hoặc `N2 → R1 → GW0`) hoặc kích hoạt **backoff `2 s → 5 s`** trong hàng đợi store-and-forward → cộng dồn đúng khoảng **`7–8 giây`**!
   - Tại sao không thành vòng lặp vô tận giữa `R1` và `N2`? Nhờ kiểm tra trường **`path`** (`quay lại nút đã có trong path thì bỏ`, Slide 5) và giảm **`ttl`**. Tuy nhiên, nếu cùng lúc cả `R1 → GW0` và `N2 → GW0` đều bị nhiễu đồng kênh (như mốc `10:33` và `10:49` cả hai nút đều có chấm cam!), `R1` đẩy sang `N2`, `N2` không lên được `GW0` lại không thể đẩy ngược về `R1` (vì `R1` đã nằm trong `path`), nên gói phải nằm trong hàng đợi backoff chờ liên kết về `GW0` hồi lại — **chính đây là lý do trễ vọt lên 8 giây**!
   - *Bẫy phụ:* Nhóm nên lý giải được nguyên nhân thực tế của "sóng hụt" khi đặt gần nhau (nhiễu đồng kênh Wi-Fi 2,4 GHz + thiếu tụ lọc nguồn sát chân VCC nRF24L01+ trên breadboard ở Slide 2 + xung đột truyền không CSMA/CA), không thể chỉ dừng ở câu *"chưa rõ vì sao sóng hụt"*.

---

## Câu 3 — Mâu thuẫn nghiêm trọng ở ước tính năng lượng (`t_awake = 40 ms` vs `DS18B20` `750 ms`) và độ thực tế của công suất `−6 dBm`

### Câu hỏi đặt trực tiếp cho Nhóm 14
> *"Ở Slide 13, nhóm ước tính dòng trung bình của nút lá `N3` chỉ còn `0,29 mA` (chu kỳ 10 s) và `0,06 mA` (chu kỳ 60 s) với giả thiết **mỗi chu kỳ `N3` chỉ thức khoảng `40 ms`**. Tuy nhiên:*
> *1. Nhóm dùng cảm biến **DS18B20** và Slide 5 hiển thị nhiệt độ tới 2 chữ số thập phân (`26,11 °C`, tức độ phân giải ≥ 11–12 bit). Theo datasheet, DS18B20 mất tới **`750 ms`** chuyển đổi ở 12-bit (và ít nhất **`93,75 ms`** ngay cả ở 9-bit `0,5 °C` — đều lớn hơn `40 ms`!). Nhóm đang cấu hình DS18B20 mấy bit, STM32 có đi ngủ trong lúc chờ DS18B20 chuyển đổi không, và dòng trung bình thực tế (cộng thêm lúc `N3` phải `hello_poll` và phát lại 6 lần khi R1 hỏng) sẽ tăng lên bao nhiêu?*
> *2. Toàn bộ bài đo ở Slide 10–12 đều đặt các bo gần nhau với công suất phát chỉ **`−6 dBm`** (`1 Mbps`), chưa đo vật cản/khoảng cách (Slide 9). Mức `−6 dBm` có đủ truyền xuyên tường trong tòa nhà không, và nếu phải tăng lên `0 dBm` hoặc hạ xuống `250 kbps` thì quỹ năng lượng & tỷ lệ đụng độ gói thay đổi thế nào?"*

### Căn cứ từ slide Nhóm 14
- **Slide 2:** Radio `nRF24L01+` cấu hình **`1 Mbps, −6 dBm`**; cảm biến **`DS18B20`** ở cả ba nút đo; chu kỳ `10 s`.
- **Slide 5:** Trường `val = nhiệt độ × 100`, mẫu minh họa **`26,11 °C`** (muốn có bước nhảy nhỏ hơn `0,125 °C` phải chạy chế độ **12-bit = `0,0625 °C`**, thời gian chuyển đổi tối đa theo datasheet Maxim/Analog Devices là **`750 ms`**; 11-bit là `375 ms`, 10-bit là `187,5 ms`, 9-bit là `93,75 ms`).
- **Slide 6:** `N3` ngủ nên khi thức phải chạy `hello_poll` tự hỏi hàng xóm; khi R1 hỏng phải phát lại `6 lần` trước khi đổi nút.
- **Slide 9 & 15:** *Vị trí, vật cản: chưa đo*; *Dòng điện và sai số nhiệt độ: chưa có dụng cụ đo*.
- **Slide 13:** Giả thiết *"Mỗi chu kỳ chỉ thức khoảng `40 ms`"*, ước tính `0,29 mA` (10 s) và `0,06 mA` (60 s), dựa trên datasheet `STM32F103 + nRF24L01+ + DS18B20`.

### Ý đồ phản biện & đáp án mong đợi / bẫy kỹ thuật
1. **Lỗ hổng `t_awake = 40 ms` với DS18B20:**
   - Nếu STM32 giữ trạng thái Active (chờ blocking `750 ms` đọc DS18B20 12-bit, dòng MCU ~20–30 mA + DS18B20 ~1–1,5 mA), thì thời gian thức thực tế dài gấp **~19 lần** giả thiết `40 ms` → dòng trung bình ở chu kỳ `10 s` sẽ vọt từ `0,29 mA` lên khoảng **`1,8–2,5 mA`** (tốn pin hơn **6–8 lần**!).
   - *Cách xử lý kỹ thuật chuẩn (nếu nhóm làm tốt sẽ trả lời được):* Phát lệnh `Convert T` (`0x44`) cho DS18B20 rồi đưa **STM32 vào Stop/Sleep Mode trong `750 ms`** (chỉ tốn dòng chuyển đổi `~1–1,5 mA` của riêng DS18B20 trong `750 ms`, tương đương thêm `~0,08–0,11 mA` trung bình ở chu kỳ 10 s), sau đó mới đánh thức STM32 vài ms để đọc Scratchpad và phát nRF24. Dù làm cách tối ưu nhất này, phần năng lượng của DS18B20 vẫn làm tăng đáng kể so với `0,29 mA` và đặc biệt ở chu kỳ `60 s` (và chưa tính `LED nguồn + LDO AMS1117` trên bo Blue Pill có dòng tĩnh riêng đã tới `5–10 mA` nếu không tháo LED/LDO!).
   - Ngoài ra, khi `R1` chết, `N3` phải thức lâu hơn để chờ 6 lần ARQ + `hello_poll` tìm hàng xóm mới, cần định lượng phần tiêu hao năng lượng phát sinh khi mạng biến động.
2. **Bẫy công suất `−6 dBm` (≈ `0,25 mW`) khi đo gần nhau:**
   - Ở `−6 dBm` và tốc độ `1 Mbps` (độ nhạy thu nRF24L01+ chỉ khoảng `−85 dBm`), tổng quỹ đường truyền chỉ còn **`~79 dB`** (thấp hơn khoảng `~29 dB` so với ESP32 Wi-Fi `+20 dBm` ở `−88 dBm`!). Qua 2 tường gạch/bê tông (`~24–30 dB`) + fading (`15 dB`), cự ly mỗi chặng có thể tụt xuống chỉ còn **5–10 m**!
   - Việc nhóm hạ xuống `−6 dBm` nhiều khả năng chỉ để **ép N3 không nghe trực tiếp được GW0 khi đặt gần nhau trên bàn** (Slide 10–11), chứ không phản ánh cấu hình triển khai thực tế trong tòa nhà.
   - *Đáp án kỳ vọng:* Khi triển khai thực tế xuyên tường phải tăng lên **`0 dBm`** (dòng TX tăng từ `~9 mA` lên `~11,3 mA`, tức chỉ tăng ~25% dòng TX để đổi lấy +6 dB tầm phủ — rất hời!) và cân nhắc hạ tốc độ xuống **`250 kbps`** (tăng độ nhạy thu từ `−85 dBm` lên `−94 dBm`, lời thêm `+9 dB`, đánh đổi airtime gói 28B tăng gấp 4 lần từ ~0,3 ms lên ~1,2 ms → vẫn rất nhỏ ở chu kỳ 10 s).
