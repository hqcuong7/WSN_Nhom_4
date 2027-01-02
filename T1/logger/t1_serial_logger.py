#!/usr/bin/env python3
"""
WSN Test T1 — 3-Sensor SHT30 Logger, Analyzer & Chart Generator (EE4552)
========================================================================
Thu log UART từ ESP32-C6 (D:\\Studyspace\\WSN\\T1), xuất:
  1. <name>.csv               : Dữ liệu 100 mẫu thô + giá trị chuẩn tổ hợp (Consensus Mean) & sai số từng mẫu.
  2. <name>_report_tables.md  : Đầy đủ các bảng cho báo cáo T1:
                                - Điều kiện đo
                                - Độ lặp lại (Mean, SD, Min, Max, Range)
                                - Sai số đối chiếu (Bias, MAE, RMSE, Max |Δ|) so với Consensus Mean (hoặc thiết bị tham chiếu)
                                - Ma trận tương quan Pearson r & sai lệch cặp (S1-S2, S1-S3, S2-S3)
                                - Bảng mẫu 10 dòng tiêu biểu (seq = 1, 10, 20, ..., 100)
  3. Ảnh đồ thị (.png nếu có matplotlib, hoặc .svg thuần Python không cần thư viện):
     - <name>_timeseries.png/.svg  : Biểu đồ Nhiệt độ & Độ ẩm của 3 cảm biến theo 100 mẫu
     - <name>_correlation.png/.svg : Biểu đồ tương quan & sai số giữa 3 cảm biến

Cách chạy:
  1) Đọc trực tiếp từ cổng COM:
       python t1_serial_logger.py --port COM21 --out-dir D:\\Studyspace\\WSN\\T1\\data --env "Phòng lab, 3 SHT30 đặt sát nhau"

  2) Phân tích từ file log đã lưu (không cần pyserial):
       python t1_serial_logger.py --from-log monitor.txt --out-dir D:\\Studyspace\\WSN\\T1\\data

  3) Tùy chọn: nếu có đo thêm nhiệt kế/ẩm kế tham chiếu ngoài, truyền --ref-temp / --ref-rh:
       python t1_serial_logger.py --port COM21 --ref-temp 26.5 --ref-rh 65.0
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CSV_HEADERS = [
    "timestamp",
    "seq",
    "ts_ms",
    "t1_c",
    "rh1_pct",
    "t2_c",
    "rh2_pct",
    "t3_c",
    "rh3_pct",
    "t_ref_mean_c",
    "rh_ref_mean_pct",
    "err_t1_c",
    "err_t2_c",
    "err_t3_c",
    "err_rh1_pct",
    "err_rh2_pct",
    "err_rh3_pct",
    "ok_mask",
]


def parse_float(val: str) -> Optional[float]:
    val = val.strip()
    if not val:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def fmt(val: Optional[float], digits: int = 2) -> str:
    if val is None:
        return "--"
    return f"{val:.{digits}f}"


def pearson_r(xs: List[float], ys: List[float]) -> Optional[float]:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return num / (dx * dy)


def repeatability_stats(vals: List[float]) -> Dict[str, Optional[float]]:
    if not vals:
        return {"n": 0, "mean": None, "std": None, "min": None, "max": None, "range": None}
    mn = min(vals)
    mx = max(vals)
    return {
        "n": len(vals),
        "mean": statistics.mean(vals),
        "std": statistics.stdev(vals) if len(vals) >= 2 else 0.0,
        "min": mn,
        "max": mx,
        "range": mx - mn,
    }


def error_stats(errs: List[float]) -> Dict[str, Optional[float]]:
    if not errs:
        return {"n": 0, "bias": None, "mae": None, "rmse": None, "max_abs": None}
    abs_e = [abs(e) for e in errs]
    return {
        "n": len(errs),
        "bias": sum(errs) / len(errs),
        "mae": sum(abs_e) / len(abs_e),
        "rmse": math.sqrt(sum(e * e for e in errs) / len(errs)),
        "max_abs": max(abs_e),
    }


def pairwise_stats(
    rows: List[Dict[str, object]], key_a: str, key_b: str
) -> Dict[str, Optional[float]]:
    xs: List[float] = []
    ys: List[float] = []
    for r in rows:
        va = r.get(key_a)
        vb = r.get(key_b)
        if isinstance(va, float) and isinstance(vb, float):
            xs.append(va)
            ys.append(vb)
    if not xs:
        return {"n": 0, "r": None, "bias": None, "mae": None, "rmse": None, "max_abs": None}
    diffs = [a - b for a, b in zip(xs, ys)]
    est = error_stats(diffs)
    est["r"] = pearson_r(xs, ys)
    return est


def build_report_markdown(
    rows: List[Dict[str, object]],
    env_note: str,
    ref_temp: Optional[float],
    ref_rh: Optional[float],
    start_ts: str,
    end_ts: str,
    chart_files: List[str],
) -> str:
    n_total = len(rows)
    n_all3 = sum(1 for r in rows if r.get("ok_mask") == 7)
    ref_mode = (
        f"Thiết bị tham chiếu ngoài (`T_ref = {ref_temp:.2f} °C`"
        + (f", `RH_ref = {ref_rh:.2f} %`" if ref_rh is not None else "")
        + ") kết hợp đối chiếu chéo 3 cảm biến SHT30"
        if ref_temp is not None
        else "Đối chiếu chéo 3 cảm biến SHT30 đặt sát nhau (lấy **Consensus Mean** = trung bình 3 cảm biến tại từng thời điểm làm chuẩn tham chiếu thay thế)"
    )

    md: List[str] = []
    md.append("# Kết quả thực nghiệm T1 — Đánh giá cảm biến nhiệt độ & độ ẩm SHT30")
    md.append("")
    md.append("## 1. Điều kiện đo")
    md.append(f"- **Thời gian đo:** `{start_ts}` → `{end_ts}`")
    md.append(f"- **Môi trường / vị trí:** {env_note}")
    md.append(f"- **Phần cứng:** 1× ESP32-C6 + 3× SHT30 (S1: `GPIO6/7`, S2: `GPIO4/5`, S3: `GPIO2/3`), truyền log trực tiếp qua UART (không Wi-Fi).")
    md.append(f"- **Cỡ mẫu:** `M = {n_total}` mẫu (đủ cả 3 cảm biến & đạt CRC-8: `{n_all3}/{n_total}` = `{fmt(100.0 * n_all3 / max(n_total, 1), 1)}%`).")
    md.append(f"- **Phương pháp đối chiếu:** {ref_mode}.")
    md.append("")

    md.append("## 2. Độ lặp lại (Repeatability) của từng cảm biến")
    md.append("")
    md.append("### Nhiệt độ (°C)")
    md.append("| Cảm biến | Số mẫu (n) | Trung bình (°C) | Độ lệch chuẩn SD (°C) | Min (°C) | Max (°C) | Biên độ Max−Min (°C) |")
    md.append("|---|---:|---:|---:|---:|---:|---:|")
    for name, key in [("S1", "t1_c"), ("S2", "t2_c"), ("S3", "t3_c")]:
        vals = [r[key] for r in rows if isinstance(r.get(key), float)]
        st = repeatability_stats(vals)
        md.append(
            f"| **{name}** | {st['n']} | {fmt(st['mean'], 2)} | {fmt(st['std'], 3)} | "
            f"{fmt(st['min'], 2)} | {fmt(st['max'], 2)} | {fmt(st['range'], 2)} |"
        )
    md.append("")

    md.append("### Độ ẩm (%RH)")
    md.append("| Cảm biến | Số mẫu (n) | Trung bình (%RH) | Độ lệch chuẩn SD (%RH) | Min (%RH) | Max (%RH) | Biên độ Max−Min (%RH) |")
    md.append("|---|---:|---:|---:|---:|---:|---:|")
    for name, key in [("S1", "rh1_pct"), ("S2", "rh2_pct"), ("S3", "rh3_pct")]:
        vals = [r[key] for r in rows if isinstance(r.get(key), float)]
        st = repeatability_stats(vals)
        md.append(
            f"| **{name}** | {st['n']} | {fmt(st['mean'], 2)} | {fmt(st['std'], 3)} | "
            f"{fmt(st['min'], 2)} | {fmt(st['max'], 2)} | {fmt(st['range'], 2)} |"
        )
    md.append("")

    md.append("## 3. Sai số đối chiếu & Tương quan giữa 3 cảm biến")
    md.append("")
    md.append("### 3.1. Sai số so với chuẩn tham chiếu (`Consensus Mean`" + (f" / `T_ref={ref_temp:.2f}°C`" if ref_temp is not None else "") + ")")
    md.append("| Cảm biến | Bias T (°C) | MAE T (°C) | RMSE T (°C) | Max \\|ΔT\\| (°C) | Đánh giá T (≤ 0,5°C) | MAE RH (%) | Max \\|ΔRH\\| (%) |")
    md.append("|---|---:|---:|---:|---:|---|---:|---:|")
    for name, tk, rhk in [("S1", "err_t1_c", "err_rh1_pct"), ("S2", "err_t2_c", "err_rh2_pct"), ("S3", "err_t3_c", "err_rh3_pct")]:
        et = error_stats([r[tk] for r in rows if isinstance(r.get(tk), float)])
        erh = error_stats([r[rhk] for r in rows if isinstance(r.get(rhk), float)])
        verdict = "ĐẠT" if (et["max_abs"] is not None and et["max_abs"] <= 0.5) else "CẦN XEM LẠI"
        md.append(
            f"| **{name}** | {fmt(et['bias'], 3)} | {fmt(et['mae'], 3)} | {fmt(et['rmse'], 3)} | "
            f"{fmt(et['max_abs'], 2)} | **{verdict}** | {fmt(erh['mae'], 3)} | {fmt(erh['max_abs'], 2)} |"
        )
    md.append("")

    md.append("### 3.2. Tương quan Pearson `r` & Sai lệch từng cặp cảm biến")
    md.append("| Cặp cảm biến | Pearson `r` (T) | MAE ΔT (°C) | Max \\|ΔT\\| (°C) | Pearson `r` (RH) | MAE ΔRH (%) | Max \\|ΔRH\\| (%) |")
    md.append("|---|---:|---:|---:|---:|---:|---:|")
    for pair, ta, tb, ha, hb in [
        ("S1 – S2", "t1_c", "t2_c", "rh1_pct", "rh2_pct"),
        ("S1 – S3", "t1_c", "t3_c", "rh1_pct", "rh3_pct"),
        ("S2 – S3", "t2_c", "t3_c", "rh2_pct", "rh3_pct"),
    ]:
        pt = pairwise_stats(rows, ta, tb)
        ph = pairwise_stats(rows, ha, hb)
        md.append(
            f"| **{pair}** | {fmt(pt['r'], 4)} | {fmt(pt['mae'], 3)} | {fmt(pt['max_abs'], 2)} | "
            f"{fmt(ph['r'], 4)} | {fmt(ph['mae'], 3)} | {fmt(ph['max_abs'], 2)} |"
        )
    md.append("")

    md.append("## 4. Bảng mẫu dữ liệu (trích 10 mốc từ 100 mẫu)")
    md.append("| STT (`seq`) | Thời gian | T1 (°C) | T2 (°C) | T3 (°C) | T chuẩn (°C) | Max \\|ΔT\\| (°C) | RH1 (%) | RH2 (%) | RH3 (%) |")
    md.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    if rows:
        if len(rows) <= 10:
            picked = rows
        else:
            idxs = [0] + [min(len(rows) - 1, i) for i in range(9, len(rows), 10)]
            if idxs[-1] != len(rows) - 1:
                idxs[-1] = len(rows) - 1
            picked = [rows[i] for i in sorted(set(idxs))]
        for r in picked:
            errs = [abs(r[k]) for k in ("err_t1_c", "err_t2_c", "err_t3_c") if isinstance(r.get(k), float)]
            max_e = max(errs) if errs else None
            ts_short = str(r.get("timestamp", "")).split(" ")[-1]
            md.append(
                f"| {r['seq']} | {ts_short} | {fmt(r.get('t1_c'), 2)} | {fmt(r.get('t2_c'), 2)} | "
                f"{fmt(r.get('t3_c'), 2)} | {fmt(r.get('t_ref_mean_c'), 2)} | {fmt(max_e, 2)} | "
                f"{fmt(r.get('rh1_pct'), 2)} | {fmt(r.get('rh2_pct'), 2)} | {fmt(r.get('rh3_pct'), 2)} |"
            )
    md.append("")

    md.append("## 5. Ảnh / Biểu đồ minh chứng đã xuất")
    if chart_files:
        for cf in chart_files:
            md.append(f"- `{cf}`")
    else:
        md.append("- Chưa có đủ dữ liệu để vẽ biểu đồ.")
    md.append("- *(Chụp thêm 1 ảnh bố trí thực tế 3 cảm biến SHT30 đặt sát nhau trên bo ESP32-C6 để chèn kèm vào báo cáo.)*")
    md.append("")
    return "\n".join(md)


def generate_svg_timeseries(rows: List[Dict[str, object]], out_path: Path) -> bool:
    """Fallback vẽ biểu đồ SVG thuần Python khi máy chưa cài matplotlib."""
    if not rows:
        return False
    W, H = 960, 560
    colors = {"S1": "#e11d48", "S2": "#2563eb", "S3": "#059669"}

    def panel_svg(y_off: int, title: str, unit: str, keys: List[Tuple[str, str]]) -> str:
        padL, padR, padT, padB = 64, 24, 34, 32
        pW = W - padL - padR
        pH = 210 - padT - padB
        all_v = [r[k] for r in rows for _, k in keys if isinstance(r.get(k), float)]
        if not all_v:
            return ""
        ymin, ymax = min(all_v), max(all_v)
        span = max(ymax - ymin, 0.5)
        ymin -= span * 0.15
        ymax += span * 0.15
        n = max(len(rows) - 1, 1)

        parts = [f'<g transform="translate(0,{y_off})">']
        parts.append(f'<text x="{padL}" y="20" font-size="14" font-weight="bold" fill="#0f172a">{title}</text>')
        for i in range(5):
            frac = i / 4
            y = padT + pH * (1 - frac)
            val = ymin + (ymax - ymin) * frac
            parts.append(f'<line x1="{padL}" y1="{y:.1f}" x2="{W - padR}" y2="{y:.1f}" stroke="#e2e8f0" />')
            parts.append(f'<text x="{padL - 8}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="#475569">{val:.2f}{unit}</text>')

        for name, key in keys:
            pts = []
            for idx, r in enumerate(rows):
                v = r.get(key)
                if isinstance(v, float):
                    x = padL + (idx / n) * pW
                    y = padT + (1 - (v - ymin) / (ymax - ymin)) * pH
                    pts.append(f"{x:.1f},{y:.1f}")
            if pts:
                parts.append(f'<polyline fill="none" stroke="{colors[name]}" stroke-width="2" points="{" ".join(pts)}" />')

        # Legend
        lx = W - 210
        for idx, (name, _) in enumerate(keys):
            x = lx + idx * 62
            parts.append(f'<rect x="{x}" y="10" width="12" height="4" fill="{colors[name]}" />')
            parts.append(f'<text x="{x + 16}" y="16" font-size="11" fill="#334155">{name}</text>')
        parts.append("</g>")
        return "\n".join(parts)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#ffffff;font-family:Segoe UI,Arial,sans-serif">',
        '<text x="480" y="28" font-size="17" font-weight="bold" text-anchor="middle" fill="#0f172a">Test T1 — Đối chiếu 3 cảm biến SHT30 (100 mẫu)</text>',
        panel_svg(44, "Nhiệt độ (°C) theo thứ tự mẫu", "°C", [("S1", "t1_c"), ("S2", "t2_c"), ("S3", "t3_c")]),
        panel_svg(290, "Độ ẩm (%RH) theo thứ tự mẫu", "%", [("S1", "rh1_pct"), ("S2", "rh2_pct"), ("S3", "rh3_pct")]),
        "</svg>",
    ]
    out_path.write_text("\n".join(svg), encoding="utf-8")
    return True


def generate_charts(rows: List[Dict[str, object]], out_dir: Path, base_name: str) -> List[str]:
    if not rows:
        return []
    generated: List[str] = []
    try:
        import matplotlib  # type: ignore
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore

        seqs = [int(r["seq"]) for r in rows]

        # 1. Time-series chart (Temperature + Humidity)
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.4), sharex=True)
        for label, tk, rhk, col in [
            ("S1 (GPIO6/7)", "t1_c", "rh1_pct", "#e11d48"),
            ("S2 (GPIO4/5)", "t2_c", "rh2_pct", "#2563eb"),
            ("S3 (GPIO2/3)", "t3_c", "rh3_pct", "#059669"),
        ]:
            ts = [r[tk] if isinstance(r.get(tk), float) else float("nan") for r in rows]
            rhs = [r[rhk] if isinstance(r.get(rhk), float) else float("nan") for r in rows]
            ax1.plot(seqs, ts, label=label, color=col, linewidth=1.6)
            ax2.plot(seqs, rhs, label=label, color=col, linewidth=1.6)

        ax1.set_title(f"Test T1 — Đối chiếu 3 cảm biến SHT30 (N = {len(rows)} mẫu)", fontsize=13, fontweight="bold")
        ax1.set_ylabel("Nhiệt độ (°C)")
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc="best")

        ax2.set_ylabel("Độ ẩm (%RH)")
        ax2.set_xlabel("Thứ tự mẫu (seq)")
        ax2.grid(True, alpha=0.3)
        ax2.legend(loc="best")

        p1 = out_dir / f"{base_name}_timeseries.png"
        fig.tight_layout()
        fig.savefig(p1, dpi=220)
        plt.close(fig)
        generated.append(p1.name)

        # 2. Pairwise correlation scatter (Temperature)
        fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
        pairs = [("S1 vs S2", "t1_c", "t2_c"), ("S1 vs S3", "t1_c", "t3_c"), ("S2 vs S3", "t2_c", "t3_c")]
        for ax, (title, ka, kb) in zip(axes, pairs):
            xs, ys = [], []
            for r in rows:
                va, vb = r.get(ka), r.get(kb)
                if isinstance(va, float) and isinstance(vb, float):
                    xs.append(va)
                    ys.append(vb)
            if xs:
                st = pairwise_stats(rows, ka, kb)
                lo = min(min(xs), min(ys)) - 0.2
                hi = max(max(xs), max(ys)) + 0.2
                ax.scatter(xs, ys, s=22, alpha=0.75, color="#2563eb")
                ax.plot([lo, hi], [lo, hi], "r--", linewidth=1.2, label="y = x")
                ax.set_xlim(lo, hi)
                ax.set_ylim(lo, hi)
                ax.set_title(f"{title}\nr={fmt(st['r'], 4)} | MAE={fmt(st['mae'], 2)}°C", fontsize=10)
                ax.set_xlabel(f"{ka.upper()} (°C)")
                ax.set_ylabel(f"{kb.upper()} (°C)")
                ax.grid(True, alpha=0.3)
                ax.legend(loc="upper left", fontsize=8)
        p2 = out_dir / f"{base_name}_correlation.png"
        fig.tight_layout()
        fig.savefig(p2, dpi=220)
        plt.close(fig)
        generated.append(p2.name)
    except ImportError:
        p_svg = out_dir / f"{base_name}_timeseries.svg"
        if generate_svg_timeseries(rows, p_svg):
            generated.append(p_svg.name)
    return generated


def process_line(
    line: str,
    writer: csv.writer,
    rows: List[Dict[str, object]],
    ref_temp: Optional[float],
    ref_rh: Optional[float],
) -> Tuple[bool, bool]:
    s = line.strip()
    if s.startswith("T1_DONE"):
        return False, True

    idx = s.find("T1_CSV,")
    if idx < 0:
        return False, False

    parts = s[idx:].split(",")
    if len(parts) < 10:
        return False, False

    ts_now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    seq_s, ts_ms_s, t1_s, rh1_s, t2_s, rh2_s, t3_s, rh3_s, mask_s = parts[1:10]

    t1, rh1 = parse_float(t1_s), parse_float(rh1_s)
    t2, rh2 = parse_float(t2_s), parse_float(rh2_s)
    t3, rh3 = parse_float(t3_s), parse_float(rh3_s)

    t_valid = [v for v in (t1, t2, t3) if v is not None]
    rh_valid = [v for v in (rh1, rh2, rh3) if v is not None]
    t_base = ref_temp if ref_temp is not None else (statistics.mean(t_valid) if t_valid else None)
    rh_base = ref_rh if ref_rh is not None else (statistics.mean(rh_valid) if rh_valid else None)

    et1 = (t1 - t_base) if (t1 is not None and t_base is not None) else None
    et2 = (t2 - t_base) if (t2 is not None and t_base is not None) else None
    et3 = (t3 - t_base) if (t3 is not None and t_base is not None) else None
    eh1 = (rh1 - rh_base) if (rh1 is not None and rh_base is not None) else None
    eh2 = (rh2 - rh_base) if (rh2 is not None and rh_base is not None) else None
    eh3 = (rh3 - rh_base) if (rh3 is not None and rh_base is not None) else None

    def csv_f(v: Optional[float]) -> str:
        return f"{v:.3f}" if v is not None else ""

    writer.writerow([
        ts_now, seq_s, ts_ms_s,
        t1_s, rh1_s, t2_s, rh2_s, t3_s, rh3_s,
        csv_f(t_base), csv_f(rh_base),
        csv_f(et1), csv_f(et2), csv_f(et3),
        csv_f(eh1), csv_f(eh2), csv_f(eh3),
        mask_s,
    ])
    rows.append({
        "timestamp": ts_now,
        "seq": int(seq_s) if seq_s.isdigit() else len(rows) + 1,
        "t1_c": t1, "rh1_pct": rh1,
        "t2_c": t2, "rh2_pct": rh2,
        "t3_c": t3, "rh3_pct": rh3,
        "t_ref_mean_c": t_base, "rh_ref_mean_pct": rh_base,
        "err_t1_c": et1, "err_t2_c": et2, "err_t3_c": et3,
        "err_rh1_pct": eh1, "err_rh2_pct": eh2, "err_rh3_pct": eh3,
        "ok_mask": int(mask_s) if mask_s.isdigit() else 0,
    })
    print(
        f"[seq={seq_s:>3}] S1=({t1_s or '--'}°C,{rh1_s or '--'}%) | "
        f"S2=({t2_s or '--'}°C,{rh2_s or '--'}%) | "
        f"S3=({t3_s or '--'}°C,{rh3_s or '--'}%) | mean={fmt(t_base, 2)}°C"
    )
    return True, False


def main() -> None:
    parser = argparse.ArgumentParser(description="WSN T1 3-Sensor Logger, Report Table & Chart Generator")
    parser.add_argument("--port", help="Cổng COM của ESP32-C6 (ví dụ: COM21)")
    parser.add_argument("--baud", type=int, default=115200, help="Baudrate UART (mặc định: 115200)")
    parser.add_argument("--from-log", help="Đọc từ file text log có sẵn thay vì cổng COM")
    parser.add_argument("--out-dir", default="./data", help="Thư mục lưu CSV, bảng báo cáo và ảnh đồ thị")
    parser.add_argument("--name", default="T1_correlation", help="Tên gốc file xuất (mặc định: T1_correlation)")
    parser.add_argument("--max-samples", type=int, default=100, help="Số mẫu tối đa tự dừng (mặc định: 100)")
    parser.add_argument("--env", default="Trong phòng, 3 cảm biến SHT30 đặt sát nhau (cách nhau < 2 cm)", help="Mô tả điều kiện đo ghi vào báo cáo")
    parser.add_argument("--ref-temp", type=float, default=None, help="Nhiệt độ thiết bị tham chiếu ngoài (°C), bỏ trống để dùng Consensus Mean 3 cảm biến")
    parser.add_argument("--ref-rh", type=float, default=None, help="Độ ẩm thiết bị tham chiếu ngoài (%RH), bỏ trống để dùng Consensus Mean 3 cảm biến")
    args = parser.parse_args()

    if not args.port and not args.from_log:
        parser.error("Cần truyền --port COMx hoặc --from-log <file>.")

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{args.name}.csv"
    report_path = out_dir / f"{args.name}_report_tables.md"

    rows: List[Dict[str, object]] = []
    start_ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADERS)

        if args.from_log:
            log_path = Path(args.from_log)
            if not log_path.exists():
                sys.exit(f"Không tìm thấy file log: {log_path}")
            with open(log_path, "r", encoding="utf-8", errors="ignore") as lf:
                for line in lf:
                    _, done = process_line(line, writer, rows, args.ref_temp, args.ref_rh)
                    if done or (args.max_samples > 0 and len(rows) >= args.max_samples):
                        break
        else:
            try:
                import serial  # type: ignore
            except ImportError:
                sys.exit("Chưa cài pyserial. Chạy: pip install pyserial  (hoặc dùng --from-log <file>)")

            print(f"[T1] Đang lắng nghe {args.port} @ {args.baud} bps -> {csv_path}")
            print("[T1] Nhấn nút RESET trên ESP32-C6 để bắt đầu đo 100 mẫu (Ctrl+C để dừng sớm).")
            try:
                with serial.Serial(args.port, args.baud, timeout=1.0) as ser:
                    while True:
                        raw = ser.readline()
                        if not raw:
                            continue
                        line = raw.decode("utf-8", errors="ignore")
                        parsed, done = process_line(line, writer, rows, args.ref_temp, args.ref_rh)
                        if parsed:
                            f.flush()
                        if done or (args.max_samples > 0 and len(rows) >= args.max_samples):
                            break
            except KeyboardInterrupt:
                print("\n[T1] Đã dừng thu log theo yêu cầu người dùng.")

    end_ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    chart_files = generate_charts(rows, out_dir, args.name)
    report_md = build_report_markdown(
        rows=rows,
        env_note=args.env,
        ref_temp=args.ref_temp,
        ref_rh=args.ref_rh,
        start_ts=start_ts,
        end_ts=end_ts,
        chart_files=chart_files,
    )
    report_path.write_text(report_md, encoding="utf-8")

    print("\n" + report_md)
    print(f"[OK] CSV dữ liệu 100 mẫu : {csv_path}")
    print(f"[OK] Bảng báo cáo T1     : {report_path}")
    for cf in chart_files:
        print(f"[OK] Ảnh biểu đồ         : {out_dir / cf}")


if __name__ == "__main__":
    main()
