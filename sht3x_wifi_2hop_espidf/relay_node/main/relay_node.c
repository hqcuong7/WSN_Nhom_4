#include <errno.h>
#include <inttypes.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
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

#define RELAY_ID            WSN_ADDR_MAKE(CONFIG_WSN_RELAY_INDEX, 0)
#define SAMPLE_PERIOD_MS    CONFIG_WSN_SAMPLE_PERIOD_MS
#define MAX_RETRIES         CONFIG_WSN_MAX_RETRIES
#define SELF_ACK_TIMEOUT_MS 1000
#define FWD_ACK_TIMEOUT_MS  500
#define WIFI_WAIT_MS        5000
#define WIFI_READY_BIT      BIT0

static const char *TAG = "WSN_RELAY";
static EventGroupHandle_t wifi_state;
static struct sockaddr_in gw_addr;

static void handle_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(wifi_state, WIFI_READY_BIT);
        const esp_err_t error = esp_wifi_connect();
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "STA connect to GW failed: %s", esp_err_to_name(error));
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        char id_str[12];
        xEventGroupSetBits(wifi_state, WIFI_READY_BIT);
        ESP_LOGI(TAG, "STA ready (to GW) | relay=%s (0x%02X) | STA_IP=" IPSTR,
                 wsn_format_addr(RELAY_ID, id_str), (unsigned)RELAY_ID,
                 IP2STR(&event->ip_info.ip));
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STACONNECTED) {
        const wifi_event_ap_staconnected_t *event = data;
        ESP_LOGI(TAG, "Child node joined SoftAP: MAC=" MACSTR " aid=%d",
                 MAC2STR(event->mac), event->aid);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STADISCONNECTED) {
        const wifi_event_ap_stadisconnected_t *event = data;
        ESP_LOGW(TAG, "Child node left SoftAP: MAC=" MACSTR " aid=%d",
                 MAC2STR(event->mac), event->aid);
    }
}

static void start_wifi_apsta(void)
{
    wifi_state = xEventGroupCreate();
    ESP_ERROR_CHECK(wifi_state ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    esp_netif_t *ap_netif  = esp_netif_create_default_wifi_ap();
    ESP_ERROR_CHECK((sta_netif && ap_netif) ? ESP_OK : ESP_FAIL);

    /* Tách subnet SoftAP của Relay sang 192.168.5.1/24 để không trùng 192.168.4.0/24 của GW. */
    esp_netif_ip_info_t ap_ip = {0};
    esp_netif_set_ip4_addr(&ap_ip.ip, WSN_RELAY_IP_A, WSN_RELAY_IP_B, WSN_RELAY_IP_C, WSN_RELAY_IP_D);
    esp_netif_set_ip4_addr(&ap_ip.gw, WSN_RELAY_IP_A, WSN_RELAY_IP_B, WSN_RELAY_IP_C, WSN_RELAY_IP_D);
    esp_netif_set_ip4_addr(&ap_ip.netmask, 255, 255, 255, 0);
    ESP_ERROR_CHECK(esp_netif_dhcps_stop(ap_netif));
    ESP_ERROR_CHECK(esp_netif_set_ip_info(ap_netif, &ap_ip));
    ESP_ERROR_CHECK(esp_netif_dhcps_start(ap_netif));

    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, handle_wifi_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, handle_wifi_event, NULL));

    wifi_config_t sta_cfg = {
        .sta = {
            .ssid = WSN_GW_SSID,
            .password = WSN_GW_PASSWORD,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    wifi_config_t ap_cfg = {
        .ap = {
            .ssid = WSN_RELAY_SSID,
            .ssid_len = sizeof(WSN_RELAY_SSID) - 1,
            .password = WSN_RELAY_PASSWORD,
            .channel = WSN_WIFI_CHANNEL,
            .max_connection = WSN_MAX_NODES,
            .authmode = WIFI_AUTH_WPA2_PSK,
        },
    };

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_cfg));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_cfg));
    ESP_ERROR_CHECK(esp_wifi_start());

    char id_str[12];
    ESP_LOGI(TAG, "Relay %s (0x%02X) started | STA->%s | SoftAP=%s (ch=%d, IP=%s) | UDP=%d",
             wsn_format_addr(RELAY_ID, id_str), (unsigned)RELAY_ID,
             WSN_GW_SSID, WSN_RELAY_SSID,
             WSN_WIFI_CHANNEL, WSN_RELAY_IP, WSN_UDP_PORT);
}

