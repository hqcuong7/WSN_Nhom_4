# Đo nhiệt độ và độ ẩm với ESP-IDF

ESP32-C6 đọc cảm biến SHT3x qua I²C mỗi 10 giây. Nút gửi trực tiếp hai giá trị qua Wi-Fi/UDP đến ESP32 DOIT DevKit V1. Gateway giải mã dữ liệu và in ra USB serial ở 115200 baud. Đây là cấu hình một chặng để thử cảm biến và đường truyền trực tiếp.

| Firmware | Bo | Target ESP-IDF | Vai trò |
|---|---|---|---|
| `sensor_node` | ESP32-C6 DevKit dùng ESP32-C6-WROOM-1 | `esp32c6` | Đọc cảm biến, kết nối Wi-Fi dạng Station và gửi UDP |
| `gateway` | ESP32 DOIT DevKit V1 | `esp32` | Tạo Wi-Fi SoftAP, nhận UDP và in log |

## Đấu dây SHT3x

Bảng áp dụng cho module breakout SHT3x-DIS dùng I²C. Đấu theo chữ in trên module, vì thứ tự sáu chân phụ thuộc bo.

| Chân module | Nối vào ESP32-C6 DevKit |
|---|---|
| `VCC`, `VDD` hoặc `VIN` | `3V3`, nếu ngõ vào của module hỗ trợ nguồn 3,3 V |
| `GND`, `VSS` | `GND` |
| `SDA` | `GPIO6` |
| `SCL` | `GPIO7` |
| `ADDR` hoặc `AD` nếu có | Chọn `GND` cho địa chỉ `0x44` nếu module chưa cấu hình sẵn. Firmware tự dò `0x44` và `0x45` |
| `ALERT` hoặc `AL` nếu có | Để hở |

Nếu module đưa chân `nRESET` ra thay cho một chân ở trên, dùng mức cao hoặc điện trở kéo lên 3,3 V theo sơ đồ module. Nếu bo cảm biến chưa có điện trở kéo lên, thêm một điện trở khoảng 4,7 kΩ từ SDA lên 3V3 và một điện trở tương tự từ SCL lên 3V3, với dây ngắn và tốc độ 100 kHz. Gateway chỉ cắm USB vào máy tính.

## Build, flash và monitor trong VS Code

1. Giải nén nguyên thư mục và mở `sht3x_wifi.code-workspace` bằng VS Code.
2. Cài extension **Espressif IDF** và cấu hình **ESP-IDF 5.5.x**. Dùng **ESP-IDF: Open ESP-IDF Terminal** để có môi trường chạy `idf.py`.
3. Cắm hai bo, xác định cổng COM của từng bo bằng Device Manager. Nếu C6 có hai cổng USB, dùng cổng ghi **UART** để xem log của firmware này.
4. Mở terminal ở thư mục gốc của workspace đã giải nén rồi chạy khối lệnh bên dưới. Hai khối dùng hai terminal riêng để monitor đồng thời. `COM5` và `COM6` là ví dụ.

**Gateway DOIT DevKit V1**

```powershell
cd gateway
idf.py set-target esp32
idf.py -p COM5 flash monitor
```

**Nút ESP32-C6**

```powershell
cd sensor_node
idf.py set-target esp32c6
idf.py -p COM6 flash monitor
```

`idf.py flash` sẽ build trước khi nạp. Chạy `set-target` khi cấu hình project lần đầu hoặc đổi chip đích. Các lệnh `idf.py` cũng chạy được từ terminal ESP-IDF trên Linux hoặc macOS với tên cổng serial tương ứng. Có thể thoát monitor bằng `Ctrl+]`.

Cấu hình node mặc định cho phiên bản WROOM-1 **N16** theo phần cứng nhóm đã nêu. Nếu module thực là N8 hoặc N4, chạy `idf.py menuconfig` trong `sensor_node` và chọn đúng dung lượng tại **Serial flasher config → Flash size**. Cấu hình gateway dùng 4 MB.

## Log dự kiến

Ví dụ khi gateway nhận được một mẫu từ nút.

```text
I (...) GATEWAY: SoftAP WSN-SHT3X | IP=192.168.4.1 | UDP port=5000
I (...) GATEWAY: RX 192.168.4.2 | T=27.53 C | RH=61.42 %
```

Máy tính chỉ cần kết nối USB để xem log. Nút tự kết nối vào SoftAP `WSN-SHT3X` bằng thông tin ở `common/wsn_link/wsn_link.h`. Hai firmware dùng chung cấu hình SSID, mật khẩu thử nghiệm và cổng UDP 5000. Sau khi đổi SSID hoặc mật khẩu, build và nạp lại cả hai firmware. Chu kỳ đo/gửi chỉnh tại `SAMPLE_PERIOD_MS` trong `sensor_node/main/sensor_node.c`.

Một bản tin UDP dài 4 byte, gồm `T_RAW` (2 byte) rồi `RH_RAW` (2 byte), byte cao trước. Nút chỉ gửi mẫu có CRC I²C hợp lệ. Gateway chuyển giá trị thô sang °C và %RH rồi in log. Từng mẫu được gửi một lần nên số đo xuất hiện tại node trước khi gateway nhận được nó.

- Nếu node báo `SHT3x probe 0x44/0x45 failed`, kiểm tra nguồn 3V3, GND chung, thứ tự SDA/SCL và điện trở kéo lên.
- Nếu node đọc được cảm biến nhưng gateway chưa có log, kiểm tra đúng COM của gateway và chờ dòng `Wi-Fi ready` trên node. IP SoftAP chuẩn của project là `192.168.4.1`.

## Tài liệu

- [Sensirion SHT3x-DIS datasheet](https://sensirion.com/media/documents/213E6A3B/63A5A569/Datasheet_SHT3x_DIS.pdf)
- [Espressif ESP-IDF 5.5 I²C driver](https://docs.espressif.com/projects/esp-idf/en/v5.5.6/esp32c6/api-reference/peripherals/i2c.html)
- [Espressif ESP32-C6-DevKitC-1 user guide](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html)
- [Espressif ESP-IDF extension for VS Code](https://docs.espressif.com/projects/vscode-esp-idf-extension/en/latest/commands.html)
