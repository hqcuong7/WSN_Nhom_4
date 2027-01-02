import csv
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import shutil
import socket
import struct
import threading
import time
from urllib.parse import urlparse
import webbrowser

GATEWAY_IP = "192.168.4.1"
GATEWAY_LISTEN_PORT = 5000
PC_LISTEN_PORT = 5001
WEB_HOST = "127.0.0.1"
WEB_PORT = 8888

MAX_POINTS_PER_NODE = 100
PING_INTERVAL_S = 5.0
TEMP_ALERT_C = 35.0
RH_ALERT_PCT = 80.0
NODE_OFFLINE_S = 30.0

BASE_DIR = Path(__file__).resolve().parent
CSV_PATH = BASE_DIR / "wsn_sht3x_log.csv"
LOG_PATH = BASE_DIR / "wsn_sht3x_log.log"

WSN_PKT_DATA = 0xD1
WSN_PKT_STOP = 0xE1
WSN_SAMPLE_SIZE = 4
WSN_DATA_SIZE = 27          # Định dạng mới: có rssi_dbm (1B) + prev_rtt_us (4B)
WSN_DATA_V2_SIZE = 22       # Tương thích ngược gói 22B
WSN_LEGACY_DATA_SIZE = 13   # Tương thích ngược gói T2 13B cũ
WSN_STOP_SIZE = 30
WSN_RSSI_NA = -128

state_lock = threading.Lock()
shared_state = {
    "records": [],
    "nodes": {},            # {src_id_str: {...}}
    "rx_count": 0,
    "dup_count": 0,
    "gap_count": 0,
    "gateway_target": f"{GATEWAY_IP}:{GATEWAY_LISTEN_PORT}",
    "udp_port": PC_LISTEN_PORT,
    "csv_file": CSV_PATH.name,
}


def format_logic_addr(addr: int) -> str:
    if addr == 0:
        return "1"
    rel = (addr >> 4) & 0x0F
    leaf = addr & 0x0F
    if rel > 0 and leaf == 0:
        return f"1.{rel}"
    if rel > 0 and leaf > 0:
        return f"1.{rel}.{leaf}"
    return f"1.{leaf}"


def decode_wsn_packet(data: bytes) -> dict | None:
    if len(data) == WSN_DATA_SIZE and data[0] == WSN_PKT_DATA:
        (
            _pkt_type,
            src_id,
            sender_id,
            dest_id,
            hop_count,
            run,
            seq,
            ts_ms,
            payload_len,
            t_raw,
            rh_raw,
            rssi_dbm,
            prev_rtt_us,
        ) = struct.unpack(">BBBBBIIIBHHbI", data)
        if payload_len != WSN_SAMPLE_SIZE:
            return None
    elif len(data) == WSN_DATA_V2_SIZE and data[0] == WSN_PKT_DATA:
        (
            _pkt_type,
            src_id,
            sender_id,
            dest_id,
            hop_count,
            run,
            seq,
            ts_ms,
            payload_len,
            t_raw,
            rh_raw,
        ) = struct.unpack(">BBBBBIIIBHH", data)
        if payload_len != WSN_SAMPLE_SIZE:
            return None
        rssi_dbm, prev_rtt_us = WSN_RSSI_NA, 0
    elif len(data) == WSN_LEGACY_DATA_SIZE and data[0] == WSN_PKT_DATA:
        _pkt_type, run, seq, t_raw, rh_raw = struct.unpack(">BIIHH", data)
        src_id, sender_id, dest_id, hop_count, ts_ms = 0x10, 0x10, 0, 1, 0
        rssi_dbm, prev_rtt_us = WSN_RSSI_NA, 0
    else:
        return None

    temp_c = -45.0 + 175.0 * t_raw / 65535.0
    rh_pct = 100.0 * rh_raw / 65535.0
    return {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "epoch": time.time(),
        "src_id": format_logic_addr(src_id),
        "sender_id": format_logic_addr(sender_id),
        "dest_id": format_logic_addr(dest_id),
        "hop_count": hop_count,
        "run": f"{run:08x}",
        "seq": seq,
        "ts_ms": ts_ms,
        "rssi_dbm": None if rssi_dbm == WSN_RSSI_NA else rssi_dbm,
        "prev_rtt_ms": round(prev_rtt_us / 1000.0, 3) if prev_rtt_us > 0 else None,
        "temp_c": round(temp_c, 2),
        "rh_pct": round(rh_pct, 2),
    }


