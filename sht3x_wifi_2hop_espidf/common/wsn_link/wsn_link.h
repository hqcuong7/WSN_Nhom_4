#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

/* =========================================================================
 * Cấu hình mạng Tree 2-hop (N1/N2 -> Relay R -> Gateway GW)
 *
 * Tách 2 subnet để tránh xung đột định tuyến trên Relay (WIFI_MODE_APSTA):
 *   - Gateway SoftAP : SSID "WSN-GW",      IP 192.168.4.1/24, Channel 6
 *   - Relay SoftAP   : SSID "WSN-RELAY-1", IP 192.168.5.1/24, Channel 6
 * ========================================================================= */
#define WSN_GW_SSID          "WSN-GW"
#define WSN_GW_PASSWORD      "wsn-sht3x-lab"
#define WSN_GW_IP            "192.168.4.1"

#define WSN_RELAY_SSID       "WSN-RELAY-1"
#define WSN_RELAY_PASSWORD   "wsn-relay-lab"
#define WSN_RELAY_IP         "192.168.5.1"
#define WSN_RELAY_IP_A       192
#define WSN_RELAY_IP_B       168
#define WSN_RELAY_IP_C       5
#define WSN_RELAY_IP_D       1

#define WSN_WIFI_CHANNEL     6
#define WSN_MAX_NODES        5 /* Đủ cho Relay + PC Dashboard + node dự phòng */
#define WSN_UDP_PORT         5000
#define WSN_DASHBOARD_HELLO  "HELLO_DASHBOARD"

/* Quy ước Địa chỉ Logic phân cấp (Hierarchical Logic Address, 1 byte = 4+4 bit):
 *   - 0x00       -> "1"       (Gateway - Cấp 0 / Root)
 *   - 0xX0 (X>0) -> "1.X"     (Relay Cấp 1, vd Relay 1 = "1.1" = 0x10)
 *   - 0xXY (Y>0) -> "1.X.Y"   (Nút lá Cấp 2 dưới Relay X, vd N1="1.1.1"=0x11, N2="1.1.2"=0x12)
 */
#define WSN_GATEWAY_ID            0x00
#define WSN_ADDR_MAKE(rel, leaf)  ((uint8_t)((((rel) & 0x0Fu) << 4) | ((leaf) & 0x0Fu)))
#define WSN_ADDR_RELAY(addr)      ((uint8_t)(((addr) >> 4) & 0x0Fu))
#define WSN_ADDR_LEAF(addr)       ((uint8_t)((addr) & 0x0Fu))
#define WSN_MAX_HOPS              3
#define WSN_RSSI_NA               ((int8_t)-128)

static inline bool wsn_addr_is_valid_node(uint8_t addr)
{
    return addr != WSN_GATEWAY_ID && WSN_ADDR_RELAY(addr) >= 1;
}

static inline bool wsn_addr_is_child_of_relay(uint8_t child_addr, uint8_t relay_addr)
{
    return WSN_ADDR_RELAY(child_addr) == WSN_ADDR_RELAY(relay_addr) &&
           WSN_ADDR_LEAF(child_addr) != 0;
}

static inline const char *wsn_format_addr(uint8_t addr, char buf[12])
{
    const unsigned rel  = WSN_ADDR_RELAY(addr);
    const unsigned leaf = WSN_ADDR_LEAF(addr);
    if (addr == WSN_GATEWAY_ID) {
        snprintf(buf, 12, "1");
    } else if (rel > 0 && leaf == 0) {
        snprintf(buf, 12, "1.%u", rel);
    } else if (rel > 0 && leaf > 0) {
        snprintf(buf, 12, "1.%u.%u", rel, leaf);
    } else {
        snprintf(buf, 12, "1.%u", leaf);
    }
    return buf;
}

/* Kích thước mẫu cảm biến SHT3x: T_RAW (2B) + RH_RAW (2B), big-endian. */
#define WSN_SAMPLE_SIZE      4

/* Định dạng bản tin WSN (hỗ trợ M / STOP / PLR / RSSI / RTT cho T3, T4, T5):
 *   DATA     (27B): type(0xD1) + src + sender + dest + hop + run(4) + seq(4)
 *                   + ts_ms(4) + payload_len(1) + sample(4) + rssi_dbm(1) + prev_rtt_us(4)
 *   ACK      (13B): type(0xA1) + src + sender + dest + hop + run(4) + seq(4)
 *   STOP     (30B): type(0xE1) + src + sender + dest + hop + run(4)
 *                   + tx_total(4) + ack_ok(4) + rtt_avg(4) + rtt_min(4) + rtt_max(4) + rssi_avg(1)
 *   STOP_ACK  (9B): type(0xE2) + src + sender + dest + hop + run(4)
 */
#define WSN_PKT_DATA             0xD1
#define WSN_PKT_ACK              0xA1
#define WSN_PKT_STOP             0xE1
#define WSN_PKT_STOP_ACK         0xE2

#define WSN_OFF_TYPE             0
#define WSN_OFF_SRC_ID           1
#define WSN_OFF_SENDER_ID        2
#define WSN_OFF_DEST_ID          3
#define WSN_OFF_HOP_COUNT        4
#define WSN_OFF_RUN              5
#define WSN_OFF_SEQ              9
#define WSN_OFF_TIMESTAMP_MS     13
#define WSN_OFF_PAYLOAD_LEN      17
#define WSN_OFF_SAMPLE           18
#define WSN_OFF_RSSI_DBM         22
#define WSN_OFF_PREV_RTT_US      23