static bool forward_packet_to_gw(const uint8_t *packet, size_t pkt_len,
                                 uint8_t expected_ack_type, size_t expected_ack_len,
                                 uint8_t *ack_out, int64_t *gw_rtt_us)
{
    const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0) {
        return false;
    }

    const struct timeval timeout = {
        .tv_sec = FWD_ACK_TIMEOUT_MS / 1000,
        .tv_usec = (FWD_ACK_TIMEOUT_MS % 1000) * 1000,
    };
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
        connect(fd, (const struct sockaddr *)&gw_addr, sizeof(gw_addr)) < 0) {
        close(fd);
        return false;
    }

    const int64_t sent_us = esp_timer_get_time();
    if (send(fd, packet, pkt_len, 0) != (ssize_t)pkt_len) {
        close(fd);
        return false;
    }

    uint8_t rx_ack[16];
    const ssize_t n = recv(fd, rx_ack, sizeof(rx_ack), 0);
    const int64_t received_us = esp_timer_get_time();
    close(fd);

    if (n == (ssize_t)expected_ack_len &&
        rx_ack[WSN_OFF_TYPE] == expected_ack_type &&
        rx_ack[WSN_OFF_SRC_ID] == packet[WSN_OFF_SRC_ID] &&
        wsn_read_u32(rx_ack + WSN_OFF_RUN) == wsn_read_u32(packet + WSN_OFF_RUN)) {
        if (expected_ack_type == WSN_PKT_ACK &&
            wsn_read_u32(rx_ack + WSN_OFF_SEQ) != wsn_read_u32(packet + WSN_OFF_SEQ)) {
            return false;
        }
        memcpy(ack_out, rx_ack, expected_ack_len);
        if (gw_rtt_us) {
            *gw_rtt_us = received_us - sent_us;
        }
        return true;
    }
    return false;
}

