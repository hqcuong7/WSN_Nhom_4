#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

/* Cấu hình Wi-Fi dùng chung cho demo 1-hop (Star đối chứng / Test T2). */
#define WSN_WIFI_SSID       "WSN-SHT3X"
#define WSN_WIFI_PASSWORD   "wsn-sht3x-lab"
#define WSN_WIFI_CHANNEL    6
#define WSN_MAX_NODES       5 /* Tối đa 4 sensor node + 1 PC Dashboard */
#define WSN_GATEWAY_IP      "192.168.4.1" /* IP SoftAP mặc định của ESP-NETIF */
#define WSN_UDP_PORT        5000
#define WSN_DASHBOARD_HELLO "HELLO_DASHBOARD"

/* Quy ước Địa chỉ Logic phân cấp (Hierarchical Logic Address, 1 byte = 4+4 bit):
 *   - 0x00       -> "1"       (Gateway - Cấp 0 / Root)
 *   - 0xX0 (X>0) -> "1.X"     (Cấp 1: Relay 1.1=0x10 hoặc nút 1-hop 1.1, 1.2, 1.3)
 *   - 0xXY (Y>0) -> "1.X.Y"   (Cấp 2: Nút lá dưới Relay X, vd 1.1.1=0x11, 1.1.2=0x12)
 */
#define WSN_GATEWAY_ID            0x00
#define WSN_ADDR_MAKE(rel, leaf)  ((uint8_t)((((rel) & 0x0Fu) << 4) | ((leaf) & 0x0Fu)))
#define WSN_ADDR_RELAY(addr)      ((uint8_t)(((addr) >> 4) & 0x0Fu))
#define WSN_ADDR_LEAF(addr)       ((uint8_t)((addr) & 0x0Fu))
#define WSN_RSSI_NA               ((int8_t)-128)

static inline bool wsn_addr_is_valid_node(uint8_t addr)
{
    return addr != WSN_GATEWAY_ID && WSN_ADDR_RELAY(addr) >= 1;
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
#define WSN_SAMPLE_SIZE     4

/* Định dạng bản tin thống nhất (hỗ trợ kịch bản T2: M / STOP / PLR / RSSI / RTT):
 *
 * DATA (27 bytes):
 *   [0]      type         (1B) = WSN_PKT_DATA (0xD1)
 *   [1]      src_id       (1B) = ID nút nguồn đo dữ liệu
 *   [2]      sender_id    (1B) = ID nút gửi trực tiếp
 *   [3]      dest_id      (1B) = ID nút đích (0 = Gateway)
 *   [4]      hop_count    (1B) = Số chặng đã đi qua (1-hop = 1)
 *   [5..8]   run          (4B) = Mã phiên chạy (random mỗi lần boot)
 *   [9..12]  seq          (4B) = Số thứ tự bản tin (1..M)
 *   [13..16] timestamp_ms (4B) = Thời gian phát gói từ lúc boot (ms)
 *   [17]     payload_len  (1B) = Độ dài dữ liệu (4 bytes)
 *   [18..21] sample       (4B) = T_RAW (2B) + RH_RAW (2B)
 *   [22]     rssi_dbm     (1B) = RSSI tại nút nguồn (int8_t, -128 nếu NA)
 *   [23..26] prev_rtt_us  (4B) = RTT của gói trước đó (us, 0 nếu chưa có)
 *
 * ACK (13 bytes):
 *   [0..12]  type(0xA1) + src_id + sender_id + dest_id + hop_count + run(4B) + seq(4B)
 *
 * STOP (30 bytes):
 *   [0]      type         (1B) = WSN_PKT_STOP (0xE1)
 *   [1]      src_id       (1B)
 *   [2]      sender_id    (1B)
 *   [3]      dest_id      (1B)
 *   [4]      hop_count    (1B)
 *   [5..8]   run          (4B)
 *   [9..12]  tx_total     (4B) = Biến M (tổng số gói TX đã gửi)
 *   [13..16] ack_ok       (4B) = Số gói nhận được ACK phía TX
 *   [17..20] rtt_avg_us   (4B) = RTT trung bình (us)
 *   [21..24] rtt_min_us   (4B) = RTT nhỏ nhất (us)
 *   [25..28] rtt_max_us   (4B) = RTT lớn nhất (us)
 *   [29]     rssi_avg_dbm (1B) = RSSI trung bình (int8_t, -128 nếu NA)
 *
 * STOP_ACK (9 bytes):
 *   [0..8]   type(0xE2) + src_id + sender_id + dest_id + hop_count + run(4B)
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

/* Bảng chống trùng lặp và đếm count_rx theo từng nút (FR-03 + kịch bản T2). */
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
