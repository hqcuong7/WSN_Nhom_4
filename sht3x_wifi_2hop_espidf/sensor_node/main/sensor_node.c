#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "nvs_flash.h"
#include "sdkconfig.h"
#include "sht3x.h"
#include "wsn_led.h"

#define SAMPLE_PERIOD_MS CONFIG_WSN_SAMPLE_PERIOD_MS
#define TEST_TX_COUNT    ((uint32_t)CONFIG_WSN_TEST_TX_COUNT)
#define MAX_RETRIES      CONFIG_WSN_MAX_RETRIES
#define NODE_ID          WSN_ADDR_MAKE(CONFIG_WSN_PARENT_RELAY_INDEX, CONFIG_WSN_LEAF_INDEX)
#define ACK_TIMEOUT_MS   1000
#define STOP_RETRIES     5
#define STOP_TIMEOUT_MS  700
#define WIFI_WAIT_MS     5000
#define WIFI_READY_BIT   BIT0

static const char *TAG = "LEAF_NODE";
static EventGroupHandle_t wifi_state;

typedef struct {
    uint32_t tx_total;
    uint32_t ack_ok;
    uint64_t rtt_sum_us;
    uint32_t rtt_min_us;
    uint32_t rtt_max_us;
    uint32_t last_rtt_us;
    int64_t rssi_sum;
    uint32_t rssi_count;
} tx_stats_t;

static void handle_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(wifi_state, WIFI_READY_BIT);
        const esp_err_t error = esp_wifi_connect();
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "Wi-Fi connect to Relay failed: %s", esp_err_to_name(error));
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        char id_str[12];
        xEventGroupSetBits(wifi_state, WIFI_READY_BIT);
        ESP_LOGI(TAG, "Wi-Fi ready (via Relay) | node=%s (0x%02X) | IP=" IPSTR,
                 wsn_format_addr(NODE_ID, id_str), (unsigned)NODE_ID,
                 IP2STR(&event->ip_info.ip));
    }
}

static void start_wifi_station(void)
{
    wifi_state = xEventGroupCreate();
    ESP_ERROR_CHECK(wifi_state ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_netif_create_default_wifi_sta() ? ESP_OK : ESP_FAIL);

    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, handle_wifi_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, handle_wifi_event, NULL));

    char relay_ssid[32];
    snprintf(relay_ssid, sizeof(relay_ssid), "WSN-RELAY-%d", CONFIG_WSN_PARENT_RELAY_INDEX);

    wifi_config_t station = {
        .sta = {
            .password = WSN_RELAY_PASSWORD,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    strncpy((char *)station.sta.ssid, relay_ssid, sizeof(station.sta.ssid) - 1);

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &station));
    ESP_ERROR_CHECK(esp_wifi_start());
    char id_str[12];
    ESP_LOGI(TAG, "Leaf node %s (0x%02X) connecting to Relay %s (2-hop, M=%" PRIu32 ")",
             wsn_format_addr(NODE_ID, id_str), (unsigned)NODE_ID, relay_ssid, TEST_TX_COUNT);
}

