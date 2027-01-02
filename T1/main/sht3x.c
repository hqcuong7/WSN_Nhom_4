#include "sht3x.h"

#include <stddef.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define SHT3X_I2C_TIMEOUT_MS 100
#define SHT3X_CONVERSION_MS  20

static uint8_t sht3x_crc(const uint8_t bytes[2])
{
    uint8_t crc = 0xFF;
    for (int byte = 0; byte < 2; ++byte) {
        crc ^= bytes[byte];
        for (int bit = 0; bit < 8; ++bit) {
            const uint8_t polynomial = (crc & 0x80u) ? 0x31u : 0u;
            crc = (uint8_t)((crc << 1) ^ polynomial);
        }
    }
    return crc;
}

esp_err_t sht3x_read_on_pins(gpio_num_t sda_gpio, gpio_num_t scl_gpio,
                             float *temp_c, float *rh_pct, uint8_t *addr_out)
{
    const i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = sda_gpio,
        .scl_io_num = scl_gpio,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };

    i2c_master_bus_handle_t bus = NULL;
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &bus);
    if (err != ESP_OK) {
        return err;
    }

    const uint8_t addresses[] = {0x44, 0x45};
    uint8_t found_addr = 0;
    for (size_t i = 0; i < sizeof(addresses); ++i) {
        const esp_err_t probe = i2c_master_probe(bus, addresses[i], SHT3X_I2C_TIMEOUT_MS);
        if (probe == ESP_OK) {
            found_addr = addresses[i];
            break;
        }
    }
    if (found_addr == 0) {
        i2c_del_master_bus(bus);
        return ESP_ERR_NOT_FOUND;
    }

    const i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = found_addr,
        .scl_speed_hz = 100000,
    };
    i2c_master_dev_handle_t dev = NULL;
    err = i2c_master_bus_add_device(bus, &dev_cfg, &dev);
    if (err != ESP_OK) {
        i2c_del_master_bus(bus);
        return err;
    }

    /* Single shot, high repeatability, clock stretching disabled. */
    const uint8_t cmd[] = {0x24, 0x00};
    uint8_t resp[6] = {0};
    err = i2c_master_transmit(dev, cmd, sizeof(cmd), SHT3X_I2C_TIMEOUT_MS);
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(SHT3X_CONVERSION_MS) + 1);
        err = i2c_master_receive(dev, resp, sizeof(resp), SHT3X_I2C_TIMEOUT_MS);
    }

    i2c_master_bus_rm_device(dev);
    i2c_del_master_bus(bus);

    if (err != ESP_OK) {
        return err;
    }
    if (sht3x_crc(resp) != resp[2] || sht3x_crc(resp + 3) != resp[5]) {
        return ESP_ERR_INVALID_CRC;
    }

    const uint16_t t_raw  = (uint16_t)(((uint16_t)resp[0] << 8) | resp[1]);
    const uint16_t rh_raw = (uint16_t)(((uint16_t)resp[3] << 8) | resp[4]);

    if (temp_c) {
        *temp_c = -45.0f + 175.0f * ((float)t_raw / 65535.0f);
    }
    if (rh_pct) {
        *rh_pct = 100.0f * ((float)rh_raw / 65535.0f);
    }
    if (addr_out) {
        *addr_out = found_addr;
    }
    return ESP_OK;
}
