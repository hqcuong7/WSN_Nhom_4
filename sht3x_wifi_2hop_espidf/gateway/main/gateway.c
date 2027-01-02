#include <errno.h>
#include <inttypes.h>
#include <string.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "nvs_flash.h"
#include "wsn_link.h"

static const char *TAG = "GATEWAY";
static wsn_dedup_table_t dedup_table;
static wsn_rx_stats_table_t rx_stats_table;
static struct sockaddr_in dashboard_addr;
static bool has_dashboard = false;

static void start_wifi_ap(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *netif = esp_netif_create_default_wifi_ap();
    ESP_ERROR_CHECK(netif ? ESP_OK : ESP_FAIL);

    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    wifi_config_t access_point = {
        .ap = {
            .ssid = WSN_GW_SSID,
            .ssid_len = sizeof(WSN_GW_SSID) - 1,
            .password = WSN_GW_PASSWORD,
            .channel = WSN_WIFI_CHANNEL,
            .max_connection = WSN_MAX_NODES,
            .authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &access_point));
    ESP_ERROR_CHECK(esp_wifi_start());
    const esp_err_t ps_err = esp_wifi_set_ps(WIFI_PS_NONE);
    if (ps_err != ESP_OK) {
        ESP_LOGW(TAG, "esp_wifi_set_ps(WIFI_PS_NONE) skipped: %s", esp_err_to_name(ps_err));
    }

    esp_netif_ip_info_t ip;
    ESP_ERROR_CHECK(esp_netif_get_ip_info(netif, &ip));
    ESP_LOGI(TAG, "SoftAP %s (2-hop GW) | ch=%d | IP=" IPSTR " | UDP port=%d",
             WSN_GW_SSID, WSN_WIFI_CHANNEL, IP2STR(&ip.ip), WSN_UDP_PORT);
}

static void handle_stop_packet(int socket_fd, const uint8_t *packet,
                               const struct sockaddr_in *from, socklen_t from_length)
{
    const uint8_t src_id      = packet[WSN_OFF_SRC_ID];
    const uint8_t sender_id   = packet[WSN_OFF_SENDER_ID];
    const uint8_t hop_count   = packet[WSN_OFF_HOP_COUNT];
    const uint32_t run        = wsn_read_u32(packet + WSN_OFF_RUN);
    const uint32_t tx_total   = wsn_read_u32(packet + WSN_STOP_OFF_TX_TOTAL);
    const uint32_t ack_ok     = wsn_read_u32(packet + WSN_STOP_OFF_ACK_OK);
    const uint32_t rtt_avg_us = wsn_read_u32(packet + WSN_STOP_OFF_RTT_AVG_US);
    const uint32_t rtt_min_us = wsn_read_u32(packet + WSN_STOP_OFF_RTT_MIN_US);
    const uint32_t rtt_max_us = wsn_read_u32(packet + WSN_STOP_OFF_RTT_MAX_US);
    const int8_t rssi_avg     = (int8_t)packet[WSN_STOP_OFF_RSSI_AVG];

    uint8_t stop_ack[WSN_STOP_ACK_SIZE];
    memcpy(stop_ack, packet, sizeof(stop_ack));
    stop_ack[WSN_OFF_TYPE] = WSN_PKT_STOP_ACK;
    sendto(socket_fd, stop_ack, sizeof(stop_ack), 0,
           (const struct sockaddr *)from, from_length);

    bool already_stopped = false;
    const uint32_t count_rx = wsn_rx_stats_on_stop(&rx_stats_table, src_id, run, &already_stopped);
    if (already_stopped) {
        return;
    }

    if (has_dashboard) {
        sendto(socket_fd, packet, WSN_STOP_SIZE, 0,
               (const struct sockaddr *)&dashboard_addr, sizeof(dashboard_addr));
    }

    const double pdr = tx_total > 0 ? (100.0 * count_rx / tx_total) : 0.0;
    const double plr = tx_total > 0 ? (100.0 * (tx_total > count_rx ? tx_total - count_rx : 0) / tx_total) : 0.0;
    char src_str[12], snd_str[12];

    ESP_LOGI(TAG, "============================================================");
    ESP_LOGI(TAG, "T3 GW_SUMMARY src=%s sender=%s hop=%u run=%08" PRIx32,
             wsn_format_addr(src_id, src_str), wsn_format_addr(sender_id, snd_str),
             (unsigned)hop_count, run);
    ESP_LOGI(TAG, "  M=%" PRIu32 " | count_rx=%" PRIu32 " | PDR=%.2f%% | PLR=%.2f%% | ACK_OK=%" PRIu32,
             tx_total, count_rx, pdr, plr, ack_ok);
    ESP_LOGI(TAG, "  RTT_ms(min/avg/max)=%.3f / %.3f / %.3f | RSSI_avg=%d dBm",
             rtt_min_us / 1000.0, rtt_avg_us / 1000.0, rtt_max_us / 1000.0, (int)rssi_avg);
    ESP_LOGI(TAG, "============================================================");
}