def decode_stop_packet(data: bytes) -> dict | None:
    if len(data) != WSN_STOP_SIZE or data[0] != WSN_PKT_STOP:
        return None
    (
        _pkt_type,
        src_id,
        sender_id,
        _dest_id,
        hop_count,
        run,
        tx_total,
        ack_ok,
        rtt_avg_us,
        rtt_min_us,
        rtt_max_us,
        rssi_avg,
    ) = struct.unpack(">BBBBBIIIIIIb", data)
    return {
        "src_id": format_logic_addr(src_id),
        "sender_id": format_logic_addr(sender_id),
        "hop_count": hop_count,
        "run": f"{run:08x}",
        "tx_total": tx_total,
        "ack_ok": ack_ok,
        "rtt_avg_ms": round(rtt_avg_us / 1000.0, 3),
        "rtt_min_ms": round(rtt_min_us / 1000.0, 3),
        "rtt_max_ms": round(rtt_max_us / 1000.0, 3),
        "rssi_avg_dbm": None if rssi_avg == WSN_RSSI_NA else rssi_avg,
    }


CSV_FIELDS = [
    "timestamp",
    "src_id",
    "sender_id",
    "dest_id",
    "hop_count",
    "run",
    "seq",
    "ts_ms",
    "rssi_dbm",
    "prev_rtt_ms",
    "temp_c",
    "rh_pct",
]


def append_csv(row: dict) -> None:
    try:
        write_header = not CSV_PATH.exists()
        csv_row = {k: row.get(k) for k in CSV_FIELDS}
        with CSV_PATH.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
            writer.writerow(csv_row)
    except PermissionError:
        print("Warning: Cannot write CSV (file may be open in another app).")


def append_log(line: str) -> None:
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {line}\n")
    except OSError:
        pass


def update_node_on_data(item: dict) -> None:
    node_id = item["src_id"]
    cur_run = item["run"]
    cur_seq = item["seq"]
    now_epoch = item["epoch"]

    node = shared_state["nodes"].get(node_id)
    if node is None or node["run"] != cur_run:
        node = {
            "src_id": node_id,
            "sender_id": item["sender_id"],
            "hop_count": item["hop_count"],
            "run": cur_run,
            "first_seq": cur_seq,
            "last_seq": cur_seq,
            "rx_count": 0,
            "dup_count": 0,
            "gap_count": 0,
            "tx_total_stop": None,
            "ack_ok_stop": None,
            "stopped": False,
            "temp_c": item["temp_c"],
            "rh_pct": item["rh_pct"],
            "temp_min": item["temp_c"],
            "temp_max": item["temp_c"],
            "rh_min": item["rh_pct"],
            "rh_max": item["rh_pct"],
            "rssi_dbm": item["rssi_dbm"],
            "rssi_sum": 0,
            "rssi_n": 0,
            "rtt_ms": item["prev_rtt_ms"],
            "rtt_sum": 0.0,
            "rtt_n": 0,
            "rtt_min": None,
            "rtt_max": None,
            "last_seen": now_epoch,
            "history": [],
        }
        shared_state["nodes"][node_id] = node
    else:
        if cur_seq == node["last_seq"]:
            node["dup_count"] += 1
            shared_state["dup_count"] += 1
        elif cur_seq > node["last_seq"] + 1:
            gap = cur_seq - (node["last_seq"] + 1)
            node["gap_count"] += gap
            shared_state["gap_count"] += gap
        if cur_seq > node["last_seq"]:
            node["last_seq"] = cur_seq

    node["sender_id"] = item["sender_id"]
    node["hop_count"] = item["hop_count"]
    node["rx_count"] += 1
    node["temp_c"] = item["temp_c"]
    node["rh_pct"] = item["rh_pct"]
    node["temp_min"] = min(node["temp_min"], item["temp_c"])
    node["temp_max"] = max(node["temp_max"], item["temp_c"])
    node["rh_min"] = min(node["rh_min"], item["rh_pct"])
    node["rh_max"] = max(node["rh_max"], item["rh_pct"])
    node["last_seen"] = now_epoch

    if item["rssi_dbm"] is not None:
        node["rssi_dbm"] = item["rssi_dbm"]
        node["rssi_sum"] += item["rssi_dbm"]
        node["rssi_n"] += 1

    if item["prev_rtt_ms"] is not None:
        rtt = item["prev_rtt_ms"]
        node["rtt_ms"] = rtt
        node["rtt_sum"] += rtt
        node["rtt_n"] += 1
        node["rtt_min"] = rtt if node["rtt_min"] is None else min(node["rtt_min"], rtt)
        node["rtt_max"] = rtt if node["rtt_max"] is None else max(node["rtt_max"], rtt)

    node["history"].append({
        "t": item["timestamp"].split("T")[-1],
        "epoch": now_epoch,
        "temp_c": item["temp_c"],
        "rh_pct": item["rh_pct"],
        "rssi_dbm": item["rssi_dbm"],
        "rtt_ms": item["prev_rtt_ms"],
    })
    if len(node["history"]) > MAX_POINTS_PER_NODE:
        node["history"] = node["history"][-MAX_POINTS_PER_NODE:]


