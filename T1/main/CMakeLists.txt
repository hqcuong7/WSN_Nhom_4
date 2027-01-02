idf_component_register(
    SRCS "t1_main.c" "sht3x.c" "wsn_led.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_i2c esp_driver_rmt esp_timer
)
