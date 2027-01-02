#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

#include "esp_attr.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_sleep.h"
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

#ifdef CONFIG_WSN_AUTO_FAILOVER
#define FAILOVER_MISS_THRESHOLD  CONFIG_WSN_FAILOVER_MISS_THRESHOLD
#define FAILBACK_CHECK_INTERVAL  CONFIG_WSN_FAILBACK_CHECK_INTERVAL
#define FAILBACK_MIN_RSSI_DBM    (-85)
#define MAX_SCAN_APS             12
#endif

#define RTC_STATE_MAGIC  0x57534E37u /* "WSN7" */

static const char *TAG = "LEAF_NODE";
static EventGroupHandle_t wifi_state;
static volatile bool s_wifi_scanning = false;

static char s_primary_ssid[32];
static char s_active_ssid[32];
static bool s_active_is_gw = false;
static bool s_on_backup_route = false;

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

#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
/* Lưu trạng thái phiên đo qua các chu kỳ Deep Sleep (giữ nguyên run, seq, stats). */
static RTC_DATA_ATTR uint32_t   s_rtc_magic;
static RTC_DATA_ATTR uint32_t   s_rtc_run;
static RTC_DATA_ATTR uint32_t   s_rtc_seq;
static RTC_DATA_ATTR uint32_t   s_rtc_count_tx;
static RTC_DATA_ATTR tx_stats_t s_rtc_stats;
#endif

static void get_active_destination(struct sockaddr_in *dest)
{
    memset(dest, 0, sizeof(*dest));
    dest->sin_family = AF_INET;
    dest->sin_port = htons(WSN_UDP_PORT);
    dest->sin_addr.s_addr = inet_addr(s_active_is_gw ? WSN_GW_IP : WSN_RELAY_IP);
}

static void handle_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(wifi_state, WIFI_READY_BIT);
        if (s_wifi_scanning) {
            return;
        }
        const esp_err_t error = esp_wifi_connect();
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "Wi-Fi connect to %s failed: %s", s_active_ssid, esp_err_to_name(error));
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        char id_str[12];
        xEventGroupSetBits(wifi_state, WIFI_READY_BIT);
        ESP_LOGI(TAG, "Wi-Fi ready | node=%s (0x%02X) | parent=%s (%s) | IP=" IPSTR,
                 wsn_format_addr(NODE_ID, id_str), (unsigned)NODE_ID,
                 s_active_ssid, s_active_is_gw ? "1-hop GW" : "2-hop Relay",
                 IP2STR(&event->ip_info.ip));
    }
}

static void configure_sta_target(const char *ssid, bool is_gw)
{
    wifi_config_t station = {
        .sta = {
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    strncpy((char *)station.sta.ssid, ssid, sizeof(station.sta.ssid) - 1);
    strncpy((char *)station.sta.password, is_gw ? WSN_GW_PASSWORD : WSN_RELAY_PASSWORD,
            sizeof(station.sta.password) - 1);

    strncpy(s_active_ssid, ssid, sizeof(s_active_ssid) - 1);
    s_active_ssid[sizeof(s_active_ssid) - 1] = '\0';
    s_active_is_gw = is_gw;
    s_on_backup_route = (strcmp(s_active_ssid, s_primary_ssid) != 0);

    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &station));
}

static void start_wifi_station(void)
{
    snprintf(s_primary_ssid, sizeof(s_primary_ssid), "WSN-RELAY-%d", CONFIG_WSN_PARENT_RELAY_INDEX);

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

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    configure_sta_target(s_primary_ssid, false);
    ESP_ERROR_CHECK(esp_wifi_start());

    char id_str[12];
    ESP_LOGI(TAG, "Leaf node %s (0x%02X) connecting to %s (M=%" PRIu32 ", failover=%s, deepsleep=%s)",
             wsn_format_addr(NODE_ID, id_str), (unsigned)NODE_ID, s_primary_ssid, TEST_TX_COUNT,
#ifdef CONFIG_WSN_AUTO_FAILOVER
             "ON",
#else
             "OFF",
#endif
#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
             "ON"
#else
             "OFF"
#endif
    );
}

#ifdef CONFIG_WSN_AUTO_FAILOVER
/**
 * Quét Wi-Fi trên kênh WSN_WIFI_CHANNEL và chọn nút cha tốt nhất theo thứ tự ưu tiên:
 *   1) Relay cha gốc WSN-RELAY-<PARENT_RELAY_INDEX> (nếu only_check_primary == true hoặc thấy tín hiệu)
 *   2) Relay dự phòng WSN-RELAY-* có RSSI mạnh nhất
 *   3) Gateway trực tiếp WSN-GW (fallback 1-hop)
 * Trả về true nếu đã đổi sang tuyến mới.
 */