static bool send_sample_2hop(const struct sockaddr_in *relay,
                             const uint8_t sample[WSN_SAMPLE_SIZE],
                             uint32_t run, uint32_t seq,
                             tx_stats_t *stats)
{
    const uint32_t ts_ms = (uint32_t)(esp_timer_get_time() / 1000);
    int rssi_int = 0;
    const bool has_rssi = esp_wifi_sta_get_rssi(&rssi_int) == ESP_OK;
    const int8_t rssi_byte = has_rssi ? (int8_t)rssi_int : WSN_RSSI_NA;

    if (has_rssi) {
        stats->rssi_sum += rssi_int;
        stats->rssi_count++;
    }
    stats->tx_total++;

    uint8_t packet[WSN_DATA_SIZE] = {0};
    packet[WSN_OFF_TYPE]        = WSN_PKT_DATA;
    packet[WSN_OFF_SRC_ID]      = NODE_ID;
    packet[WSN_OFF_SENDER_ID]   = NODE_ID;
    packet[WSN_OFF_DEST_ID]     = WSN_GATEWAY_ID;
    packet[WSN_OFF_HOP_COUNT]   = 1; /* Relay sẽ tăng lên 2 khi chuyển tiếp đến GW. */
    wsn_write_u32(packet + WSN_OFF_RUN, run);
    wsn_write_u32(packet + WSN_OFF_SEQ, seq);
    wsn_write_u32(packet + WSN_OFF_TIMESTAMP_MS, ts_ms);
    packet[WSN_OFF_PAYLOAD_LEN] = WSN_SAMPLE_SIZE;
    memcpy(packet + WSN_OFF_SAMPLE, sample, WSN_SAMPLE_SIZE);
    packet[WSN_OFF_RSSI_DBM]    = (uint8_t)rssi_byte;
    wsn_write_u32(packet + WSN_OFF_PREV_RTT_US, stats->last_rtt_us);

    for (int attempt = 1; attempt <= MAX_RETRIES + 1; ++attempt) {
        const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (fd < 0) {
            ESP_LOGW(TAG, "T3 NODE_TX_FAIL src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d step=socket errno=%d",
                     (unsigned)NODE_ID, run, seq, attempt, errno);
            return false;
        }

        const struct timeval timeout = {
            .tv_sec = ACK_TIMEOUT_MS / 1000,
            .tv_usec = (ACK_TIMEOUT_MS % 1000) * 1000,
        };
        if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
            connect(fd, (const struct sockaddr *)relay, sizeof(*relay)) < 0) {
            ESP_LOGW(TAG, "T3 NODE_TX_FAIL src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d step=setup errno=%d",
                     (unsigned)NODE_ID, run, seq, attempt, errno);
            close(fd);
            return false;
        }

        const int64_t sent_us = esp_timer_get_time();
        if (send(fd, packet, sizeof(packet), 0) != (ssize_t)sizeof(packet)) {
            ESP_LOGW(TAG, "T3 NODE_TX_FAIL src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d step=send errno=%d",
                     (unsigned)NODE_ID, run, seq, attempt, errno);
            close(fd);
            continue;
        }

        uint8_t ack[WSN_ACK_SIZE + 1];
        const ssize_t n = recv(fd, ack, sizeof(ack), 0);
        const int64_t received_us = esp_timer_get_time();
        const int recv_error = n < 0 ? errno : 0;
        close(fd);

        char id_str[12], via_str[12];
        wsn_format_addr(NODE_ID, id_str);
        if (has_rssi) {
            ESP_LOGI(TAG, "T3 NODE_TX src=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=%d",
                     id_str, run, seq, attempt, rssi_int);
        } else {
            ESP_LOGI(TAG, "T3 NODE_TX src=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=NA",
                     id_str, run, seq, attempt);
        }

        if (n == WSN_ACK_SIZE && ack[WSN_OFF_TYPE] == WSN_PKT_ACK &&
            ack[WSN_OFF_SRC_ID] == NODE_ID &&
            wsn_read_u32(ack + WSN_OFF_RUN) == run &&
            wsn_read_u32(ack + WSN_OFF_SEQ) == seq) {
            const uint32_t rtt_us = (uint32_t)(received_us - sent_us);
            stats->ack_ok++;
            stats->last_rtt_us = rtt_us;
            stats->rtt_sum_us += rtt_us;
            if (rtt_us < stats->rtt_min_us) stats->rtt_min_us = rtt_us;
            if (rtt_us > stats->rtt_max_us) stats->rtt_max_us = rtt_us;

            ESP_LOGI(TAG, "T3 NODE_ACK src=%s via=%s hop=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rtt_us=%" PRIu32,
                     id_str, wsn_format_addr(ack[WSN_OFF_SENDER_ID], via_str),
                     (unsigned)ack[WSN_OFF_HOP_COUNT],
                     run, seq, attempt, rtt_us);
            return true;
        }

        if (n < 0 && (recv_error == EAGAIN || recv_error == EWOULDBLOCK ||
                      recv_error == ETIMEDOUT)) {
            ESP_LOGW(TAG, "T3 NODE_ACK_TIMEOUT src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d", (unsigned)NODE_ID, run, seq, attempt);
        } else {
            ESP_LOGW(TAG, "T3 NODE_ACK_ERROR src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d bytes=%d errno=%d",
                     (unsigned)NODE_ID, run, seq, attempt, (int)n, recv_error);
        }
    }
    return false;
}

