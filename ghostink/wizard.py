"""First-boot setup page: pick a panel, see it light up, keep it.

The Pi can't ask a write-only SPI panel what it is, so we ask you instead.
Each "Try" runs the test card in a separate process with a timeout, because
the wrong driver can wait forever on a BUSY pin that never changes.
"""

import html
import json
import logging
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from . import config as configmod
from .panels import catalog

log = logging.getLogger("ghostink.wizard")

TRY_TIMEOUT_S = 45
ROTATIONS = {"-1": "panel default", "0": "0°", "90": "90°", "180": "180°", "270": "270°"}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ghostink setup</title>
<style>
  body {{ font: 16px/1.45 ui-monospace, Menlo, Consolas, monospace; max-width: 40rem;
         margin: 2rem auto; padding: 0 1rem; background: #fff; color: #000; }}
  h1 {{ font-size: 1.6rem; margin: 0 0 .25rem; letter-spacing: .02em; }}
  p.lede {{ margin-top: 0; }}
  .panel {{ display: flex; align-items: center; justify-content: space-between; gap: 1rem;
           border: 2px solid #000; padding: .6rem .8rem; margin: .5rem 0; }}
  .panel.lit {{ background: #000; color: #fff; }}
  button {{ font: inherit; border: 2px solid currentColor; background: none; color: inherit;
           padding: .35rem .8rem; cursor: pointer; white-space: nowrap; }}
  button:disabled {{ opacity: .35; cursor: default; }}
  #status {{ min-height: 3rem; border-left: 4px solid #000; padding: .4rem .8rem; margin: 1rem 0; }}
  label {{ display: block; margin: 1rem 0 .3rem; }}
  select {{ font: inherit; padding: .2rem; }}
  .use {{ display: none; margin-left: .5rem; }}
  .lit .use {{ display: inline-block; }}
  small {{ color: #444; }}
  p.why {{ background: #000; color: #fff; padding: .6rem .8rem; }}
</style></head>
<body>
<h1>ghostink setup</h1>
{why}<p class="lede">Which panel did you wire up? Hit <b>Try</b> and watch the screen.
When it says <b>IT WORKS</b>, keep that one.</p>

<label for="rot">Rotation</label>
<select id="rot">{rotations}</select>
<small>Upside down or sideways? Change this and try again.</small>

<div id="status">Nothing tried yet.</div>
{panels}
<p><small>Nothing at all, whichever you try? It's usually a wire: check them against the
<a href="https://github.com/taylordanger/ghostpios/blob/main/GUIDE.md#wiring">wiring table</a>, with the Pi unplugged.</small></p>

<script>
const statusBox = document.getElementById('status');
const buttons = () => document.querySelectorAll('button');
function busy(on) {{ buttons().forEach(b => b.disabled = on); }}
async function tryPanel(name) {{
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('lit'));
  busy(true);
  statusBox.textContent = 'Drawing the test card on ' + name + '... (a full refresh takes a few seconds)';
  const rot = document.getElementById('rot').value;
  await fetch('/try', {{method: 'POST', body: new URLSearchParams({{panel: name, rotate: rot}})}});
  let s;
  do {{
    await new Promise(r => setTimeout(r, 700));
    s = await (await fetch('/status')).json();
  }} while (s.state === 'running');
  busy(false);
  statusBox.textContent = s.message;
  if (s.state === 'done') document.getElementById('p-' + name).classList.add('lit');
}}
async function usePanel(name) {{
  busy(true);
  const rot = document.getElementById('rot').value;
  const r = await fetch('/use', {{method: 'POST', body: new URLSearchParams({{panel: name, rotate: rot}})}});
  statusBox.textContent = (await r.json()).message;
}}
</script>
</body></html>
"""


def _panel_rows():
    rows = []
    for name, label in catalog():
        n = html.escape(name)
        rows.append(
            f'<div class="panel" id="p-{n}"><span>{html.escape(label)}<br><small>{n}</small></span>'
            f'<span><button onclick="tryPanel(\'{n}\')">Try</button>'
            f'<button class="use" onclick="usePanel(\'{n}\')">Use this panel</button></span></div>')
    return "\n".join(rows)


class Wizard:
    def __init__(self, cfg, why=""):
        self.cfg = cfg
        self.why = why                 # what went wrong, if that's why we're asking
        self.known = {name for name, _ in catalog()}
        self.state = {"state": "idle", "message": "Nothing tried yet."}
        self.lock = threading.Lock()
        self.chosen = threading.Event()
        self.choice = None

    def _run_try(self, panel, rotate):
        cmd = [sys.executable, "-P", "-m", "ghostink", "testcard", "--panel", panel, "--rotate", rotate]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=TRY_TIMEOUT_S)
            if res.returncode == 0:
                msg = ("Sent. If the panel now says IT WORKS, click 'Use this panel'. "
                       "Blank or scrambled? Try the next one.")
                new = {"state": "done", "message": msg}
            else:
                tail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["unknown error"]
                new = {"state": "error", "message": f"That driver errored out: {tail[0]}"}
        except subprocess.TimeoutExpired:
            new = {"state": "timeout", "message":
                   f"No answer from the panel after {TRY_TIMEOUT_S} s: its BUSY pin never cleared. "
                   "Probably not this model (or a loose BUSY wire). Try another."}
        with self.lock:
            self.state = new

    def handler(self):
        wiz = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                log.debug(fmt, *args)

            def _send(self, code, body, ctype="application/json"):
                data = body.encode() if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _form(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 4096)).decode()
                return {k: v[0] for k, v in parse_qs(raw).items()}

            def _validated(self, form):
                panel, rotate = form.get("panel", ""), form.get("rotate", "-1")
                if panel not in wiz.known or rotate not in ROTATIONS:
                    self._send(400, json.dumps({"message": "unknown panel or rotation"}))
                    return None
                return panel, rotate

            def do_GET(self):
                if self.path == "/":
                    rot = "".join(f'<option value="{k}">{v}</option>' for k, v in ROTATIONS.items())
                    why = f'<p class="why">{html.escape(wiz.why)}</p>\n' if wiz.why else ""
                    self._send(200, PAGE.format(panels=_panel_rows(), rotations=rot, why=why), "text/html")
                elif self.path == "/status":
                    with wiz.lock:
                        self._send(200, json.dumps(wiz.state))
                else:
                    self._send(404, json.dumps({"message": "not found"}))

            def do_POST(self):
                form = self._form()
                if self.path == "/try":
                    picked = self._validated(form)
                    if not picked:
                        return
                    with wiz.lock:
                        if wiz.state["state"] == "running":
                            self._send(409, json.dumps({"message": "already drawing, hang on"}))
                            return
                        wiz.state = {"state": "running", "message": f"Trying {picked[0]}..."}
                    threading.Thread(target=wiz._run_try, args=picked, daemon=True).start()
                    self._send(202, json.dumps({"message": "started"}))
                elif self.path == "/use":
                    picked = self._validated(form)
                    if not picked:
                        return
                    path = configmod.save_panel(*picked)
                    wiz.choice = picked[0]
                    self._send(200, json.dumps({"message": f"Saved to {path}. Starting up, give it a few seconds."}))
                    wiz.chosen.set()
                else:
                    self._send(404, json.dumps({"message": "not found"}))

        return H

    def serve(self):
        server = ThreadingHTTPServer(("0.0.0.0", self.cfg.wizard_port), self.handler())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host = socket.gethostname()
        log.info("no panel configured. Open http://%s.local:%d to pick one", host, self.cfg.wizard_port)
        self.chosen.wait()
        server.shutdown()
        server.server_close()
        return self.choice
