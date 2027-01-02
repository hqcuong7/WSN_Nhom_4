idf_component_register(
    SRCS "sensor_node.c" "sht3x.c" "wsn_led.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_i2c esp_driver_rmt esp_event esp_netif esp_wifi lwip
                  nvs_flash wsn_link esp_timer esp_hw_support
)
