#pragma once

#include "driver/i2c_master.h"
#include "esp_err.h"
#include "wsn_link.h"

/* Try both SHT3x-DIS addresses and create a handle for the responding device. */
esp_err_t sht3x_find(i2c_master_bus_handle_t bus, i2c_master_dev_handle_t *device,
                     uint8_t *address);

/* Read both measurements and verify their CRC bytes before returning the sample. */
esp_err_t sht3x_read(i2c_master_dev_handle_t device, uint8_t sample[WSN_SAMPLE_SIZE]);
