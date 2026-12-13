#include "sht3x.h"

#include <stddef.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define SHT3X_I2C_TIMEOUT_MS 100
#define SHT3X_CONVERSION_MS 20

static uint8_t sht3x_crc(const uint8_t bytes[2])
{
    uint8_t crc = 0xff;
    for (int byte = 0; byte < 2; ++byte) {
        crc ^= bytes[byte];
        for (int bit = 0; bit < 8; ++bit) {
            const uint8_t polynomial = (crc & 0x80u) ? 0x31u : 0u;
            crc = (uint8_t)((crc << 1) ^ polynomial);
        }
    }
    return crc;
}

esp_err_t sht3x_find(i2c_master_bus_handle_t bus, i2c_master_dev_handle_t *device,
                     uint8_t *address)
{
    const uint8_t addresses[] = {0x44, 0x45};
    for (size_t index = 0; index < sizeof(addresses); ++index) {
        const esp_err_t probe = i2c_master_probe(bus, addresses[index], SHT3X_I2C_TIMEOUT_MS);
        if (probe == ESP_ERR_NOT_FOUND) {
            continue;
        }
        if (probe != ESP_OK) {
            return probe;
        }
        const i2c_device_config_t config = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = addresses[index],
            .scl_speed_hz = 100000,
        };
        *address = addresses[index];
        return i2c_master_bus_add_device(bus, &config, device);
    }
    return ESP_ERR_NOT_FOUND;
}

esp_err_t sht3x_read(i2c_master_dev_handle_t device, uint8_t sample[WSN_SAMPLE_SIZE])
{
    /* Single shot, high repeatability, clock stretching disabled. */
    const uint8_t command[] = {0x24, 0x00};
    uint8_t response[6];
    esp_err_t error = i2c_master_transmit(device, command, sizeof(command), SHT3X_I2C_TIMEOUT_MS);
    if (error != ESP_OK) {
        return error;
    }

    vTaskDelay(pdMS_TO_TICKS(SHT3X_CONVERSION_MS) + 1);
    error = i2c_master_receive(device, response, sizeof(response), SHT3X_I2C_TIMEOUT_MS);
    if (error != ESP_OK) {
        return error;
    }
    if (sht3x_crc(response) != response[2] || sht3x_crc(response + 3) != response[5]) {
        return ESP_ERR_INVALID_CRC;
    }

    sample[0] = response[0];
    sample[1] = response[1];
    sample[2] = response[3];
    sample[3] = response[4];
    return ESP_OK;
}
