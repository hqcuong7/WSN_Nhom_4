# Test T1 — Đo tương quan 3 cảm biến SHT30 (Không Wi-Fi, 100 mẫu)

Dự án ESP-IDF độc lập phục vụ **Test T1 (EE4552 — Nhóm 04)**: đặt cả **3 cảm biến SHT30** sát cạnh nhau trên **1 bo ESP32-C6 duy nhất**, đọc tuần tự 3 cặp chân GPIO để lấy **100 mẫu đồng bộ**, gửi log qua UART về máy tính, xuất file `.csv` và tự tính hệ số tương quan **Pearson `r`**, `MAE`, `Max |ΔT|`, `Max |ΔRH|`, `RMSE`.

## 1. Sơ đồ đấu dây (3× SHT30 → 1× ESP32-C6)

Đấu chung `VCC → 3V3` và `GND → GND` cho cả 3 cảm biến, còn `SDA/SCL` tách ra 3 cặp chân riêng (không cần kéo chân `ADDR`, dùng trực tiếp module SHT30 4 chân):

| Cảm biến | SDA | SCL | VCC / GND |
|---|---|---|---|
| **S1** (giữ nguyên dây cũ) | `GPIO6` | `GPIO7` | `3V3` / `GND` |
| **S2** | `GPIO4` | `GPIO5` | `3V3` / `GND` |
| **S3** | `GPIO2` | `GPIO3` | `3V3` / `GND` |

> **Đèn LED trên kit (`GPIO8`):** Nháy **Xanh lá** khi cả 3 cảm biến đọc OK, **Vàng** khi thiếu 1–2 cảm biến, **Đỏ** khi không tìm thấy cảm biến nào.

## 2. Build & Nạp lên ESP32-C6

Mở **ESP-IDF Terminal** tại `D:\Studyspace\WSN\T1`:

```powershell
idf.py set-target esp32c6
idf.py -p COM21 flash
```

Mặc định trong `Kconfig.projbuild`: `M = 100` mẫu, chu kỳ `2000 ms` (~3 phút 20 giây cho 1 lượt đo). Có thể đổi bằng `idf.py menuconfig` → *WSN T1 3-Sensor Correlation Configuration*.

## 3. Thu log, xuất CSV và tính tương quan

**Cách 1 — Đọc trực tiếp từ cổng COM (khuyên dùng):**
```powershell
pip install pyserial matplotlib
python D:\Studyspace\WSN\T1\logger\t1_serial_logger.py --port COM21 --out-dir D:\Studyspace\WSN\T1\data --env "Phòng D9-307, 3 SHT30 đặt sát nhau"
```
*(Sau khi chạy lệnh, bấm nút **RESET** trên ESP32-C6 để ghi đủ từ mẫu `seq=1` đến `seq=100`. Nếu có thêm nhiệt kế phòng tham chiếu, thêm `--ref-temp 26.5 --ref-rh 65.0`.)*

**Cách 2 — Không cần `pyserial` (từ file log của `idf.py monitor`):**
Lưu output `idf.py -p COM21 monitor` ra file `monitor.txt`, rồi chạy:
```powershell
python D:\Studyspace\WSN\T1\logger\t1_serial_logger.py --from-log monitor.txt --out-dir D:\Studyspace\WSN\T1\data
```

Kết quả xuất ra trong `D:\Studyspace\WSN\T1\data\` (khớp đầy đủ đầu ra yêu cầu của T1):
- `T1_correlation.csv`: dữ liệu thô 100 mẫu (`S1`, `S2`, `S3`) kèm chuẩn tổ hợp (`t_ref_mean_c`, `rh_ref_mean_pct`) và sai số từng mẫu (`err_t1..3`, `err_rh1..3`).
- `T1_correlation_report_tables.md`: đầy đủ các bảng sẵn sàng dán vào báo cáo gồm **Điều kiện đo**, **Độ lặp lại** (`Mean, SD, Min, Max, Max−Min`), **Sai số đối chiếu** (`Bias, MAE, RMSE, Max |ΔT|`, kết luận Đạt/Không đạt `≤ 0,5°C`), **Tương quan Pearson `r`**, và **Bảng mẫu 10 mốc tiêu biểu**.
- `T1_correlation_timeseries.png` & `T1_correlation_correlation.png` *(tự chuyển sang `.svg` nếu chưa cài `matplotlib`)*: ảnh biểu đồ 3 đường theo 100 mẫu và đồ thị tán xạ tương quan 3 cặp cảm biến.