def build_nodes_snapshot() -> list[dict]:
    now_epoch = time.time()
    result = []
    for node_id in sorted(shared_state["nodes"].keys()):
        n = shared_state["nodes"][node_id]
        if n["stopped"] and n["tx_total_stop"]:
            expected = n["tx_total_stop"]
        else:
            expected = max(n["last_seq"] - n["first_seq"] + 1, n["rx_count"])
        pdr = min(100.0, (100.0 * n["rx_count"] / expected)) if expected > 0 else 0.0
        plr = max(0.0, 100.0 - pdr)
        rssi_avg = round(n["rssi_sum"] / n["rssi_n"], 1) if n["rssi_n"] > 0 else None
        rtt_avg = round(n["rtt_sum"] / n["rtt_n"], 2) if n["rtt_n"] > 0 else None
        offline_s = round(max(0.0, now_epoch - n["last_seen"]), 1)
        result.append({
            "src_id": n["src_id"],
            "sender_id": n["sender_id"],
            "hop_count": n["hop_count"],
            "run": n["run"],
            "rx_count": n["rx_count"],
            "expected": expected,
            "dup_count": n["dup_count"],
            "gap_count": n["gap_count"],
            "last_seq": n["last_seq"],
            "pdr_pct": round(pdr, 2),
            "plr_pct": round(plr, 2),
            "stopped": n["stopped"],
            "ack_ok_stop": n["ack_ok_stop"],
            "temp_c": n["temp_c"],
            "temp_min": n["temp_min"],
            "temp_max": n["temp_max"],
            "rh_pct": n["rh_pct"],
            "rh_min": n["rh_min"],
            "rh_max": n["rh_max"],
            "rssi_dbm": n["rssi_dbm"],
            "rssi_avg_dbm": rssi_avg,
            "rtt_ms": n["rtt_ms"],
            "rtt_avg_ms": rtt_avg,
            "rtt_min_ms": n["rtt_min"],
            "rtt_max_ms": n["rtt_max"],
            "offline_s": offline_s,
            "is_offline": (not n["stopped"]) and (offline_s > NODE_OFFLINE_S),
            "history": n["history"],
        })
    return result


def udp_worker(stop_event: threading.Event) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("0.0.0.0", PC_LISTEN_PORT))
    except OSError:
        sock.bind(("0.0.0.0", 0))
    actual_port = sock.getsockname()[1]
    with state_lock:
        shared_state["udp_port"] = actual_port
    sock.settimeout(0.2)

    def send_hello() -> None:
        try:
            sock.sendto(b"HELLO_DASHBOARD", (GATEWAY_IP, GATEWAY_LISTEN_PORT))
        except OSError:
            pass

    send_hello()
    last_ping = time.monotonic()
    print(f"[UDP] Listening on 0.0.0.0:{actual_port} -> Gateway {GATEWAY_IP}:{GATEWAY_LISTEN_PORT}")

    try:
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_ping >= PING_INTERVAL_S:
                send_hello()
                last_ping = now

            while True:
                try:
                    raw, _ = sock.recvfrom(64)
                except TimeoutError:
                    break

                stop_info = decode_stop_packet(raw)
                if stop_info is not None:
                    with state_lock:
                        node = shared_state["nodes"].get(stop_info["src_id"])
                        if node is not None and node["run"] == stop_info["run"]:
                            node["stopped"] = True
                            node["tx_total_stop"] = stop_info["tx_total"]
                            node["ack_ok_stop"] = stop_info["ack_ok"]
                            node["rtt_min"] = stop_info["rtt_min_ms"]
                            node["rtt_max"] = stop_info["rtt_max_ms"]
                            if stop_info["rtt_avg_ms"] > 0:
                                node["rtt_sum"] = stop_info["rtt_avg_ms"]
                                node["rtt_n"] = 1
                            if stop_info["rssi_avg_dbm"] is not None:
                                node["rssi_sum"] = stop_info["rssi_avg_dbm"]
                                node["rssi_n"] = 1
                            count_rx = node["rx_count"]
                        else:
                            count_rx = 0
                    tx_total = stop_info["tx_total"]
                    pdr = (100.0 * count_rx / tx_total) if tx_total > 0 else 0.0
                    plr = max(0.0, 100.0 - pdr)
                    summary_line = (
                        f"[UDP] STOP SUMMARY src={stop_info['src_id']} hop={stop_info['hop_count']} "
                        f"M={tx_total} count_rx={count_rx} PDR={pdr:.2f}% PLR={plr:.2f}% "
                        f"RTT_min/avg/max={stop_info['rtt_min_ms']}/{stop_info['rtt_avg_ms']}/{stop_info['rtt_max_ms']}ms "
                        f"RSSI_avg={stop_info['rssi_avg_dbm']}dBm"
                    )
                    append_log(summary_line)
                    print(summary_line)
                    continue

                item = decode_wsn_packet(raw)
                if item is None:
                    continue

                append_csv(item)
                rx_line = (
                    f"[UDP] RX src={item['src_id']} sender={item['sender_id']} "
                    f"hop={item['hop_count']} run={item['run']} seq={item['seq']} "
                    f"rssi={item['rssi_dbm']}dBm rtt={item['prev_rtt_ms']}ms "
                    f"T={item['temp_c']:.2f}C RH={item['rh_pct']:.2f}%"
                )
                append_log(rx_line)
                print(rx_line)

                with state_lock:
                    shared_state["rx_count"] += 1
                    update_node_on_data(item)
                    shared_state["records"].append(item)
                    if len(shared_state["records"]) > 2000:
                        shared_state["records"] = shared_state["records"][-2000:]
    finally:
        sock.close()