static void receive_samples(int socket_fd)
{
    const size_t hello_len = sizeof(WSN_DASHBOARD_HELLO) - 1;

    for (;;) {
        uint8_t packet[40];
        struct sockaddr_in from = {0};
        socklen_t from_length = sizeof(from);

        const ssize_t n = recvfrom(socket_fd, packet, sizeof(packet), 0,
                                   (struct sockaddr *)&from, &from_length);
        if (n < 0) {
            ESP_LOGW(TAG, "recvfrom: errno=%d", errno);
            return;
        }
        if (n == (ssize_t)hello_len && memcmp(packet, WSN_DASHBOARD_HELLO, hello_len) == 0) {
            const bool changed = !has_dashboard ||
                                 dashboard_addr.sin_addr.s_addr != from.sin_addr.s_addr ||
                                 dashboard_addr.sin_port != from.sin_port;
            dashboard_addr = from;
            has_dashboard = true;
            if (changed) {
                char ip_str[INET_ADDRSTRLEN] = {0};
                inet_ntoa_r(from.sin_addr, ip_str, sizeof(ip_str));
                ESP_LOGI(TAG, "Dashboard registered: %s:%u", ip_str, (unsigned)ntohs(from.sin_port));
            }
            continue;
        }
        if (n == WSN_STOP_SIZE && packet[WSN_OFF_TYPE] == WSN_PKT_STOP) {
            handle_stop_packet(socket_fd, packet, &from, from_length);
            continue;
        }
        if (n != WSN_DATA_SIZE ||
            packet[WSN_OFF_TYPE] != WSN_PKT_DATA ||
            packet[WSN_OFF_DEST_ID] != WSN_GATEWAY_ID ||
            packet[WSN_OFF_PAYLOAD_LEN] != WSN_SAMPLE_SIZE ||
            !wsn_addr_is_valid_node(packet[WSN_OFF_SRC_ID])) {
            ESP_LOGW(TAG, "Ignoring invalid/unauthorized packet, bytes=%d", (int)n);
            continue;
        }

        const uint8_t src_id       = packet[WSN_OFF_SRC_ID];
        const uint8_t sender_id    = packet[WSN_OFF_SENDER_ID];
        const uint8_t hop_count    = packet[WSN_OFF_HOP_COUNT];
        const uint32_t run         = wsn_read_u32(packet + WSN_OFF_RUN);
        const uint32_t seq         = wsn_read_u32(packet + WSN_OFF_SEQ);
        const uint32_t ts_ms       = wsn_read_u32(packet + WSN_OFF_TIMESTAMP_MS);
        const uint8_t *sample      = packet + WSN_OFF_SAMPLE;
        const int8_t rssi_dbm      = (int8_t)packet[WSN_OFF_RSSI_DBM];
        const uint32_t prev_rtt_us = wsn_read_u32(packet + WSN_OFF_PREV_RTT_US);

        /* Trả ACK ngay về Relay (hoặc nút gửi trực tiếp) trước khi in log. */
        uint8_t ack[WSN_ACK_SIZE];
        memcpy(ack, packet, sizeof(ack));
        ack[WSN_OFF_TYPE] = WSN_PKT_ACK;

        const ssize_t ack_size = sendto(socket_fd, ack, sizeof(ack), 0,
                                        (struct sockaddr *)&from, from_length);
        const int ack_error = ack_size < 0 ? errno : 0;

        char src_str[12], snd_str[12];
        wsn_format_addr(src_id, src_str);
        wsn_format_addr(sender_id, snd_str);

        if (wsn_dedup_is_duplicate(&dedup_table, src_id, run, seq)) {
            ESP_LOGW(TAG, "T3 GW_DUP src=%s sender=%s hop=%u run=%08" PRIx32 " seq=%" PRIu32,
                     src_str, snd_str, (unsigned)hop_count, run, seq);
        } else {
            wsn_dedup_record(&dedup_table, src_id, run, seq);
            const uint32_t count_rx = wsn_rx_stats_on_data(&rx_stats_table, src_id, run);
            if (has_dashboard) {
                sendto(socket_fd, packet, WSN_DATA_SIZE, 0,
                       (const struct sockaddr *)&dashboard_addr, sizeof(dashboard_addr));
            }
            ESP_LOGI(TAG, "T3 GW_RX src=%s sender=%s hop=%u run=%08" PRIx32 " seq=%" PRIu32
                     " rx=%" PRIu32 " rssi=%d prev_rtt_us=%" PRIu32 " ts_ms=%" PRIu32
                     " | T=%.2f C | RH=%.2f %%",
                     src_str, snd_str, (unsigned)hop_count,
                     run, seq, count_rx, (int)rssi_dbm, prev_rtt_us, ts_ms,
                     wsn_temperature_c(sample), wsn_humidity_rh(sample));
        }

        if (ack_size != (ssize_t)sizeof(ack)) {
            ESP_LOGW(TAG, "T3 GW_ACK_FAIL src=%u run=%08" PRIx32 " seq=%" PRIu32
                     " errno=%d", (unsigned)src_id, run, seq, ack_error);
        }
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
    start_wifi_ap();

    const struct sockaddr_in listen_address = {
        .sin_family = AF_INET,
        .sin_port = htons(WSN_UDP_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };
    for (;;) {
        const int socket_fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (socket_fd < 0) {
            ESP_LOGE(TAG, "socket: errno=%d", errno);
        } else {
            if (bind(socket_fd, (const struct sockaddr *)&listen_address, sizeof(listen_address)) == 0) {
                receive_samples(socket_fd);
            } else {
                ESP_LOGE(TAG, "bind: errno=%d", errno);
            }
            close(socket_fd);
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
