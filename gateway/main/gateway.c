#include <errno.h>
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

#include <inttypes.h>
#include <string.h>

static const char *TAG = "GATEWAY";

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
            .ssid = WSN_WIFI_SSID,
            .ssid_len = sizeof(WSN_WIFI_SSID) - 1,
            .password = WSN_WIFI_PASSWORD,
            .channel = WSN_WIFI_CHANNEL,
            .max_connection = WSN_MAX_NODES,
            .authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &access_point));
    ESP_ERROR_CHECK(esp_wifi_start());

    esp_netif_ip_info_t ip;
    ESP_ERROR_CHECK(esp_netif_get_ip_info(netif, &ip));
    ESP_LOGI(TAG, "SoftAP %s | IP=" IPSTR " | UDP port=%d",
             WSN_WIFI_SSID, IP2STR(&ip.ip), WSN_UDP_PORT);
}

static void receive_samples(int socket_fd)
{
    for (;;) {
        uint8_t packet[WSN_T2_DATA_SIZE + 1];
        struct sockaddr_in from = {0};
        socklen_t from_length = sizeof(from);

        const ssize_t n = recvfrom(socket_fd, packet, sizeof(packet), 0,
                                   (struct sockaddr *)&from, &from_length);
        if (n < 0) {
            ESP_LOGW(TAG, "recvfrom: errno=%d", errno);
            return;
        }
        if (n != WSN_T2_DATA_SIZE || packet[0] != WSN_T2_DATA_TYPE) {
            ESP_LOGW(TAG, "Ignoring invalid T2 packet, bytes=%d", (int)n);
            continue;
        }

        const uint32_t run = wsn_read_u32(packet + WSN_T2_RUN_OFFSET);
        const uint32_t seq = wsn_read_u32(packet + WSN_T2_SEQ_OFFSET);
        const uint8_t *sample = packet + WSN_T2_HEADER_SIZE;

        /* Trả ACK về đúng IP và cổng nguồn trước khi in log. */
        uint8_t ack[WSN_T2_HEADER_SIZE];
        memcpy(ack, packet, sizeof(ack));
        ack[0] = WSN_T2_ACK_TYPE;

        const ssize_t ack_size = sendto(socket_fd, ack, sizeof(ack), 0,
                                       (struct sockaddr *)&from, from_length);
        const int ack_error = ack_size < 0 ? errno : 0;

        ESP_LOGI(TAG, "T2 RX run=%08" PRIx32 " seq=%" PRIu32
                 " | T=%.2f C | RH=%.2f %%",
                 run, seq, wsn_temperature_c(sample), wsn_humidity_rh(sample));

        if (ack_size != (ssize_t)sizeof(ack)) {
            ESP_LOGW(TAG, "T2 ACK_FAIL run=%08" PRIx32 " seq=%" PRIu32
                     " errno=%d", run, seq, ack_error);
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
