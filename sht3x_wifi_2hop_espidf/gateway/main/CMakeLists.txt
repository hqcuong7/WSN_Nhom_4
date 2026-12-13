idf_component_register(
    SRCS "gateway.c"
    PRIV_REQUIRES esp_netif esp_wifi esp_event lwip nvs_flash wsn_link
)