HTML_PAGE = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>WSN SHT3x Live Dashboard (1-Hop)</title>
  <style>
    :root {
      --bg: #0b1120;
      --card: #111827;
      --card-border: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --temp: #fb7185;
      --rh: #38bdf8;
      --ok: #34d399;
      --warn: #fbbf24;
      --danger: #f43f5e;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 18px;
    }
    .container { max-width: 1380px; margin: 0 auto; }
    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 16px;
    }
    .title-group h1 { font-size: 1.35rem; font-weight: 700; }
    .meta { color: var(--muted); font-size: 0.84rem; margin-top: 4px; }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(52, 211, 153, 0.12);
      color: var(--ok);
      font-size: 0.78rem;
      font-weight: 600;
    }
    .badge.offline { background: rgba(244, 63, 94, 0.16); color: var(--danger); }
    .badge.stopped { background: rgba(56, 189, 248, 0.16); color: var(--rh); }
    .dot {
      width: 8px; height: 8px; border-radius: 50%;
      background: currentColor;
      box-shadow: 0 0 8px currentColor;
    }
    .btn {
      background: var(--accent);
      color: #fff;
      border: none;
      padding: 9px 15px;
      border-radius: 10px;
      font-size: 0.88rem;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .btn:hover { background: var(--accent-hover); }

    .alert-banner {
      display: none;
      background: rgba(244, 63, 94, 0.14);
      border: 1px solid rgba(244, 63, 94, 0.45);
      color: #fecdd3;
      border-radius: 12px;
      padding: 12px 16px;
      margin-bottom: 16px;
      font-size: 0.88rem;
      font-weight: 600;
    }
    .alert-banner.show { display: block; }

    .summary-bar {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .nodes-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--card-border);
      border-radius: 14px;
      padding: 14px 16px;
    }
    .node-card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 10px;
    }
    .node-title {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 1rem;
      font-weight: 700;
    }
    .swatch {
      width: 11px; height: 11px; border-radius: 3px; display: inline-block;
    }
    .node-metrics {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px 12px;
      font-size: 0.84rem;
      font-variant-numeric: tabular-nums;
    }
    .metric-box {
      background: rgba(255, 255, 255, 0.025);
      border-radius: 8px;
      padding: 8px 10px;
    }
    .metric-label { color: var(--muted); font-size: 0.72rem; text-transform: uppercase; }
    .metric-val { font-size: 1.12rem; font-weight: 700; margin-top: 2px; }
    .metric-sub { color: var(--muted); font-size: 0.74rem; margin-top: 2px; }

    .card-label {
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      font-weight: 600;
    }
    .summary-val {
      font-size: 1.45rem;
      font-weight: 800;
      margin-top: 4px;
      font-variant-numeric: tabular-nums;
    }

    .charts-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
      margin-bottom: 16px;
    }
    @media (max-width: 960px) {
      .charts-grid { grid-template-columns: 1fr; }
    }
    .chart-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 8px;
    }
    .legend {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      font-size: 0.78rem;
      color: var(--muted);
    }
    .legend-item { display: inline-flex; align-items: center; gap: 5px; }
    .chart-box { height: 250px; position: relative; }
    .chart-box.compact { height: 200px; }

    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td {
      padding: 9px 10px;
      text-align: left;
      border-bottom: 1px solid var(--card-border);
      font-variant-numeric: tabular-nums;
    }
    th { color: var(--muted); font-weight: 600; font-size: 0.75rem; text-transform: uppercase; }
    tr:hover td { background: rgba(255, 255, 255, 0.02); }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="title-group">
        <h1>WSN SHT3x Multi-Node Dashboard</h1>
        <div class="meta" id="meta-info">Đang kết nối...</div>
      </div>
      <div style="display:flex; align-items:center; gap:10px;">
        <span class="badge"><span class="dot"></span> LIVE UDP</span>
        <a class="btn" href="/download.csv" download="wsn_sht3x_export.csv">⬇ Download CSV</a>
        <a class="btn" style="background:#1e293b; border:1px solid #334155;" href="/download.log" download="wsn_sht3x_log.log">⬇ Download LOG</a>
      </div>
    </header>

    <div class="alert-banner" id="alert-banner"></div>

    <section class="summary-bar">
      <div class="card">
        <div class="card-label">Số nút hoạt động</div>
        <div class="summary-val" id="sum-nodes" style="color:var(--ok);">0</div>
      </div>
      <div class="card">
        <div class="card-label">Tổng gói nhận (RX)</div>
        <div class="summary-val" id="sum-rx">0</div>
      </div>
      <div class="card">
        <div class="card-label">Gói trùng (DUP) / Rớt (GAP)</div>
        <div class="summary-val" id="sum-dupgap" style="color:var(--warn);">0 / 0</div>
      </div>
      <div class="card">
        <div class="card-label">PDR trung bình mạng</div>
        <div class="summary-val" id="sum-pdr" style="color:var(--rh);">-- %</div>
      </div>
    </section>

    <section class="nodes-grid" id="nodes-grid">
      <div class="card" style="color:var(--muted); text-align:center;">Đang chờ gói tin từ các nút cảm biến...</div>
    </section>

    <section class="charts-grid">
      <div class="card">
        <div class="chart-header">
          <div class="card-label">Nhiệt độ (°C) — Đa nút (Ngưỡng 35°C)</div>
          <div class="legend" id="legend-temp"></div>
        </div>
        <div class="chart-box"><canvas id="tempChart"></canvas></div>
      </div>
      <div class="card">
        <div class="chart-header">
          <div class="card-label">Độ ẩm (% RH) — Đa nút (Ngưỡng 80%)</div>
          <div class="legend" id="legend-rh"></div>
        </div>
        <div class="chart-box"><canvas id="rhChart"></canvas></div>
      </div>
    </section>

    <section class="charts-grid">
      <div class="card">
        <div class="chart-header">
          <div class="card-label">Cường độ tín hiệu RSSI (dBm)</div>
          <div class="legend" id="legend-rssi"></div>
        </div>
        <div class="chart-box compact"><canvas id="rssiChart"></canvas></div>
      </div>
      <div class="card">
        <div class="chart-header">
          <div class="card-label">Độ trễ khứ hồi RTT (ms)</div>
          <div class="legend" id="legend-rtt"></div>
        </div>
        <div class="chart-box compact"><canvas id="rttChart"></canvas></div>
      </div>
    </section>

    <section class="card">
      <div class="card-label" style="margin-bottom:10px;">Gói tin gần nhất</div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Thời gian</th>
              <th>Node (Src)</th>
              <th>Sender</th>
              <th>Hop</th>
              <th>Seq</th>
              <th>RSSI (dBm)</th>
              <th>RTT (ms)</th>
              <th>Nhiệt độ (°C)</th>
              <th>Độ ẩm (% RH)</th>
            </tr>
          </thead>
          <tbody id="log-body">
            <tr><td colspan="9" style="color:var(--muted); text-align:center;">Chưa có dữ liệu...</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    const PALETTE = ["#fb7185", "#38bdf8", "#34d399", "#fbbf24", "#a78bfa", "#f472b6"];
    const TEMP_MAX = 35.0;
    const RH_MAX = 80.0;
    let latestState = null;

    function colorForIndex(idx) {
      return PALETTE[idx % PALETTE.length];
    }

    function drawMultiLineChart(canvasId, seriesList, unit, thresholdVal, thresholdColor) {
      const canvas = document.getElementById(canvasId);
      if (!canvas) return;
      const rect = canvas.parentElement.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      const w = Math.max(220, Math.floor(rect.width));
      const h = Math.max(160, Math.floor(rect.height));
      if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
        canvas.width = w * dpr;
        canvas.height = h * dpr;
        canvas.style.width = w + "px";
        canvas.style.height = h + "px";
      }
      const ctx = canvas.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const padL = 56, padR = 16, padT = 14, padB = 26;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB;

      const allVals = [];
      let maxLen = 0;
      let refLabels = [];
      for (const s of seriesList) {
        if (s.points.length > maxLen) {
          maxLen = s.points.length;
          refLabels = s.points.map(p => p.t);
        }
        for (const p of s.points) {
          if (p.v !== null && p.v !== undefined) allVals.push(p.v);
        }
      }

      if (allVals.length === 0) {
        ctx.fillStyle = "#94a3b8";
        ctx.font = "13px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("Chưa có dữ liệu...", w / 2, h / 2);
        return;
      }

      let minV = Math.min(...allVals);
      let maxV = Math.max(...allVals);
      if (thresholdVal !== null && thresholdVal !== undefined) {
        maxV = Math.max(maxV, thresholdVal);
      }
      if (maxV - minV < 1.0) {
        minV -= 1.0;
        maxV += 1.0;
      } else {
        const m = (maxV - minV) * 0.12;
        minV -= m;
        maxV += m;
      }

      const yOf = (v) => padT + plotH - ((v - minV) / (maxV - minV)) * plotH;

      // Lưới ngang + nhãn Y
      ctx.strokeStyle = "rgba(148,163,184,0.14)";
      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (let i = 0; i <= 4; i++) {
        const y = padT + (plotH * i) / 4;
        const val = maxV - ((maxV - minV) * i) / 4;
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(padL + plotW, y);
        ctx.stroke();
        ctx.fillText(val.toFixed(1) + unit, padL - 6, y);
      }

      // Đường ngưỡng cảnh báo (nếu có)
      if (thresholdVal !== null && thresholdVal !== undefined) {
        const ty = yOf(thresholdVal);
        if (ty >= padT && ty <= padT + plotH) {
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.strokeStyle = thresholdColor || "#f43f5e";
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(padL, ty);
          ctx.lineTo(padL + plotW, ty);
          ctx.stroke();
          ctx.restore();
        }
      }

      // Vẽ từng đường của từng Node ID
      for (const s of seriesList) {
        const pts = s.points;
        if (pts.length === 0) continue;
        const xOf = (i) => pts.length === 1
          ? padL + plotW / 2
          : padL + (plotW * i) / (pts.length - 1);

        ctx.beginPath();
        let started = false;
        for (let i = 0; i < pts.length; i++) {
          if (pts[i].v === null || pts[i].v === undefined) {
            started = false;
            continue;
          }
          const x = xOf(i), y = yOf(pts[i].v);
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else {
            ctx.lineTo(x, y);
          }
        }
        ctx.strokeStyle = s.color;
        ctx.lineWidth = 2;
        ctx.stroke();

        ctx.fillStyle = s.color;
        for (let i = 0; i < pts.length; i++) {
          if (pts[i].v === null || pts[i].v === undefined) continue;
          ctx.beginPath();
          ctx.arc(xOf(i), yOf(pts[i].v), 2.5, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Nhãn thời gian trục X
      if (refLabels.length > 0) {
        ctx.fillStyle = "#94a3b8";
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        const ticks = Math.min(5, refLabels.length);
        for (let t = 0; t < ticks; t++) {
          const idx = ticks === 1 ? 0 : Math.round((t * (refLabels.length - 1)) / (ticks - 1));
          const x = refLabels.length === 1
            ? padL + plotW / 2
            : padL + (plotW * idx) / (refLabels.length - 1);
          ctx.fillText(refLabels[idx], x, padT + plotH + 7);
        }
      }
    }

    function renderAll(data) {
      document.getElementById("meta-info").textContent =
        `UDP :${data.udp_port} ⇄ Gateway ${data.gateway_target} · Auto-log: ${data.csv_file}`;

      const nodes = data.nodes || [];
      const onlineCount = nodes.filter(n => !n.is_offline).length;
      document.getElementById("sum-nodes").textContent = `${onlineCount} / ${nodes.length}`;
      document.getElementById("sum-rx").textContent = `${data.rx_count}`;
      document.getElementById("sum-dupgap").textContent = `${data.dup_count} / ${data.gap_count}`;
      if (nodes.length > 0) {
        const avgPdr = nodes.reduce((a, n) => a + n.pdr_pct, 0) / nodes.length;
        document.getElementById("sum-pdr").textContent = `${avgPdr.toFixed(1)} %`;
      }

      // Cảnh báo vượt ngưỡng / mất nút (FR-04, FR-05)
      const alerts = [];
      for (const n of nodes) {
        if (n.is_offline) alerts.push(`⚠ Mất tín hiệu nút ${n.src_id} (${n.offline_s}s)`);
        if (n.temp_c > TEMP_MAX) alerts.push(`🔥 Nút ${n.src_id} quá nhiệt: ${n.temp_c.toFixed(2)} °C (> ${TEMP_MAX}°C)`);
        if (n.rh_pct > RH_MAX) alerts.push(`💧 Nút ${n.src_id} độ ẩm cao: ${n.rh_pct.toFixed(2)} % (> ${RH_MAX}%)`);
      }
      const banner = document.getElementById("alert-banner");
      if (alerts.length > 0) {
        banner.textContent = alerts.join("  |  ");
        banner.classList.add("show");
      } else {
        banner.classList.remove("show");
      }

      // Render thẻ KPI cho từng Node
      const grid = document.getElementById("nodes-grid");
      if (nodes.length > 0) {
        grid.innerHTML = nodes.map((n, idx) => {
          const color = colorForIndex(idx);
          const statusCls = n.stopped ? "stopped" : (n.is_offline ? "offline" : "");
          const statusTxt = n.stopped
            ? `DONE (M=${n.expected})`
            : (n.is_offline ? `OFFLINE (${n.offline_s}s)` : `ONLINE · ${n.hop_count}-hop`);
          const rssiTxt = n.rssi_dbm !== null ? `${n.rssi_dbm} dBm` : "--";
          const rssiAvgTxt = n.rssi_avg_dbm !== null ? `Avg: ${n.rssi_avg_dbm} dBm` : "Avg: --";
          const rttTxt = n.rtt_ms !== null ? `${n.rtt_ms.toFixed(2)} ms` : "--";
          const rttAvgTxt = n.rtt_avg_ms !== null ? `Avg: ${n.rtt_avg_ms.toFixed(2)} ms` : "Avg: --";
          return `
            <div class="card">
              <div class="node-card-header">
                <div class="node-title">
                  <span class="swatch" style="background:${color};"></span>
                  Node ${n.src_id}
                  <span style="font-size:0.76rem; color:var(--muted); font-weight:500;">via ${n.sender_id}</span>
                </div>
                <span class="badge ${statusCls}"><span class="dot"></span> ${statusTxt}</span>
              </div>
              <div class="node-metrics">
                <div class="metric-box">
                  <div class="metric-label">Nhiệt độ</div>
                  <div class="metric-val" style="color:var(--temp);">${n.temp_c.toFixed(2)} °C</div>
                  <div class="metric-sub">${n.temp_min.toFixed(1)} – ${n.temp_max.toFixed(1)} °C</div>
                </div>
                <div class="metric-box">
                  <div class="metric-label">Độ ẩm</div>
                  <div class="metric-val" style="color:var(--rh);">${n.rh_pct.toFixed(2)} %</div>
                  <div class="metric-sub">${n.rh_min.toFixed(1)} – ${n.rh_max.toFixed(1)} %</div>
                </div>
                <div class="metric-box">
                  <div class="metric-label">PDR / PLR</div>
                  <div class="metric-val" style="color:var(--ok);">${n.pdr_pct.toFixed(1)}% / ${n.plr_pct.toFixed(1)}%</div>
                  <div class="metric-sub">RX: ${n.rx_count}/${n.expected} · Seq: ${n.last_seq}</div>
                </div>
                <div class="metric-box">
                  <div class="metric-label">RSSI / RTT</div>
                  <div class="metric-val" style="font-size:0.98rem;">${rssiTxt} · ${rttTxt}</div>
                  <div class="metric-sub">${rssiAvgTxt} | ${rttAvgTxt}</div>
                </div>
              </div>
            </div>
          `;
        }).join("");
      }

      // Legend & Multi-line Charts
      const legendHtml = nodes.map((n, idx) =>
        `<span class="legend-item"><span class="swatch" style="background:${colorForIndex(idx)};"></span>${n.src_id} (${n.hop_count}-hop)</span>`
      ).join("");
      for (const id of ["legend-temp", "legend-rh", "legend-rssi", "legend-rtt"]) {
        document.getElementById(id).innerHTML = legendHtml;
      }

      drawMultiLineChart(
        "tempChart",
        nodes.map((n, idx) => ({ color: colorForIndex(idx), points: n.history.map(p => ({ t: p.t, v: p.temp_c })) })),
        "°C", TEMP_MAX, "#f43f5e"
      );
      drawMultiLineChart(
        "rhChart",
        nodes.map((n, idx) => ({ color: colorForIndex(idx), points: n.history.map(p => ({ t: p.t, v: p.rh_pct })) })),
        "%", RH_MAX, "#38bdf8"
      );
      drawMultiLineChart(
        "rssiChart",
        nodes.map((n, idx) => ({ color: colorForIndex(idx), points: n.history.map(p => ({ t: p.t, v: p.rssi_dbm })) })),
        "dBm", null, null
      );
      drawMultiLineChart(
        "rttChart",
        nodes.map((n, idx) => ({ color: colorForIndex(idx), points: n.history.map(p => ({ t: p.t, v: p.rtt_ms })) })),
        "ms", null, null
      );

      // Bảng gói tin gần nhất
      const recs = data.records || [];
      if (recs.length > 0) {
        document.getElementById("log-body").innerHTML = recs.slice(-12).reverse().map(r => `
          <tr>
            <td>${r.timestamp}</td>
            <td><strong>${r.src_id}</strong></td>
            <td>${r.sender_id}</td>
            <td>${r.hop_count}</td>
            <td>${r.seq}</td>
            <td>${r.rssi_dbm !== null && r.rssi_dbm !== undefined ? r.rssi_dbm : "-"}</td>
            <td>${r.prev_rtt_ms !== null && r.prev_rtt_ms !== undefined ? r.prev_rtt_ms.toFixed(2) : "-"}</td>
            <td style="color:#fb7185; font-weight:600;">${r.temp_c.toFixed(2)}</td>
            <td style="color:#38bdf8; font-weight:600;">${r.rh_pct.toFixed(2)}</td>
          </tr>
        `).join("");
      }
    }

    async function refreshDashboard() {
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        latestState = await res.json();
        renderAll(latestState);
      } catch (e) {
        // Bỏ qua lỗi tạm thời khi khởi động
      }
    }

    window.addEventListener("resize", () => {
      if (latestState) renderAll(latestState);
    });

    setInterval(refreshDashboard, 500);
    refreshDashboard();
  </script>
</body>
</html>
"""


def make_handler(tmp_export_path: Path):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            elif parsed.path == "/api/state":
                with state_lock:
                    payload = {
                        "records": shared_state["records"][-50:],
                        "nodes": build_nodes_snapshot(),
                        "rx_count": shared_state["rx_count"],
                        "dup_count": shared_state["dup_count"],
                        "gap_count": shared_state["gap_count"],
                        "gateway_target": shared_state["gateway_target"],
                        "udp_port": shared_state["udp_port"],
                        "csv_file": shared_state["csv_file"],
                    }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            elif parsed.path == "/download.csv":
                if CSV_PATH.exists():
                    shutil.copy2(CSV_PATH, tmp_export_path)
                    body = tmp_export_path.read_bytes()
                else:
                    with state_lock:
                        recs = list(shared_state["records"])
                    buf = io.StringIO()
                    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS)
                    writer.writeheader()
                    writer.writerows([{k: r.get(k) for k in CSV_FIELDS} for r in recs])
                    body = buf.getvalue().encode("utf-8")

                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="wsn_sht3x_export.csv"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            elif parsed.path == "/download.log":
                body = LOG_PATH.read_bytes() if LOG_PATH.exists() else b""
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="wsn_sht3x_log.log"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            else:
                self.send_error(404)

        def log_message(self, format, *args):
            return

    return DashboardHandler


def main() -> None:
    stop_event = threading.Event()
    udp_thread = threading.Thread(target=udp_worker, args=(stop_event,), daemon=True)
    udp_thread.start()

    tmp_export = BASE_DIR / f".tmp_export_{PC_LISTEN_PORT}.csv"
    server = ThreadingHTTPServer((WEB_HOST, WEB_PORT), make_handler(tmp_export))
    url = f"http://{WEB_HOST}:{WEB_PORT}"
    print(f"[WEB] Dashboard running at {url} (Press Ctrl+C to stop)")
    webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[WEB] Stopping dashboard...")
    finally:
        stop_event.set()
        server.server_close()
        udp_thread.join(timeout=1.5)
        if tmp_export.exists():
            tmp_export.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