static bool scan_and_select_parent(bool only_check_primary)
{
    s_wifi_scanning = true;
    xEventGroupClearBits(wifi_state, WIFI_READY_BIT);
    esp_wifi_disconnect();
    vTaskDelay(pdMS_TO_TICKS(80));

    const wifi_scan_config_t scan_cfg = {
        .ssid = NULL,
        .bssid = NULL,
        .channel = WSN_WIFI_CHANNEL,
        .show_hidden = false,
        .scan_type = WIFI_SCAN_TYPE_ACTIVE,
        .scan_time.active.min = 60,
        .scan_time.active.max = 120,
    };

    esp_err_t err = esp_wifi_scan_start(&scan_cfg, true);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "T6 SCAN_FAIL err=%s", esp_err_to_name(err));
        s_wifi_scanning = false;
        esp_wifi_connect();
        return false;
    }

    uint16_t ap_count = MAX_SCAN_APS;
    wifi_ap_record_t aps[MAX_SCAN_APS];
    err = esp_wifi_scan_get_ap_records(&ap_count, aps);
    if (err != ESP_OK) {
        ap_count = 0;
    }

    bool found_primary = false;
    int8_t primary_rssi = -127;

    bool found_backup_relay = false;
    char best_relay_ssid[32] = {0};
    int8_t best_relay_rssi = -127;

    bool found_gw = false;
    int8_t gw_rssi = -127;

    for (uint16_t i = 0; i < ap_count; ++i) {
        const char *ssid = (const char *)aps[i].ssid;
        if (strcmp(ssid, s_primary_ssid) == 0) {
            if (!found_primary || aps[i].rssi > primary_rssi) {
                found_primary = true;
                primary_rssi = aps[i].rssi;
            }
        } else if (strncmp(ssid, "WSN-RELAY-", 10) == 0) {
            if (!found_backup_relay || aps[i].rssi > best_relay_rssi) {
                found_backup_relay = true;
                best_relay_rssi = aps[i].rssi;
                strncpy(best_relay_ssid, ssid, sizeof(best_relay_ssid) - 1);
                best_relay_ssid[sizeof(best_relay_ssid) - 1] = '\0';
            }
        } else if (strcmp(ssid, WSN_GW_SSID) == 0) {
            if (!found_gw || aps[i].rssi > gw_rssi) {
                found_gw = true;
                gw_rssi = aps[i].rssi;
            }
        }
    }

    char next_ssid[32] = {0};
    bool next_is_gw = false;
    bool switched = false;

    if (only_check_primary) {
        if (found_primary && primary_rssi >= FAILBACK_MIN_RSSI_DBM) {
            strncpy(next_ssid, s_primary_ssid, sizeof(next_ssid) - 1);
            next_is_gw = false;
            ESP_LOGI(TAG, "T6 FAILBACK_TRIGGERED %s -> %s (rssi=%d dBm)",
                     s_active_ssid, next_ssid, (int)primary_rssi);
            configure_sta_target(next_ssid, next_is_gw);
            switched = true;
        } else {
            ESP_LOGI(TAG, "T6 FAILBACK_CHECK primary=%s not ready, staying on %s",
                     s_primary_ssid, s_active_ssid);
        }
    } else {
        if (found_primary && strcmp(s_active_ssid, s_primary_ssid) != 0) {
            strncpy(next_ssid, s_primary_ssid, sizeof(next_ssid) - 1);
            next_is_gw = false;
            ESP_LOGI(TAG, "T6 ROUTE_SELECT primary %s (rssi=%d dBm)", next_ssid, (int)primary_rssi);
        } else if (found_backup_relay) {
            strncpy(next_ssid, best_relay_ssid, sizeof(next_ssid) - 1);
            next_is_gw = false;
            ESP_LOGW(TAG, "T6 FAILOVER_TO_RELAY %s -> %s (rssi=%d dBm)",
                     s_active_ssid, next_ssid, (int)best_relay_rssi);
        } else if (found_gw) {
            strncpy(next_ssid, WSN_GW_SSID, sizeof(next_ssid) - 1);
            next_is_gw = true;
            ESP_LOGW(TAG, "T6 FAILOVER_TO_GW_DIRECT %s -> %s (rssi=%d dBm, 1-hop)",
                     s_active_ssid, next_ssid, (int)gw_rssi);
        } else if (found_primary) {
            strncpy(next_ssid, s_primary_ssid, sizeof(next_ssid) - 1);
            next_is_gw = false;
        }

        if (next_ssid[0] != '\0') {
            switched = (strcmp(next_ssid, s_active_ssid) != 0);
            configure_sta_target(next_ssid, next_is_gw);
        } else {
            ESP_LOGW(TAG, "T6 SCAN_NO_PARENT found on ch=%d", WSN_WIFI_CHANNEL);
        }
    }

    s_wifi_scanning = false;
    esp_wifi_connect();
    return switched;
}
#endif /* CONFIG_WSN_AUTO_FAILOVER */