#define WSN_ACK_SIZE             13
#define WSN_DATA_SIZE            27

#define WSN_STOP_OFF_TX_TOTAL    9
#define WSN_STOP_OFF_ACK_OK      13
#define WSN_STOP_OFF_RTT_AVG_US  17
#define WSN_STOP_OFF_RTT_MIN_US  21
#define WSN_STOP_OFF_RTT_MAX_US  25
#define WSN_STOP_OFF_RSSI_AVG    29
#define WSN_STOP_SIZE            30
#define WSN_STOP_ACK_SIZE        9

#define WSN_DEDUP_SLOTS          8

typedef struct {
    bool used;
    uint8_t src_id;
    uint32_t run;
    uint32_t seq;
} wsn_dedup_entry_t;

typedef struct {
    wsn_dedup_entry_t entries[WSN_DEDUP_SLOTS];
    size_t next_evict;
} wsn_dedup_table_t;

typedef struct {
    bool used;
    uint8_t src_id;
    uint32_t run;
    uint32_t count_rx;
    bool stopped;
} wsn_rx_stat_entry_t;

typedef struct {
    wsn_rx_stat_entry_t entries[WSN_DEDUP_SLOTS];
    size_t next_evict;
} wsn_rx_stats_table_t;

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
    return (uint16_t)(((uint16_t)bytes[0] << 8) | bytes[1]);
}

static inline double wsn_temperature_c(const uint8_t sample[WSN_SAMPLE_SIZE])
{
    return -45.0 + 175.0 * wsn_read_u16(sample) / 65535.0;
}

static inline double wsn_humidity_rh(const uint8_t sample[WSN_SAMPLE_SIZE])
{
    return 100.0 * wsn_read_u16(sample + 2) / 65535.0;
}

static inline bool wsn_dedup_is_duplicate(const wsn_dedup_table_t *table,
                                          uint8_t src_id, uint32_t run, uint32_t seq)
{
    for (size_t i = 0; i < WSN_DEDUP_SLOTS; ++i) {
        if (table->entries[i].used && table->entries[i].src_id == src_id) {
            return table->entries[i].run == run && table->entries[i].seq == seq;
        }
    }
    return false;
}

static inline void wsn_dedup_record(wsn_dedup_table_t *table,
                                    uint8_t src_id, uint32_t run, uint32_t seq)
{
    for (size_t i = 0; i < WSN_DEDUP_SLOTS; ++i) {
        if (table->entries[i].used && table->entries[i].src_id == src_id) {
            table->entries[i].run = run;
            table->entries[i].seq = seq;
            return;
        }
    }
    for (size_t i = 0; i < WSN_DEDUP_SLOTS; ++i) {
        if (!table->entries[i].used) {
            table->entries[i].used = true;
            table->entries[i].src_id = src_id;
            table->entries[i].run = run;
            table->entries[i].seq = seq;
            return;
        }
    }
    const size_t slot = table->next_evict % WSN_DEDUP_SLOTS;
    table->next_evict = (slot + 1) % WSN_DEDUP_SLOTS;
    table->entries[slot].used = true;
    table->entries[slot].src_id = src_id;
    table->entries[slot].run = run;
    table->entries[slot].seq = seq;
}

static inline wsn_rx_stat_entry_t *wsn_rx_stats_get(wsn_rx_stats_table_t *table,
                                                    uint8_t src_id, uint32_t run)
{
    for (size_t i = 0; i < WSN_DEDUP_SLOTS; ++i) {
        if (table->entries[i].used && table->entries[i].src_id == src_id) {
            if (table->entries[i].run != run) {
                table->entries[i].run = run;
                table->entries[i].count_rx = 0;
                table->entries[i].stopped = false;
            }
            return &table->entries[i];
        }
    }
    for (size_t i = 0; i < WSN_DEDUP_SLOTS; ++i) {
        if (!table->entries[i].used) {
            table->entries[i].used = true;
            table->entries[i].src_id = src_id;
            table->entries[i].run = run;
            table->entries[i].count_rx = 0;
            table->entries[i].stopped = false;
            return &table->entries[i];
        }
    }
    const size_t slot = table->next_evict % WSN_DEDUP_SLOTS;
    table->next_evict = (slot + 1) % WSN_DEDUP_SLOTS;
    table->entries[slot].used = true;
    table->entries[slot].src_id = src_id;
    table->entries[slot].run = run;
    table->entries[slot].count_rx = 0;
    table->entries[slot].stopped = false;
    return &table->entries[slot];
}

static inline uint32_t wsn_rx_stats_on_data(wsn_rx_stats_table_t *table,
                                            uint8_t src_id, uint32_t run)
{
    wsn_rx_stat_entry_t *e = wsn_rx_stats_get(table, src_id, run);
    if (!e->stopped) {
        e->count_rx++;
    }
    return e->count_rx;
}

static inline uint32_t wsn_rx_stats_on_stop(wsn_rx_stats_table_t *table,
                                            uint8_t src_id, uint32_t run,
                                            bool *already_stopped)
{
    wsn_rx_stat_entry_t *e = wsn_rx_stats_get(table, src_id, run);
    if (already_stopped) {
        *already_stopped = e->stopped;
    }
    e->stopped = true;
    return e->count_rx;
}
