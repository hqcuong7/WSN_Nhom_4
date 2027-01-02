#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

void wsn_led_init(void);
void wsn_led_blink(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms);

#ifdef __cplusplus
}
#endif