static bool send_sample_2hop(const struct sockaddr_in *target,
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
    packet[WSN_OFF_HOP_COUNT]   = 1; /* Relay tăng lên 2; nếu failover thẳng GW thì giữ hop=1. */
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
            connect(fd, (const struct sockaddr *)target, sizeof(*target)) < 0) {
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
            ESP_LOGI(TAG, "T3 NODE_TX src=%s parent=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=%d",
                     id_str, s_active_ssid, run, seq, attempt, rssi_int);
        } else {
            ESP_LOGI(TAG, "T3 NODE_TX src=%s parent=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=NA",
                     id_str, s_active_ssid, run, seq, attempt);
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
            ESP_LOGW(TAG, "T3 NODE_ACK_TIMEOUT src=%u parent=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d", (unsigned)NODE_ID, s_active_ssid, run, seq, attempt);
        } else {
            ESP_LOGW(TAG, "T3 NODE_ACK_ERROR src=%u parent=%s run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d bytes=%d errno=%d",
                     (unsigned)NODE_ID, s_active_ssid, run, seq, attempt, (int)n, recv_error);
        }
    }
    return false;
}

static void send_stop_and_summarize(const struct sockaddr_in *target,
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
            connect(fd, (const struct sockaddr *)target, sizeof(*target)) == 0 &&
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

static void blink_tx_status(bool ack_ok)
{
#if defined(CONFIG_WSN_ENABLE_DEEP_SLEEP) && defined(CONFIG_WSN_DEEP_SLEEP_DISABLE_LED)
    (void)ack_ok;
    return;
#else
    if (ack_ok) {
        wsn_led_blink(0, 32, 0, 120); /* Xanh lá: gửi & nhận ACK OK */
    } else {
        wsn_led_blink(32, 0, 0, 120); /* Đỏ: mất ACK / chưa có Wi-Fi */
    }
#endif
}

void app_main(void)
{
    const int64_t boot_us = esp_timer_get_time();

    esp_err_t nvs_error = nvs_flash_init();
    if (nvs_error == ESP_ERR_NVS_NO_FREE_PAGES || nvs_error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nvs_error = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nvs_error);
#if !(defined(CONFIG_WSN_ENABLE_DEEP_SLEEP) && defined(CONFIG_WSN_DEEP_SLEEP_DISABLE_LED))
    wsn_led_init();
#endif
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

    i2c_master_dev_handle_t sensor = NULL;
    uint8_t sensor_address = 0;

    uint32_t run = 0;
    uint32_t seq = 0;
    uint32_t count_tx = TEST_TX_COUNT;
    tx_stats_t stats = {
        .rtt_min_us = UINT32_MAX,
    };

#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
    const esp_sleep_wakeup_cause_t wake_cause = esp_sleep_get_wakeup_cause();
    if (wake_cause == ESP_SLEEP_WAKEUP_TIMER && s_rtc_magic == RTC_STATE_MAGIC) {
        run      = s_rtc_run;
        seq      = s_rtc_seq;
        count_tx = s_rtc_count_tx;
        stats    = s_rtc_stats;
        ESP_LOGI(TAG, "T7 WAKE_TIMER run=%08" PRIx32 " seq=%" PRIu32 " remaining=%" PRIu32,
                 run, seq, count_tx);
    } else {
        run = esp_random();
        s_rtc_magic    = RTC_STATE_MAGIC;
        s_rtc_run      = run;
        s_rtc_seq      = 0;
        s_rtc_count_tx = TEST_TX_COUNT;
        s_rtc_stats    = stats;
        ESP_LOGI(TAG, "T7 COLD_BOOT DeepSleep enabled | period=%d ms | M=%" PRIu32,
                 SAMPLE_PERIOD_MS, TEST_TX_COUNT);
    }
#else
    run = esp_random();
#endif

#ifdef CONFIG_WSN_AUTO_FAILOVER
    int consecutive_miss = 0;
    int backup_pkt_count = 0;
#endif

    TickType_t last_sample = xTaskGetTickCount();

    for (;;) {
        if (sensor == NULL) {
            const esp_err_t error = sht3x_find(bus, &sensor, &sensor_address);
            if (error != ESP_OK) {
                ESP_LOGW(TAG, "SHT3x probe 0x44/0x45 failed: %s", esp_err_to_name(error));
#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
                esp_wifi_stop();
                esp_deep_sleep((uint64_t)SAMPLE_PERIOD_MS * 1000ULL);
#else
                xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
                continue;
#endif
            }
            ESP_LOGI(TAG, "SHT3x at 0x%02X, SDA=GPIO6 SCL=GPIO7", (unsigned)sensor_address);
        }

        uint8_t sample[WSN_SAMPLE_SIZE];
        const esp_err_t error = sht3x_read(sensor, sample);
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "SHT3x read failed: %s", esp_err_to_name(error));
            ESP_ERROR_CHECK(i2c_master_bus_rm_device(sensor));
            sensor = NULL;
#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
            esp_wifi_stop();
            esp_deep_sleep((uint64_t)SAMPLE_PERIOD_MS * 1000ULL);
#else
            xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
            continue;
#endif
        }
        ++seq;

        EventBits_t state = xEventGroupWaitBits(
            wifi_state, WIFI_READY_BIT, pdFALSE, pdTRUE,
            pdMS_TO_TICKS(WIFI_WAIT_MS));

#ifdef CONFIG_WSN_AUTO_FAILOVER
        if ((state & WIFI_READY_BIT) == 0) {
            ESP_LOGW(TAG, "T6 WIFI_LOST parent=%s -> scanning for alternate route...", s_active_ssid);
            scan_and_select_parent(false);
            state = xEventGroupWaitBits(
                wifi_state, WIFI_READY_BIT, pdFALSE, pdTRUE,
                pdMS_TO_TICKS(WIFI_WAIT_MS));
        }
#endif

        struct sockaddr_in destination;
        get_active_destination(&destination);

        bool tx_ok = false;
        if (state & WIFI_READY_BIT) {
            tx_ok = send_sample_2hop(&destination, sample, run, seq, &stats);
            blink_tx_status(tx_ok);
        } else {
            stats.tx_total++;
            ESP_LOGW(TAG, "T3 NODE_SKIP src=%u parent=%s run=%08" PRIx32 " seq=%" PRIu32
                     " reason=no_parent_wifi", (unsigned)NODE_ID, s_active_ssid, run, seq);
            blink_tx_status(false);
        }

#ifdef CONFIG_WSN_AUTO_FAILOVER
        if (tx_ok) {
            consecutive_miss = 0;
            if (s_on_backup_route) {
                backup_pkt_count++;
                if (backup_pkt_count >= FAILBACK_CHECK_INTERVAL) {
                    backup_pkt_count = 0;
                    scan_and_select_parent(true);
                }
            } else {
                backup_pkt_count = 0;
            }
        } else {
            consecutive_miss++;
            if (consecutive_miss >= FAILOVER_MISS_THRESHOLD) {
                consecutive_miss = 0;
                backup_pkt_count = 0;
                ESP_LOGW(TAG, "T6 FAILOVER_THRESHOLD_HIT (%d misses) -> rescanning...",
                         FAILOVER_MISS_THRESHOLD);
                scan_and_select_parent(false);
            }
        }
#endif

        if (TEST_TX_COUNT > 0) {
            if (count_tx > 0) {
                count_tx--;
            }
            if (count_tx == 0) {
                get_active_destination(&destination);
                send_stop_and_summarize(&destination, run, &stats);
#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
                s_rtc_magic = 0;
                esp_wifi_stop();
                ESP_LOGI(TAG, "T7 TEST_DONE entering indefinite Deep Sleep (press RESET for new run).");
                esp_deep_sleep_start();
#else
                for (;;) {
                    vTaskDelay(pdMS_TO_TICKS(10000));
                }
#endif
            }
        }

#ifdef CONFIG_WSN_ENABLE_DEEP_SLEEP
        s_rtc_seq      = seq;
        s_rtc_count_tx = count_tx;
        s_rtc_stats    = stats;

        const int64_t awake_us = esp_timer_get_time() - boot_us;
        const int64_t period_us = (int64_t)SAMPLE_PERIOD_MS * 1000LL;
        int64_t sleep_us = period_us - awake_us;
        if (sleep_us < 500000LL) {
            sleep_us = 500000LL;
        }
        ESP_LOGI(TAG, "T7 SLEEP_ENTER seq=%" PRIu32 " awake_ms=%.1f sleep_ms=%.1f",
                 seq, awake_us / 1000.0, sleep_us / 1000.0);
        esp_wifi_stop();
        esp_deep_sleep((uint64_t)sleep_us);
#else
        xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
#endif
    }
}
