#pragma once

#include <stdint.h>

#include "driver/i2c_master.h"
#include "esp_err.h"

/**
 * Đọc 1 mẫu nhiệt độ (°C) và độ ẩm (%RH) từ cảm biến SHT3x (0x44 hoặc 0x45)
 * trên cặp chân (sda_gpio, scl_gpio), có kiểm tra CRC-8 đầy đủ.
 */
esp_err_t sht3x_read_on_pins(gpio_num_t sda_gpio, gpio_num_t scl_gpio,
                             float *temp_c, float *rh_pct, uint8_t *addr_out);