static void send_stop_and_summarize(const struct sockaddr_in *relay,
                                    uint32_t run, const tx_stats_t *stats)
{
    const uint32_t rtt_avg_us = stats->ack_ok > 0
        ? (uint32_t)(stats->rtt_sum_us / stats->ack_ok) : 0;
    const uint32_t rtt_min_us = stats->ack_ok > 0 ? stats->rtt_min_us : 0;
    const uint32_t rtt_max_us = stats->ack_ok > 0 ? stats->rtt_max_us : 0;
    const int8_t rssi_avg = stats->rssi_count > 0
        ? (int8_t)(stats->rssi_sum / (int64_t)stats->rssi_count) : WSN_RSSI_NA;

    uint8_t stop_pkt[WSN_STOP_SIZE] = {0};
    stop_pkt[WSN_OFF_TYPE]      = WSN_PKT_STOP;
    stop_pkt[WSN_OFF_SRC_ID]    = NODE_ID;
    stop_pkt[WSN_OFF_SENDER_ID] = NODE_ID;
    stop_pkt[WSN_OFF_DEST_ID]   = WSN_GATEWAY_ID;
    stop_pkt[WSN_OFF_HOP_COUNT] = 1;
    wsn_write_u32(stop_pkt + WSN_OFF_RUN, run);
    wsn_write_u32(stop_pkt + WSN_STOP_OFF_TX_TOTAL, stats->tx_total);
    wsn_write_u32(stop_pkt + WSN_STOP_OFF_ACK_OK, stats->ack_ok);
    wsn_write_u32(stop_pkt + WSN_STOP_OFF_RTT_AVG_US, rtt_avg_us);
    wsn_write_u32(stop_pkt + WSN_STOP_OFF_RTT_MIN_US, rtt_min_us);
    wsn_write_u32(stop_pkt + WSN_STOP_OFF_RTT_MAX_US, rtt_max_us);
    stop_pkt[WSN_STOP_OFF_RSSI_AVG] = (uint8_t)rssi_avg;

    bool stop_acked = false;
    for (int attempt = 1; attempt <= STOP_RETRIES; ++attempt) {
        const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (fd < 0) break;
        const struct timeval timeout = {
            .tv_sec = STOP_TIMEOUT_MS / 1000,
            .tv_usec = (STOP_TIMEOUT_MS % 1000) * 1000,
        };
        if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) == 0 &&
            connect(fd, (const struct sockaddr *)relay, sizeof(*relay)) == 0 &&
            send(fd, stop_pkt, sizeof(stop_pkt), 0) == (ssize_t)sizeof(stop_pkt)) {
            uint8_t ack[WSN_STOP_ACK_SIZE + 1];
            const ssize_t n = recv(fd, ack, sizeof(ack), 0);
            if (n == WSN_STOP_ACK_SIZE && ack[WSN_OFF_TYPE] == WSN_PKT_STOP_ACK &&
                ack[WSN_OFF_SRC_ID] == NODE_ID &&
                wsn_read_u32(ack + WSN_OFF_RUN) == run) {
                stop_acked = true;
                close(fd);
                break;
            }
        }
        close(fd);
    }

    const double ack_pdr = stats->tx_total > 0
        ? (100.0 * stats->ack_ok / stats->tx_total) : 0.0;
    const double ack_plr = 100.0 - ack_pdr;
    char id_str[12];
    ESP_LOGI(TAG, "============================================================");
    ESP_LOGI(TAG, "T3 TX_SUMMARY src=%s run=%08" PRIx32 " | STOP_ACK=%s",
             wsn_format_addr(NODE_ID, id_str), run, stop_acked ? "OK" : "TIMEOUT");
    ESP_LOGI(TAG, "  M=%" PRIu32 " | ACK_OK=%" PRIu32 " | ACK_PDR=%.2f%% | ACK_PLR=%.2f%%",
             stats->tx_total, stats->ack_ok, ack_pdr, ack_plr);
    ESP_LOGI(TAG, "  RTT_ms(min/avg/max)=%.3f / %.3f / %.3f | RSSI_avg=%d dBm",
             rtt_min_us / 1000.0, rtt_avg_us / 1000.0, rtt_max_us / 1000.0, (int)rssi_avg);
    ESP_LOGI(TAG, "  Test finished. Press RESET to start a new run.");
    ESP_LOGI(TAG, "============================================================");
}

