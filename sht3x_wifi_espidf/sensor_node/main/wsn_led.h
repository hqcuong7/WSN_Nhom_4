#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Khởi tạo LED RGB onboard (WS2812 trên GPIO8 của ESP32-C6 DevKitC-1)
 * dùng trực tiếp driver RMT có sẵn trong ESP-IDF (không cần component ngoài).
 */
void wsn_led_init(void);

/**
 * Nháy LED RGB với màu (r, g, b) (0..255) trong duration_ms rồi tắt.
 */
void wsn_led_blink(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms);

#ifdef __cplusplus
}
#endif
