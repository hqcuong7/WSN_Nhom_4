#pragma once

#include <stdint.h>

/* Lab settings shared by the two firmwares. */
#define WSN_WIFI_SSID "WSN-SHT3X"
#define WSN_WIFI_PASSWORD "wsn-sht3x-lab"
#define WSN_WIFI_CHANNEL 6
#define WSN_MAX_NODES 2
#define WSN_GATEWAY_IP "192.168.4.1" /* Default ESP-NETIF SoftAP address. */
#define WSN_UDP_PORT 5000

/* The UDP payload contains T_RAW and RH_RAW in big-endian order. */
#define WSN_SAMPLE_SIZE 4
/* DATA: type (1) + run (4) + seq (4) + SHT3x sample (4).
 * ACK:  type (1) + run (4) + seq (4).
 * Các số 32 bit được truyền byte cao trước.
 */
#define WSN_T2_DATA_TYPE 0xD1
#define WSN_T2_ACK_TYPE  0xA1
#define WSN_T2_RUN_OFFSET 1
#define WSN_T2_SEQ_OFFSET 5
#define WSN_T2_HEADER_SIZE 9
#define WSN_T2_DATA_SIZE (WSN_T2_HEADER_SIZE + WSN_SAMPLE_SIZE)

static inline void wsn_write_u32(uint8_t *bytes, uint32_t value)
{
    bytes[0] = (uint8_t)(value >> 24);
    bytes[1] = (uint8_t)(value >> 16);
    bytes[2] = (uint8_t)(value >> 8);
    bytes[3] = (uint8_t)value;
}

static inline uint32_t wsn_read_u32(const uint8_t *bytes)
{
    return ((uint32_t)bytes[0] << 24)
         | ((uint32_t)bytes[1] << 16)
         | ((uint32_t)bytes[2] << 8)
         | (uint32_t)bytes[3];
}
static inline uint16_t wsn_read_u16(const uint8_t bytes[2])
{
    return ((uint16_t)bytes[0] << 8) | (uint16_t)bytes[1];
}

static inline double wsn_temperature_c(const uint8_t sample[WSN_SAMPLE_SIZE])
{
    return -45.0 + 175.0 * wsn_read_u16(sample) / 65535.0;
}

static inline double wsn_humidity_rh(const uint8_t sample[WSN_SAMPLE_SIZE])
{
    return 100.0 * wsn_read_u16(sample + 2) / 65535.0;
}