void app_main(void)
{
    esp_err_t nvs_error = nvs_flash_init();
    if (nvs_error == ESP_ERR_NVS_NO_FREE_PAGES || nvs_error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nvs_error = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nvs_error);
    wsn_led_init();
    start_wifi_station();

    const i2c_master_bus_config_t bus_config = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = GPIO_NUM_6,
        .scl_io_num = GPIO_NUM_7,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    i2c_master_bus_handle_t bus;
    ESP_ERROR_CHECK(i2c_new_master_bus(&bus_config, &bus));

    const struct sockaddr_in destination = {
        .sin_family = AF_INET,
        .sin_port = htons(WSN_UDP_PORT),
        .sin_addr.s_addr = inet_addr(WSN_RELAY_IP),
    };
    i2c_master_dev_handle_t sensor = NULL;
    uint8_t sensor_address = 0;
    const uint32_t run = esp_random();
    uint32_t seq = 0;
    uint32_t count_tx = TEST_TX_COUNT;
    tx_stats_t stats = {
        .rtt_min_us = UINT32_MAX,
    };
    TickType_t last_sample = xTaskGetTickCount();

    for (;;) {
        if (sensor == NULL) {
            const esp_err_t error = sht3x_find(bus, &sensor, &sensor_address);
            if (error != ESP_OK) {
                ESP_LOGW(TAG, "SHT3x probe 0x44/0x45 failed: %s", esp_err_to_name(error));
                xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
                continue;
            }
            ESP_LOGI(TAG, "SHT3x at 0x%02X, SDA=GPIO6 SCL=GPIO7", (unsigned)sensor_address);
        }

        uint8_t sample[WSN_SAMPLE_SIZE];
        const esp_err_t error = sht3x_read(sensor, sample);
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "SHT3x read failed: %s", esp_err_to_name(error));
            ESP_ERROR_CHECK(i2c_master_bus_rm_device(sensor));
            sensor = NULL;
            xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
            continue;
        }
        ++seq;

        const EventBits_t state = xEventGroupWaitBits(
            wifi_state, WIFI_READY_BIT, pdFALSE, pdTRUE,
            pdMS_TO_TICKS(WIFI_WAIT_MS));

        if (state & WIFI_READY_BIT) {
            const bool ack_ok = send_sample_2hop(&destination, sample, run, seq, &stats);
            if (ack_ok) {
                wsn_led_blink(0, 32, 0, 120); /* Xanh lá: gửi & nhận ACK OK */
            } else {
                wsn_led_blink(32, 0, 0, 120); /* Đỏ: mất ACK / lỗi gửi */
            }
        } else {
            stats.tx_total++;
            ESP_LOGW(TAG, "T3 NODE_SKIP src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " reason=no_relay_wifi", (unsigned)NODE_ID, run, seq);
            wsn_led_blink(32, 0, 0, 120);     /* Đỏ: chưa kết nối Wi-Fi Relay */
        }

        if (TEST_TX_COUNT > 0) {
            if (count_tx > 0) {
                count_tx--;
            }
            if (count_tx == 0) {
                send_stop_and_summarize(&destination, run, &stats);
                for (;;) {
                    vTaskDelay(pdMS_TO_TICKS(10000));
                }
            }
        }

        xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
    }
}
