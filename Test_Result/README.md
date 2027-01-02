# Đọc kết quả WSN ngày 02/01/2027

## Chọn đúng phiên

Mở CSV bằng Excel qua Data → From Text/CSV, chọn UTF-8 và dấu phẩy. Giữ src_addr, sender_addr và run_id ở dạng văn bản. Lọc DATA, is_dup = 0 và đếm mỗi bộ (src_addr, run_id, seq) một lần. STOP dùng để chốt thống kê. Trong log tìm GW_SUMMARY, OFFLINE và thời gian tương ứng.

| Bài | CSV chính | Log đối chiếu | Lưu ý |
|---|---|---|---|
| T2 | T2.csv | T2.log | 7970a845. T2 (1) là lần khác, không có STOP |
| T3 | T3 (2).csv | T3 (1).log | T3 (1).csv trùng 42 dòng đầu |
| T4 | T4_3node.csv | T4_3node.log | Chỉ lấy ba run kết thúc bằng STOP bên dưới |
| T8 | T8 (2).csv | T8.log | T8 (1) và (3) trùng 43 và 91 dòng đầu. T8 (2).log ngắn hơn |

src_addr là nguồn đo, sender_addr là nút gửi tới gateway. Với nguồn 1.1.2 qua 1.1, hop_count = 2. Không tính gói chuyển tiếp thành nguồn mới. RSSI càng âm thì tín hiệu càng yếu. RTT là thời gian khứ hồi.

## T4 · So sánh số nguồn phát đồng thời

| Tải | Dữ liệu | RX/M | PDR | RTT trước trung bình (ms) |
|---|---|---:|---:|---:|
| 1 | T2 | 64/100 | 64% | 33,33 |
| 2 | T3 | 78 + 79, thiếu M cuối | Chưa chốt | 62,78 |
| 3 | T4_3node | 264/300 | 88% | 52,26 |

PDR = tổng RX duy nhất / tổng M đã xác nhận × 100%. PLR = 100% − PDR. Dùng M từ STOP hoặc nhật ký phát. T2 bắt đầu thu ở seq 24 nên 64% phản ánh số ghi nhận trên cả lượt, có thể bao gồm gói phát trước lúc mở dashboard. T3 thiếu STOP ở cả hai nguồn. Nếu xác nhận mỗi nguồn phát đủ 100 gói thì tỷ lệ ghi nhận là 157/200 = 78,5%. Không lấy expected_m đang chạy làm M cuối.

RTT trong bảng là trung bình tất cả prev_rtt_ms dương của DATA hợp lệ, mỗi dòng có trọng số như nhau. Trường này phản ánh lần truyền trước. GW_SUMMARY tổng hợp riêng, ví dụ T2 là 38,201 ms. Không trộn hai cách tính.

| Bài | Nguồn | run_id | RX | RSSI TB (dBm) | RTT trước TB (ms) |
|---|---|---|---:|---:|---:|
| T2 | 1.1 | 7970a845 | 64 | −85,6 | 33,33 |
| T3 | 1.1 | 7562f3d4 | 78 | −86,0 | 72,39 |
| T3 | 1.1.2 | 0b66cdcb | 79 | −66,0 | 53,30 |
| T4 | 1.1 | 58c53d0a | 92 | −80,3 | 31,36 |
| T4 | 1.1.1 | 213b9c4e | 92 | −90,3 | 49,92 |
| T4 | 1.1.2 | f97a99fd | 80 | −85,8 | 81,92 |

Loại 48 DATA thuộc ba run d401d748, 71d121ef và b4be0de0 của T4 vì thiếu STOP. Khi vẽ biểu đồ, ghi rõ T3 thiếu mẫu số. Ba nguồn cho thấy relay vừa gửi vừa chuyển tiếp được. Điều kiện sóng và số chặng khác nhau giữa các bài nên chưa tách được tác động riêng của tải.

## T5 · Dùng T8 để phân tích vị trí và vật cản

Vẽ biểu đồ phân tán với elapsed_s trên trục X và rssi_dbm trên trục Y, mỗi src_addr một màu. Để trống khoảng không có mẫu. Các cửa sổ sau bao phủ toàn bộ 167 DATA. Mỗi ô ghi số gói và RSSI trung bình (dBm).

| Thời gian (s) | run_id relay | 1.1 | 1.1.1 | 1.1.2 |
|---|---|---:|---:|---:|
| 0–150 | deb8857d | 14 / −92,0 | 14 / −89,1 | 15 / −87,0 |
| 260–410 | 6a4ccff3 | 13 / −92,2 | 15 / −89,1 | 14 / −87,4 |
| 530–810 | 82d9c2eb | 28 / −89,4 | 27 / −88,6 | 27 / −86,5 |

Không có DATA từ cả ba nguồn giữa 147,03 và 262,58 s, rồi giữa 406,19 và 535,69 s. Relay đổi run_id sau mỗi khoảng, hai leaf giữ nguyên run_id. Đối chiếu video từ 13:51:43,647 để đánh dấu lúc di chuyển, tắt nguồn hoặc thay đổi vật cản. Không mặc định ba khoảng là ba phòng. Thời lượng khác nhau nên không so số gói thô để suy ra chất lượng.

## T8 · Tích hợp

Kiểm tra các bản tin nhiệt độ, độ ẩm, đường đi hai chặng, OFFLINE và DATA trở lại. Chỉ 1.1.1 có STOP (56/100, RTT trung bình theo GW_SUMMARY 101,586 ms). Không gán 56% cho toàn mạng. DATA kết thúc ở 805,69 s. Cảnh báo cuối log sau nhiều giờ không đại diện cho thời lượng đo. Bổ sung video dashboard, lịch sử và cảnh báo ngưỡng để hoàn thiện minh chứng.