static void relay_forward_task(void *arg)
{
    (void)arg;
    static wsn_dedup_table_t relay_dedup;

    const struct sockaddr_in listen_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(WSN_UDP_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };

    for (;;) {
        const int server_fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (server_fd < 0) {
            ESP_LOGE(TAG, "forward socket: errno=%d", errno);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }
        if (bind(server_fd, (const struct sockaddr *)&listen_addr, sizeof(listen_addr)) != 0) {
            ESP_LOGE(TAG, "forward bind: errno=%d", errno);
            close(server_fd);
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        for (;;) {
            uint8_t packet[40];
            struct sockaddr_in from = {0};
            socklen_t from_len = sizeof(from);

            const ssize_t n = recvfrom(server_fd, packet, sizeof(packet), 0,
                                       (struct sockaddr *)&from, &from_len);
            if (n < 0) {
                ESP_LOGW(TAG, "forward recvfrom: errno=%d", errno);
                break;
            }

            /* Chuyển tiếp gói STOP (30 bytes) từ nút lá thuộc nhánh 1.X.Y lên Gateway. */
            if (n == WSN_STOP_SIZE && packet[WSN_OFF_TYPE] == WSN_PKT_STOP &&
                packet[WSN_OFF_DEST_ID] == WSN_GATEWAY_ID) {
                const uint8_t src_id      = packet[WSN_OFF_SRC_ID];
                const uint8_t prev_sender = packet[WSN_OFF_SENDER_ID];
                const uint8_t hop_in      = packet[WSN_OFF_HOP_COUNT];
                const uint32_t run        = wsn_read_u32(packet + WSN_OFF_RUN);

                if (!wsn_addr_is_child_of_relay(src_id, RELAY_ID)) {
                    ESP_LOGW(TAG, "T3 RELAY_REJECT_STOP src=0x%02X reason=unauthorized_branch",
                             (unsigned)src_id);
                    continue;
                }
                if (hop_in >= WSN_MAX_HOPS || (xEventGroupGetBits(wifi_state) & WIFI_READY_BIT) == 0) {
                    continue;
                }
                packet[WSN_OFF_SENDER_ID] = RELAY_ID;
                packet[WSN_OFF_HOP_COUNT] = (uint8_t)(hop_in + 1);

                uint8_t stop_ack[WSN_STOP_ACK_SIZE];
                if (forward_packet_to_gw(packet, WSN_STOP_SIZE,
                                         WSN_PKT_STOP_ACK, WSN_STOP_ACK_SIZE,
                                         stop_ack, NULL)) {
                    sendto(server_fd, stop_ack, sizeof(stop_ack), 0,
                           (struct sockaddr *)&from, from_len);
                    char s_str[12], p_str[12], r_str[12];
                    ESP_LOGI(TAG, "T3 RELAY_FWD_STOP src=%s sender=%s->%s hop=%u run=%08" PRIx32,
                             wsn_format_addr(src_id, s_str), wsn_format_addr(prev_sender, p_str),
                             wsn_format_addr(RELAY_ID, r_str),
                             (unsigned)packet[WSN_OFF_HOP_COUNT], run);
                }
                continue;
            }

            if (n != WSN_DATA_SIZE ||
                packet[WSN_OFF_TYPE] != WSN_PKT_DATA ||
                packet[WSN_OFF_DEST_ID] != WSN_GATEWAY_ID ||
                packet[WSN_OFF_PAYLOAD_LEN] != WSN_SAMPLE_SIZE) {
                ESP_LOGW(TAG, "RELAY_IGNORE invalid packet bytes=%d", (int)n);
                continue;
            }

            const uint8_t src_id      = packet[WSN_OFF_SRC_ID];
            const uint8_t prev_sender = packet[WSN_OFF_SENDER_ID];
            const uint8_t hop_in      = packet[WSN_OFF_HOP_COUNT];
            const uint32_t run        = wsn_read_u32(packet + WSN_OFF_RUN);
            const uint32_t seq        = wsn_read_u32(packet + WSN_OFF_SEQ);

            char s_str[12], p_str[12], r_str[12];
            wsn_format_addr(src_id, s_str);
            wsn_format_addr(prev_sender, p_str);
            wsn_format_addr(RELAY_ID, r_str);

            /* Private network check: chỉ chuyển tiếp nút con thuộc nhánh 1.X.Y của Relay này. */
            if (!wsn_addr_is_child_of_relay(src_id, RELAY_ID)) {
                ESP_LOGW(TAG, "T3 RELAY_REJECT src=%s (0x%02X) reason=unauthorized_branch",
                         s_str, (unsigned)src_id);
                continue;
            }

            if (hop_in >= WSN_MAX_HOPS) {
                ESP_LOGW(TAG, "T3 RELAY_DROP src=%s seq=%" PRIu32 " reason=max_hops hop=%u",
                         s_str, seq, (unsigned)hop_in);
                continue;
            }

            /* Cập nhật sender_id và tăng hop_count cho chặng chuyển tiếp. */
            packet[WSN_OFF_SENDER_ID] = RELAY_ID;
            packet[WSN_OFF_HOP_COUNT] = (uint8_t)(hop_in + 1);

            /* Chống trùng lặp (FR-03): không forward lại nhưng vẫn trả ACK cho nút con. */
            if (wsn_dedup_is_duplicate(&relay_dedup, src_id, run, seq)) {
                uint8_t dup_ack[WSN_ACK_SIZE];
                memcpy(dup_ack, packet, sizeof(dup_ack));
                dup_ack[WSN_OFF_TYPE] = WSN_PKT_ACK;
                sendto(server_fd, dup_ack, sizeof(dup_ack), 0,
                       (struct sockaddr *)&from, from_len);
                ESP_LOGW(TAG, "T3 RELAY_DUP src=%s sender=%s->%s hop=%u run=%08" PRIx32 " seq=%" PRIu32,
                         s_str, p_str, r_str, (unsigned)packet[WSN_OFF_HOP_COUNT], run, seq);
                continue;
            }

            if ((xEventGroupGetBits(wifi_state) & WIFI_READY_BIT) == 0) {
                ESP_LOGW(TAG, "T3 RELAY_DROP src=%s run=%08" PRIx32 " seq=%" PRIu32
                         " reason=no_gw_wifi", s_str, run, seq);
                continue;
            }

            uint8_t gw_ack[WSN_ACK_SIZE];
            int64_t gw_rtt_us = 0;
            if (forward_packet_to_gw(packet, WSN_DATA_SIZE,
                                     WSN_PKT_ACK, WSN_ACK_SIZE,
                                     gw_ack, &gw_rtt_us)) {
                wsn_dedup_record(&relay_dedup, src_id, run, seq);
                sendto(server_fd, gw_ack, sizeof(gw_ack), 0,
                       (struct sockaddr *)&from, from_len);
                ESP_LOGI(TAG, "T3 RELAY_FWD_OK src=%s sender=%s->%s hop=%u run=%08" PRIx32
                         " seq=%" PRIu32 " gw_rtt_us=%" PRId64,
                         s_str, p_str, r_str, (unsigned)packet[WSN_OFF_HOP_COUNT], run, seq, gw_rtt_us);
            } else {
                ESP_LOGW(TAG, "T3 RELAY_FWD_TIMEOUT src=%s sender=%s->%s hop=%u run=%08" PRIx32
                         " seq=%" PRIu32,
                         s_str, p_str, r_str, (unsigned)packet[WSN_OFF_HOP_COUNT], run, seq);
            }
        }
        close(server_fd);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

static void send_self_sample(const uint8_t sample[WSN_SAMPLE_SIZE], uint32_t run,
                             uint32_t seq, uint32_t *last_rtt_us)
{
    const uint32_t ts_ms = (uint32_t)(esp_timer_get_time() / 1000);
    int rssi_int = 0;
    const bool has_rssi = esp_wifi_sta_get_rssi(&rssi_int) == ESP_OK;
    const int8_t rssi_byte = has_rssi ? (int8_t)rssi_int : WSN_RSSI_NA;

    uint8_t packet[WSN_DATA_SIZE] = {0};
    packet[WSN_OFF_TYPE]        = WSN_PKT_DATA;
    packet[WSN_OFF_SRC_ID]      = RELAY_ID;
    packet[WSN_OFF_SENDER_ID]   = RELAY_ID;
    packet[WSN_OFF_DEST_ID]     = WSN_GATEWAY_ID;
    packet[WSN_OFF_HOP_COUNT]   = 1;
    wsn_write_u32(packet + WSN_OFF_RUN, run);
    wsn_write_u32(packet + WSN_OFF_SEQ, seq);
    wsn_write_u32(packet + WSN_OFF_TIMESTAMP_MS, ts_ms);
    packet[WSN_OFF_PAYLOAD_LEN] = WSN_SAMPLE_SIZE;
    memcpy(packet + WSN_OFF_SAMPLE, sample, WSN_SAMPLE_SIZE);
    packet[WSN_OFF_RSSI_DBM]    = (uint8_t)rssi_byte;
    wsn_write_u32(packet + WSN_OFF_PREV_RTT_US, *last_rtt_us);

    for (int attempt = 1; attempt <= MAX_RETRIES + 1; ++attempt) {
        const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (fd < 0) {
            return;
        }
        const struct timeval timeout = {
            .tv_sec = SELF_ACK_TIMEOUT_MS / 1000,
            .tv_usec = (SELF_ACK_TIMEOUT_MS % 1000) * 1000,
        };
        if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
            connect(fd, (const struct sockaddr *)&gw_addr, sizeof(gw_addr)) < 0) {
            close(fd);
            return;
        }

        const int64_t sent_us = esp_timer_get_time();
        if (send(fd, packet, sizeof(packet), 0) != (ssize_t)sizeof(packet)) {
            close(fd);
            continue;
        }

        uint8_t ack[WSN_ACK_SIZE + 1];
        const ssize_t n = recv(fd, ack, sizeof(ack), 0);
        const int64_t received_us = esp_timer_get_time();
        close(fd);

        char r_str[12];
        wsn_format_addr(RELAY_ID, r_str);
        if (has_rssi) {
            ESP_LOGI(TAG, "T3 RELAY_SELF_TX src=%s hop=1 run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=%d",
                     r_str, run, seq, attempt, rssi_int);
        } else {
            ESP_LOGI(TAG, "T3 RELAY_SELF_TX src=%s hop=1 run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rssi_dbm=NA",
                     r_str, run, seq, attempt);
        }

        if (n == WSN_ACK_SIZE && ack[WSN_OFF_TYPE] == WSN_PKT_ACK &&
            ack[WSN_OFF_SRC_ID] == RELAY_ID &&
            wsn_read_u32(ack + WSN_OFF_RUN) == run &&
            wsn_read_u32(ack + WSN_OFF_SEQ) == seq) {
            *last_rtt_us = (uint32_t)(received_us - sent_us);
            ESP_LOGI(TAG, "T3 RELAY_SELF_ACK src=%s hop=1 run=%08" PRIx32 " seq=%" PRIu32
                     " attempt=%d rtt_us=%" PRIu32,
                     r_str, run, seq, attempt, *last_rtt_us);
            return;
        }
        ESP_LOGW(TAG, "T3 RELAY_SELF_TIMEOUT src=%s run=%08" PRIx32 " seq=%" PRIu32
                 " attempt=%d", r_str, run, seq, attempt);
    }
}

void app_main(void)
{
    esp_err_t nvs_error = nvs_flash_init();
    if (nvs_error == ESP_ERR_NVS_NO_FREE_PAGES || nvs_error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nvs_error = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nvs_error);

    gw_addr.sin_family = AF_INET;
    gw_addr.sin_port = htons(WSN_UDP_PORT);
    gw_addr.sin_addr.s_addr = inet_addr(WSN_GW_IP);

    start_wifi_apsta();

    BaseType_t ok = xTaskCreate(relay_forward_task, "relay_fwd", 4096, NULL, 5, NULL);
    ESP_ERROR_CHECK(ok == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);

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
    const uint32_t run = esp_random();
    uint32_t seq = 0;
    uint32_t last_rtt_us = 0;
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
            send_self_sample(sample, run, seq, &last_rtt_us);
        } else {
            ESP_LOGW(TAG, "T3 RELAY_SELF_SKIP src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " reason=no_gw_wifi", (unsigned)RELAY_ID, run, seq);
        }
        xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
    }
}
