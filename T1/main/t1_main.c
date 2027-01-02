#include <inttypes.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include "sht3x.h"
#include "wsn_led.h"

#define T1_SAMPLE_COUNT     ((uint32_t)CONFIG_T1_SAMPLE_COUNT)
#define T1_SAMPLE_PERIOD_MS CONFIG_T1_SAMPLE_PERIOD_MS
#define NUM_SENSORS         3

static const char *TAG = "T1_CORR";

typedef struct {
    const char *name;
    gpio_num_t sda;
    gpio_num_t scl;
} sensor_bus_t;

static const sensor_bus_t SENSORS[NUM_SENSORS] = {
    { "S1", (gpio_num_t)CONFIG_T1_S1_SDA_GPIO, (gpio_num_t)CONFIG_T1_S1_SCL_GPIO },
    { "S2", (gpio_num_t)CONFIG_T1_S2_SDA_GPIO, (gpio_num_t)CONFIG_T1_S2_SCL_GPIO },
    { "S3", (gpio_num_t)CONFIG_T1_S3_SDA_GPIO, (gpio_num_t)CONFIG_T1_S3_SCL_GPIO },
};

static void format_float_or_empty(char *buf, size_t len, bool ok, float val)
{
    if (ok) {
        snprintf(buf, len, "%.2f", val);
    } else {
        buf[0] = '\0';
    }
}

void app_main(void)
{
    wsn_led_init();

    ESP_LOGI(TAG, "============================================================");
    ESP_LOGI(TAG, "T1 3-SENSOR SHT30 CORRELATION TEST (NO WI-FI, UART LOGGER)");
    ESP_LOGI(TAG, "  M = %" PRIu32 " samples | Period = %d ms", T1_SAMPLE_COUNT, T1_SAMPLE_PERIOD_MS);
    ESP_LOGI(TAG, "  S1: SDA=GPIO%d, SCL=GPIO%d", (int)SENSORS[0].sda, (int)SENSORS[0].scl);
    ESP_LOGI(TAG, "  S2: SDA=GPIO%d, SCL=GPIO%d", (int)SENSORS[1].sda, (int)SENSORS[1].scl);
    ESP_LOGI(TAG, "  S3: SDA=GPIO%d, SCL=GPIO%d", (int)SENSORS[2].sda, (int)SENSORS[2].scl);
    ESP_LOGI(TAG, "============================================================");

    /* Dòng header chuẩn để script Python nhận diện tự động */
    printf("T1_CSV_HEADER,seq,ts_ms,t1_c,rh1_pct,t2_c,rh2_pct,t3_c,rh3_pct,ok_mask\n");
    fflush(stdout);

    uint32_t ok_counts[NUM_SENSORS] = {0};
    TickType_t last_tick = xTaskGetTickCount();

    for (uint32_t seq = 1; T1_SAMPLE_COUNT == 0 || seq <= T1_SAMPLE_COUNT; ++seq) {
        float t[NUM_SENSORS] = {0};
        float rh[NUM_SENSORS] = {0};
        bool ok[NUM_SENSORS] = {false};
        uint8_t ok_mask = 0;

        for (int i = 0; i < NUM_SENSORS; ++i) {
            uint8_t addr = 0;
            const esp_err_t err = sht3x_read_on_pins(
                SENSORS[i].sda, SENSORS[i].scl, &t[i], &rh[i], &addr);
            if (err == ESP_OK) {
                ok[i] = true;
                ok_mask |= (uint8_t)(1u << i);
                ok_counts[i]++;
            } else {
                ESP_LOGW(TAG, "seq=%" PRIu32 " %s read failed (SDA=%d SCL=%d): %s",
                         seq, SENSORS[i].name, (int)SENSORS[i].sda, (int)SENSORS[i].scl,
                         esp_err_to_name(err));
            }
        }

        const uint32_t ts_ms = (uint32_t)(esp_timer_get_time() / 1000);
        char s_t1[16], s_rh1[16], s_t2[16], s_rh2[16], s_t3[16], s_rh3[16];
        format_float_or_empty(s_t1, sizeof(s_t1), ok[0], t[0]);
        format_float_or_empty(s_rh1, sizeof(s_rh1), ok[0], rh[0]);
        format_float_or_empty(s_t2, sizeof(s_t2), ok[1], t[1]);
        format_float_or_empty(s_rh2, sizeof(s_rh2), ok[1], rh[1]);
        format_float_or_empty(s_t3, sizeof(s_t3), ok[2], t[2]);
        format_float_or_empty(s_rh3, sizeof(s_rh3), ok[2], rh[2]);

        /* Dòng dữ liệu CSV thuần qua UART */
        printf("T1_CSV,%" PRIu32 ",%" PRIu32 ",%s,%s,%s,%s,%s,%s,%u\n",
               seq, ts_ms, s_t1, s_rh1, s_t2, s_rh2, s_t3, s_rh3, (unsigned)ok_mask);
        fflush(stdout);

        if (ok_mask == 0x07) {
            wsn_led_blink(0, 32, 0, 120);   /* Xanh lá: cả 3 cảm biến OK */
        } else if (ok_mask != 0) {
            wsn_led_blink(32, 20, 0, 120);  /* Vàng: thiếu 1-2 cảm biến */
        } else {
            wsn_led_blink(32, 0, 0, 120);   /* Đỏ: không đọc được cảm biến nào */
        }

        if (T1_SAMPLE_COUNT > 0 && seq == T1_SAMPLE_COUNT) {
            printf("T1_DONE,count=%" PRIu32 ",s1_ok=%" PRIu32 ",s2_ok=%" PRIu32 ",s3_ok=%" PRIu32 "\n",
                   T1_SAMPLE_COUNT, ok_counts[0], ok_counts[1], ok_counts[2]);
            fflush(stdout);
            ESP_LOGI(TAG, "T1 completed (%" PRIu32 " samples). Press RESET to start a new run.",
                     T1_SAMPLE_COUNT);
            for (;;) {
                vTaskDelay(pdMS_TO_TICKS(10000));
            }
        }

        xTaskDelayUntil(&last_tick, pdMS_TO_TICKS(T1_SAMPLE_PERIOD_MS));
    }
}
