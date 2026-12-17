"""Loopback-only, read-only dashboard for a running Worker process."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>VentilatingAI 节点面板</title>
<style>
:root{color-scheme:dark;--bg:#08111f;--card:#111e31;--muted:#9eb0c7;--accent:#67e8c2}*{box-sizing:border-box}
body{margin:0;background:radial-gradient(circle at 10% 0,#193a50,var(--bg) 45%);color:#ecf5ff;font:16px system-ui,sans-serif;min-height:100vh}
main{max-width:960px;margin:0 auto;padding:42px 20px}header{display:flex;align-items:center;justify-content:space-between;gap:20px;margin-bottom:26px}
h1{font-size:clamp(26px,5vw,42px);margin:0;letter-spacing:-.04em}.badge{color:var(--accent);border:1px solid #285e57;border-radius:99px;padding:8px 12px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}.card{background:linear-gradient(145deg,#15253b,#0e1929);border:1px solid #263a52;border-radius:18px;padding:22px;min-height:136px;box-shadow:0 12px 30px #0003}.label{color:var(--muted);font-size:14px}.value{font-size:34px;font-weight:750;margin-top:14px;letter-spacing:-.04em}.unit{font-size:15px;color:var(--muted);font-weight:500}.foot{color:var(--muted);font-size:13px;margin-top:22px;line-height:1.6}.positive{color:var(--accent)}.negative{color:#ff9d9d}
</style><main><header><h1>节点贡献面板</h1><span class="badge" id="status">正在连接…</span></header>
<section class="grid"><article class="card"><div class="label">节点</div><div class="value" id="worker">—</div></article><article class="card"><div class="label">在线状态</div><div class="value" id="online">—</div></article><article class="card"><div class="label">完成任务</div><div class="value"><span id="tasks">—</span> <span class="unit">个</span></div></article><article class="card"><div class="label">累计点数</div><div class="value"><span id="points">—</span> <span class="unit">点</span></div></article><article class="card"><div class="label">当前信誉</div><div class="value" id="rep">—</div></article><article class="card"><div class="label">近 30 天信誉变化</div><div class="value" id="delta">—</div></article></section>
<p class="foot">数据由节点通过签名连接读取。点数仅为本地账本中的奖励单位，不可转让或提现。自动刷新间隔为 15 秒；信誉变化历史从升级到 0.4.0 后开始累计。</p></main>
<script>
async function refresh(){try{const r=await fetch('/api/stats',{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);const d=await r.json();document.querySelector('#worker').textContent=d.worker_id;document.querySelector('#online').textContent=d.online?'在线':'离线';document.querySelector('#tasks').textContent=d.completed_tasks;document.querySelector('#points').textContent=d.points_earned;document.querySelector('#rep').textContent=Number(d.reputation).toFixed(2);const x=Number(d.reputation_change_30d);const el=document.querySelector('#delta');el.textContent=(x>0?'+':'')+x.toFixed(2);el.className='value '+(x>0?'positive':x<0?'negative':'');document.querySelector('#status').textContent='已更新 · '+new Date().toLocaleTimeString()}catch(e){document.querySelector('#status').textContent='Coordinator 暂不可达';}}
refresh();setInterval(refresh,15000);
</script></html>"""


def start_dashboard(port: int, fetch_stats):
    """Start an unauthenticated, read-only dashboard bound strictly to IPv4 loopback."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").lower()
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(403)
                return
            if self.path == "/":
                payload = PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path == "/api/stats":
                import json
                try:
                    payload = json.dumps(fetch_stats(), ensure_ascii=False).encode("utf-8")
                except Exception:
                    self.send_error(503, "Coordinator temporarily unavailable")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_error(404)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = Thread(target=server.serve_forever, name="vai-dashboard", daemon=True)
    thread.start()
    return server
