from pathlib import Path
import sys
a,b=[Path(x).read_text('utf-8-sig') for x in sys.argv[1:]]
def html(x):return x[x.index('INDEX_HTML ='):x.index('</html>')+7]
h=html(a)
h=h.replace('25 mẫu mới nhất','30 gói gần nhất').replace('Đang chờ dữ liệu nhiệt độ & độ ẩm từ các nút...', 'Đang chờ dữ liệu…')
h=h.replace('<a class="btn btn-outline" href="/download.csv"', '<a class="btn btn-outline" href="/download.log">Tải log</a>\n      <a class="btn btn-outline" href="/download.csv"')
h=h.replace('<button class="btn btn-primary" onclick="startSession()">','''<label for="mInput">M (gói)</label>
      <input type="number" id="mInput" value="100" min="1" max="10000" style="width:82px;padding:8px" />
      <button class="btn btn-primary" onclick="startSession()">''')
h=h.replace('    presetsLoaded = true;', '    document.getElementById("mInput").value = data.expected_m;\n    presetsLoaded = true;')
h=h.replace('  await fetch("/api/session", {','''  const input = document.getElementById("mInput");
  if (!input.reportValidity() || !input.value) return;
  if (!confirm("Bắt đầu phiên " + name + "? Nếu trùng tên, CSV và log cũ sẽ bị ghi đè.")) return;
  const response = await fetch("/api/session", {''').replace('session: name })','session: name, expected_m: input.valueAsNumber })').replace('  poll();\n}', '  poll();\n}',1)
h=h.replace('  poll();\n}\n\nasync function toggle','  if (!response.ok) return alert("Không thể bắt đầu phiên đo.");\n  poll();\n}\n\nasync function toggle')
h=h.replace('  <section class="bottom-grid">','''  <details id="network" class="card" style="margin-bottom:20px">
    <summary style="cursor:pointer;font-weight:700">Thông số mạng · PDR, PLR, RSSI và RTT</summary>
    <div class="table-wrap"><table>
      <thead><tr><th>Nút</th><th>Qua</th><th>Hop</th><th>RX/M</th><th>Trùng</th><th>PDR</th><th>PLR</th><th>RSSI TB</th><th>RTT TB</th></tr></thead>
      <tbody id="metrics"></tbody>
    </table></div>
    <div class="charts-grid">
      <div><strong>RSSI (dBm)</strong><div class="legend" id="legendRssi"></div><canvas class="chart" id="chartRssi"></canvas></div>
      <div><strong>RTT (ms)</strong><div class="legend" id="legendRtt"></div><canvas class="chart" id="chartRtt"></canvas></div>
    </div>
  </details>
  <section class="bottom-grid">''')
h=h.replace('  const tbody =', '''  if (document.getElementById("network").open) {
    document.getElementById("metrics").innerHTML = data.nodes.map(n => `
      <tr><td>${n.addr}</td><td>${n.sender_addr || "—"}</td><td>${n.hop_count || "—"}</td>
      <td>${n.rx_unique}/${n.expected_m}</td><td>${n.dup_count}</td>
      <td>${fmt(n.pdr_pct,2,"%")}</td><td>${fmt(n.plr_pct,2,"%")}</td>
      <td>${fmt(n.avg_rssi,1," dBm")}</td><td>${fmt(n.avg_rtt,2," ms")}</td></tr>`).join("");
    renderLegend("legendRssi", data.nodes);
    renderLegend("legendRtt", data.nodes);
    drawMultiLineChart("chartRssi", data.nodes, "rssi_dbm", null, null, data.thresholds.rssi_low);
    drawMultiLineChart("chartRtt", data.nodes, "rtt_ms", 0, null, null);
  }
  const tbody =''')
h=h.replace('  } catch (e) {}','''  } catch (e) {
    document.getElementById("liveText").textContent = "Mất kết nối Dashboard";
    console.error(e);
  }''').replace('    if (r.ok) {','    if (!r.ok) throw Error(r.status);\n    {')
h=h.replace('data.simulate ? "SIMULATION LIVE" : "CONNECTED • LIVE"', 'data.simulate ? "SIMULATION LIVE" : (data.total_udp_rx ? "Đã nhận UDP" : "Chờ dữ liệu UDP")')
b=b.replace(html(b),h).replace('        if self.last_rssi is not None and self.last_rssi < THRESHOLDS["rssi_low"]:', '''        rssi_warn = status == "ONLINE" and self.last_rssi is not None and self.last_rssi < THRESHOLDS["rssi_low"]
        if rssi_warn:''').replace('            "alerts": alerts,','            "alerts": alerts,\n            "rssi_warn": rssi_warn,').replace('                "offline_nodes": offline_nodes,','                "offline_nodes": offline_nodes,\n                "weak_rssi_nodes": [n["addr"] for n in nodes_out if n["rssi_warn"]],').replace('                    node.last_rssi = float(rssi)','''                    if float(rssi) < THRESHOLDS["rssi_low"] and (
                        node.last_rssi is None or node.last_rssi >= THRESHOLDS["rssi_low"]
                    ):
                        self._log_event("WARN", addr, f"RSSI yếu: {float(rssi):.0f} dBm")
                    node.last_rssi = float(rssi)''')
Path('Note/candidate.py').write_text(b,'utf-8-sig')
