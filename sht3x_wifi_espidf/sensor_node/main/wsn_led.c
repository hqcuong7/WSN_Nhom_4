#include "wsn_led.h"

#include "driver/rmt_tx.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "soc/soc_caps.h"

#define WSN_LED_GPIO          GPIO_NUM_8
#define WSN_LED_RMT_RES_HZ    10000000 /* 10 MHz -> 1 tick = 0.1 us */

static const char *TAG = "WSN_LED";
static rmt_channel_handle_t s_led_chan = NULL;
static rmt_encoder_handle_t s_led_enc = NULL;

static void wsn_led_set_rgb(uint8_t r, uint8_t g, uint8_t b)
{
    if (s_led_chan == NULL || s_led_enc == NULL) {
        return;
    }
    /* WS2812 nhận thứ tự GRB */
    const uint8_t grb[3] = { g, r, b };
    const rmt_transmit_config_t tx_cfg = {
        .loop_count = 0,
        .flags.eot_level = 0,
    };
    if (rmt_transmit(s_led_chan, s_led_enc, grb, sizeof(grb), &tx_cfg) == ESP_OK) {
        rmt_tx_wait_all_done(s_led_chan, 50);
    }
}

void wsn_led_init(void)
{
    const rmt_tx_channel_config_t chan_cfg = {
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .gpio_num = WSN_LED_GPIO,
        .mem_block_symbols = SOC_RMT_MEM_WORDS_PER_CHANNEL,
        .resolution_hz = WSN_LED_RMT_RES_HZ,
        .trans_queue_depth = 4,
    };
    esp_err_t err = rmt_new_tx_channel(&chan_cfg, &s_led_chan);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "RMT TX channel init failed: %s", esp_err_to_name(err));
        s_led_chan = NULL;
        return;
    }

    const rmt_bytes_encoder_config_t enc_cfg = {
        .bit0 = {
            .level0 = 1,
            .duration0 = 3, /* 0.3 us HIGH */
            .level1 = 0,
            .duration1 = 9, /* 0.9 us LOW  */
        },
        .bit1 = {
            .level0 = 1,
            .duration0 = 9, /* 0.9 us HIGH */
            .level1 = 0,
            .duration1 = 3, /* 0.3 us LOW  */
        },
        .flags.msb_first = 1,
    };
    err = rmt_new_bytes_encoder(&enc_cfg, &s_led_enc);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "RMT bytes encoder init failed: %s", esp_err_to_name(err));
        s_led_enc = NULL;
        return;
    }

    err = rmt_enable(s_led_chan);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "RMT enable failed: %s", esp_err_to_name(err));
        s_led_chan = NULL;
        return;
    }

    wsn_led_set_rgb(0, 0, 0);
}

void wsn_led_blink(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms)
{
    wsn_led_set_rgb(r, g, b);
    vTaskDelay(pdMS_TO_TICKS(duration_ms));
    wsn_led_set_rgb(0, 0, 0);
}
