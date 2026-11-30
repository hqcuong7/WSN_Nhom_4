#include <errno.h>
#include <unistd.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "nvs_flash.h"
#include "sht3x.h"

#include <inttypes.h>
#include <string.h>
#include <sys/time.h>

#include "esp_random.h"
#include "esp_timer.h"

#define SAMPLE_PERIOD_MS 10000
#define WIFI_WAIT_MS 5000
#define WIFI_READY_BIT BIT0

static const char *TAG = "SHT3X_NODE";
static EventGroupHandle_t wifi_state;

static void handle_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(wifi_state, WIFI_READY_BIT);
        const esp_err_t error = esp_wifi_connect();
        if (error != ESP_OK) {
            ESP_LOGW(TAG, "Wi-Fi connect: %s", esp_err_to_name(error));
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = data;
        xEventGroupSetBits(wifi_state, WIFI_READY_BIT);
        ESP_LOGI(TAG, "Wi-Fi ready, IP=" IPSTR, IP2STR(&event->ip_info.ip));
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

    wifi_config_t station = {
        .sta = {
            .ssid = WSN_WIFI_SSID,
            .password = WSN_WIFI_PASSWORD,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &station));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_LOGI(TAG, "Connecting to %s", WSN_WIFI_SSID);
}

static void send_t2_sample(const struct sockaddr_in *gateway,
                           const uint8_t sample[WSN_SAMPLE_SIZE],
                           uint32_t run, uint32_t seq)
{
    int rssi_dbm = 0;
    const bool has_rssi = esp_wifi_sta_get_rssi(&rssi_dbm) == ESP_OK;

    uint8_t packet[WSN_T2_DATA_SIZE] = {WSN_T2_DATA_TYPE};
    wsn_write_u32(packet + WSN_T2_RUN_OFFSET, run);
    wsn_write_u32(packet + WSN_T2_SEQ_OFFSET, seq);
    memcpy(packet + WSN_T2_HEADER_SIZE, sample, WSN_SAMPLE_SIZE);

    const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0) {
        ESP_LOGW(TAG, "T2 TX_FAIL run=%08" PRIx32 " seq=%" PRIu32
                 " step=socket errno=%d", run, seq, errno);
        return;
    }

    const struct timeval timeout = {.tv_sec = 1, .tv_usec = 0};
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
        connect(fd, (const struct sockaddr *)gateway, sizeof(*gateway)) < 0) {
        ESP_LOGW(TAG, "T2 TX_FAIL run=%08" PRIx32 " seq=%" PRIu32
                 " step=setup errno=%d", run, seq, errno);
        close(fd);
        return;
    }

    const int64_t sent_us = esp_timer_get_time();
    if (send(fd, packet, sizeof(packet), 0) != (ssize_t)sizeof(packet)) {
        ESP_LOGW(TAG, "T2 TX_FAIL run=%08" PRIx32 " seq=%" PRIu32
                 " step=send errno=%d", run, seq, errno);
        close(fd);
        return;
    }

    /* Dư 1 byte để phát hiện ACK dài hơn định dạng quy định. */
    uint8_t ack[WSN_T2_HEADER_SIZE + 1];
    const ssize_t n = recv(fd, ack, sizeof(ack), 0);
    const int64_t received_us = esp_timer_get_time();
    const int recv_error = n < 0 ? errno : 0;
    close(fd);

    /* In log sau khi lấy timestamp để giảm ảnh hưởng của UART lên RTT. */
    if (has_rssi) {
        ESP_LOGI(TAG, "T2 TX run=%08" PRIx32 " seq=%" PRIu32
                 " rssi_dbm=%d", run, seq, rssi_dbm);
    } else {
        ESP_LOGI(TAG, "T2 TX run=%08" PRIx32 " seq=%" PRIu32
                 " rssi_dbm=NA", run, seq);
    }

    if (n == WSN_T2_HEADER_SIZE && ack[0] == WSN_T2_ACK_TYPE &&
        wsn_read_u32(ack + WSN_T2_RUN_OFFSET) == run &&
        wsn_read_u32(ack + WSN_T2_SEQ_OFFSET) == seq) {
        ESP_LOGI(TAG, "T2 ACK run=%08" PRIx32 " seq=%" PRIu32
                 " rtt_us=%" PRId64, run, seq, received_us - sent_us);
    } else if (n < 0 && (recv_error == EAGAIN || recv_error == EWOULDBLOCK ||
                         recv_error == ETIMEDOUT)) {
        ESP_LOGW(TAG, "T2 ACK_TIMEOUT run=%08" PRIx32 " seq=%" PRIu32,
                 run, seq);
    } else {
        ESP_LOGW(TAG, "T2 ACK_ERROR run=%08" PRIx32 " seq=%" PRIu32
                 " bytes=%d errno=%d", run, seq, (int)n, recv_error);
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
        .sin_addr.s_addr = inet_addr(WSN_GATEWAY_IP),
    };
    i2c_master_dev_handle_t sensor = NULL;
    uint8_t sensor_address = 0;
    const uint32_t run = esp_random();
    uint32_t seq = 0;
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
            send_t2_sample(&destination, sample, run, seq);
        } else {
            ESP_LOGW(TAG, "T2 SKIP run=%08" PRIx32 " seq=%" PRIu32
                     " reason=no_wifi", run, seq);
        }
        xTaskDelayUntil(&last_sample, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
    }
}
