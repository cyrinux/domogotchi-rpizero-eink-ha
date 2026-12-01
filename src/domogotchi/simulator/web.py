"""Local, dependency-free web preview for the Domogotchi simulator."""

from __future__ import annotations

import json
import logging
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from PIL import Image, ImageDraw

from domogotchi.app.application import Application
from domogotchi.domain.emotion import ALL_EMOTIONS
from domogotchi.mqtt.commands import CommandError, parse_command
from domogotchi.rules.model import VALID_DISPLAY_MODES

LOG = logging.getLogger(__name__)

ACTION_TOPICS = {
    "emotion": "emotion_set",
    "message": "message_set",
    "scene": "scene_set",
    "character": "character_set",
    "mode": "mode_set",
    "notification": "notification_set",
    "refresh": "refresh_set",
    "acknowledge": "acknowledge_set",
    "sleep": "sleep_set",
}

INDEX_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Domogotchi simulator</title>
<style>
:root{--ink:#111;--paper:#f6f4ee;--line:#cfc9bb;--accent:#111;}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:14px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
header{display:flex;align-items:baseline;gap:16px;padding:18px 24px;border-bottom:2px solid var(--ink)}
header h1{font-size:20px;letter-spacing:.08em;margin:0}
header .tag{color:#6a6254}
main{display:grid;grid-template-columns:minmax(280px,1.3fr) minmax(320px,1fr);gap:24px;padding:24px;max-width:1180px;margin:0 auto}
.screen{border:2px solid var(--ink);background:#fff;padding:12px;border-radius:4px}
.screen img{width:100%;image-rendering:pixelated;display:block;background:#fff}
.screen .meta{display:flex;justify-content:space-between;margin-top:8px;color:#6a6254;font-size:12px}
section{border:1px solid var(--line);background:#fff;border-radius:4px;padding:14px;margin-bottom:16px}
section h2{font-size:12px;text-transform:uppercase;letter-spacing:.1em;margin:0 0 10px}
label{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.05em;margin:8px 0 3px;color:#6a6254}
input,select,textarea,button{font:inherit;width:100%;padding:7px 8px;border:1px solid var(--line);background:#fff;border-radius:3px}
button{cursor:pointer;background:var(--ink);color:var(--paper);border-color:var(--ink);margin-top:8px}
button.secondary{background:#fff;color:var(--ink)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.row3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.chips button{width:auto;margin:0;padding:5px 8px;font-size:12px;background:#fff;color:var(--ink)}
pre{white-space:pre-wrap;word-break:break-word;font-size:11px;background:#f2efe6;padding:10px;border-radius:3px;max-height:240px;overflow:auto}
#status{position:fixed;right:18px;bottom:16px;background:var(--ink);color:var(--paper);padding:8px 12px;border-radius:3px;font-size:12px;display:none}
@media(max-width:820px){main{grid-template-columns:1fr}}
</style></head><body>
<header><h1>DOMOGOTCHI</h1><span class="tag">local simulator · production renderer</span></header>
<main>
<div>
  <div class="screen"><img id="screen" alt="Rendered e-paper frame" src="/frame.png">
    <div class="meta"><span id="mode">mode</span><span id="emotion">emotion</span><span id="clock">time</span></div>
  </div>
  <section><h2>Simulate a household event</h2>
    <div class="chips">
      <button data-event="co2">High CO₂</button>
      <button data-event="leak">Water leak</button>
      <button data-event="smoke">Smoke</button>
      <button data-event="vacuum">Vacuum cleaning</button>
      <button data-event="dishes">Dishes done</button>
      <button data-event="arrival">Arrival</button>
      <button data-event="night">Nobody home</button>
    </div>
    <label for="home-json">Structured home state JSON</label>
    <textarea id="home-json" rows="7">{}</textarea>
    <button id="apply-home">Send home state</button>
  </section>
</div>
<div>
  <section><h2>Emotion</h2>
    <div class="row"><select id="emotion-select"></select><button id="clear-emotion" class="secondary">Auto</button></div>
    <label for="message">Custom message (optional)</label>
    <input id="message" maxlength="160" placeholder="Short pet message">
    <button id="send-emotion">Override emotion</button>
  </section>
  <section><h2>Notification</h2>
    <div class="row3">
      <select id="severity"><option value="info">Info</option><option value="warning">Warning</option><option value="critical">Critical</option></select>
      <select id="notif-emotion"></select>
      <input id="notif-duration" type="number" min="1" value="300" title="seconds">
    </div>
    <label for="notif-title">Title</label><input id="notif-title" value="Notification" maxlength="64">
    <label for="notif-message">Message</label><input id="notif-message" maxlength="500" placeholder="Something to tell the pet">
    <button id="send-notification">Display notification</button>
  </section>
  <section><h2>Display &amp; settings</h2>
    <div class="row">
      <div><label for="mode-select">Display mode</label><select id="mode-select"></select></div>
      <div><label for="character-select">Character</label><select id="character-select"></select></div>
    </div>
    <div class="row3" style="margin-top:8px">
      <div><label>Width</label><input id="width" type="number" min="32" max="1024" value="250"></div>
      <div><label>Height</label><input id="height" type="number" min="32" max="1024" value="122"></div>
      <div><button id="set-resolution" class="secondary">Resize</button></div>
    </div>
    <div class="chips">
      <button id="sleep-toggle" class="secondary">Toggle sleep</button>
      <button id="refresh" class="secondary">Refresh</button>
      <button id="acknowledge" class="secondary">Acknowledge</button>
      <button id="disconnect" class="secondary">Simulate MQTT disconnect</button>
      <button id="reconnect" class="secondary">Reconnect</button>
      <button id="save" class="secondary">Save frame PNG</button>
    </div>
    <div class="row" style="margin-top:8px">
      <div><label>Battery %</label><input id="battery" type="number" min="0" max="100" value="87"></div>
      <div><label>Charging</label><select id="charging"><option value="false">No</option><option value="true">Yes</option></select></div>
    </div>
    <button id="set-battery" class="secondary">Inject battery</button>
  </section>
  <section><h2>State</h2><pre id="state">loading…</pre></section>
</div>
</main>
<div id="status"></div>
<script>
const $ = (id) => document.getElementById(id);
let state = null;
function show(msg) { const s=$('status'); s.textContent=msg; s.style.display='block'; setTimeout(()=>s.style.display='none', 2400); }
async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) { const text = await res.text(); throw new Error(text || res.statusText); }
  return res.json();
}
async function send(action, payload) {
  try { await api('/api/command', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action, payload})}); show('sent: '+action); await refreshState(); }
  catch (err) { show('error: '+err.message); }
}
async function refreshState() {
  try {
    state = await api('/api/state');
    const eSel=$('emotion-select'), nSel=$('notif-emotion'), mSel=$('mode-select'), cSel=$('character-select');
    if (!eSel.dataset.filled) {
      eSel.innerHTML='<option value="auto">auto</option>' + state.emotions.map(e=>`<option value="${e}">${e}</option>`).join('');
      nSel.innerHTML='<option value="">(none)</option>' + state.emotions.map(e=>`<option value="${e}">${e}</option>`).join('');
      mSel.innerHTML=state.modes.map(m=>`<option value="${m}">${m}</option>`).join('');
      cSel.innerHTML=state.characters.map(c=>`<option value="${c}">${c}</option>`).join('');
      eSel.dataset.filled='1';
    }
    $('state').textContent=JSON.stringify(state,null,2);
    $('mode').textContent='mode: '+state.effective_display_mode;
    $('emotion').textContent='emotion: '+state.emotion;
    $('clock').textContent=new Date().toLocaleTimeString();
    $('width').value=state.display.width; $('height').value=state.display.height;
    $('screen').src='/frame.png?t='+Date.now();
    if (!document.activeElement || document.activeElement.tagName!=='INPUT') {
      mSel.value=state.display_mode;
      cSel.value=state.character;
    }
  } catch (err) { $('state').textContent='simulator unavailable: '+err.message; }
}
function quickEvent(name) {
  const base={sensors:{},presence:'home',activities:{},tasks:{},security:{}};
  const now=new Date().toISOString();
  if (name==='co2') { base.sensors.co2={value:1400,unit:'ppm'}; base.sensors.temperature=21; base.sensors.humidity=45; }
  if (name==='leak') { base.sensors.water_leak=true; base.security.water_leak=true; }
  if (name==='smoke') { base.sensors.smoke=true; base.security.smoke=true; }
  if (name==='vacuum') { base.activities.vacuum='cleaning'; }
  if (name==='dishes') { base.tasks.dishwasher='done'; }
  if (name==='arrival') { base.presence='home'; base.people_home=2; }
  if (name==='night') { base.presence='away'; base.people_home=0; }
  base.timestamp=now;
  $('home-json').value=JSON.stringify(base,null,2);
}
async function main() {
  document.querySelectorAll('[data-event]').forEach(b=>b.addEventListener('click',()=>quickEvent(b.dataset.event)));
  $('apply-home').onclick=()=>{ try { const payload=JSON.parse($('home-json').value); api('/api/home',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(()=>{show('home state sent');refreshState();}).catch(e=>show('error: '+e.message)); } catch(e){show('bad JSON: '+e.message);} };
  $('clear-emotion').onclick=()=>send('emotion','auto');
  $('send-emotion').onclick=()=>send('emotion',{emotion:$('emotion-select').value,message:$('message').value||null});
  $('send-notification').onclick=()=>send('notification',{title:$('notif-title').value,message:$('notif-message').value,severity:$('severity').value,emotion:$('notif-emotion').value||null,duration:parseInt($('notif-duration').value||'300',10)});
  $('mode-select').onchange=()=>send('mode',$('mode-select').value);
  $('character-select').onchange=()=>send('character',$('character-select').value);
  $('sleep-toggle').onclick=()=>send('sleep', state.sleep_mode?'off':'on');
  $('refresh').onclick=()=>send('refresh','refresh');
  $('acknowledge').onclick=()=>send('acknowledge','all');
  $('disconnect').onclick=()=>api('/api/mqtt',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({connected:false})}).then(()=>{show('MQTT disconnected');refreshState();});
  $('reconnect').onclick=()=>api('/api/mqtt',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({connected:true})}).then(()=>{show('MQTT reconnected');refreshState();});
  $('save').onclick=()=>api('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(r=>show('saved: '+r.path)).catch(e=>show('error: '+e.message));
  $('set-battery').onclick=()=>api('/api/battery',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({percent:parseInt($('battery').value,10),charging:$('charging').value==='true'})}).then(()=>{show('battery injected');refreshState();});
  $('set-resolution').onclick=()=>api('/api/resolution',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({width:parseInt($('width').value,10),height:parseInt($('height').value,10)})}).then(()=>{show('resolution changed');refreshState();});
  await refreshState(); setInterval(refreshState, 1500);
}
main();
</script></body></html>"""


class SimulatorServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, app: Application):
        self.app = app
        super().__init__(address, SimulatorRequestHandler)


class SimulatorRequestHandler(BaseHTTPRequestHandler):
    server_version = "DomogotchiSimulator/0.1"
    app: Application

    def log_message(self, fmt, *args):
        LOG.debug("simulator http: " + fmt, *args)

    @property
    def application(self) -> Application:
        return self.server.app  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/frame.png":
            self._send_frame()
        elif path == "/api/state":
            snapshot = self.application.snapshot()
            snapshot.update(
                {
                    "emotions": [emotion.value for emotion in ALL_EMOTIONS],
                    "modes": list(VALID_DISPLAY_MODES),
                }
            )
            self._send_json(snapshot)
        else:
            self._send_error(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path == "/api/command":
                self._handle_command(body)
            elif path == "/api/home":
                self.application.submit_home_state(body)
                self._send_json({"ok": True})
            elif path == "/api/mqtt":
                connected = bool(body.get("connected", True))
                if connected:
                    self.application.submit_mqtt_reconnect()
                else:
                    self.application.submit_mqtt_disconnect()
                self._send_json({"ok": True, "connected": connected})
            elif path == "/api/battery":
                self.application.set_simulated_battery(
                    int(body.get("percent", 50)), bool(body.get("charging", False))
                )
                self._send_json({"ok": True})
            elif path == "/api/resolution":
                width = int(body.get("width", 250))
                height = int(body.get("height", 122))
                self.application.set_simulator_resolution(width, height)
                self._send_json({"ok": True, "width": width, "height": height})
            elif path == "/api/save":
                directory = Path(self.application.config.simulator.frames_dir)
                directory.mkdir(parents=True, exist_ok=True)
                name = str(body.get("name") or f"frame-{int(time.time())}.png")
                safe_name = Path(name).name
                if not safe_name.lower().endswith(".png"):
                    safe_name += ".png"
                saved = self.application.save_frame(directory / safe_name)
                if saved is None:
                    self._send_error(HTTPStatus.CONFLICT, "no frame available yet")
                else:
                    self._send_json({"path": str(saved)})
            else:
                self._send_error(HTTPStatus.NOT_FOUND, "not found")
        except (ValueError, json.JSONDecodeError, CommandError) as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception:
            LOG.exception("simulator request failed")
            self._send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal simulator error")

    def _handle_command(self, body: dict[str, Any]) -> None:
        action = str(body.get("action", "")).strip()
        if action not in ACTION_TOPICS:
            raise ValueError(f"unknown action {action!r}")
        payload = body.get("payload")
        topic = getattr(self.application.topics, ACTION_TOPICS[action])
        if isinstance(payload, dict):
            raw = json.dumps(payload)
        elif payload is None:
            raw = ""
        else:
            raw = str(payload)
        command = parse_command(
            topic,
            raw,
            now=self.application.clock.now(),
            topics=self.application.topics,
            max_age=self.application.config.mqtt.command_max_age,
            retained=False,
            notification_config=self.application.config.notifications,
        )
        self.application.submit_command(command)
        self._send_json({"ok": True, "action": action})

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _send_frame(self) -> None:
        frame: Optional[Image.Image] = None
        display = getattr(self.application, "display", None)
        if display is not None and hasattr(display, "current_frame"):
            frame = display.current_frame()
        if frame is None:
            width = self.application.config.display.effective_width
            height = self.application.config.display.effective_height
            frame = Image.new("1", (width, height), 1)
            draw = ImageDraw.Draw(frame)
            draw.text((max(2, width // 4), max(2, height // 2)), "waiting for first frame…", fill=0)
        import io

        buffer = io.BytesIO()
        frame.save(buffer, format="PNG")
        self._send_bytes(buffer.getvalue(), "image/png", cache=False)

    def _send_json(self, payload: dict[str, Any]) -> None:
        self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json")

    def _send_bytes(self, body: bytes, content_type: str, *, cache: bool = True) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if not cache:
            self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: HTTPStatus, message: str) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_server(
    application: Application, host: Optional[str] = None, port: Optional[int] = None
) -> SimulatorServer:
    host = host or application.config.simulator.host
    port = application.config.simulator.port if port is None else port
    try:
        server = SimulatorServer((host, port), application)
    except OSError as exc:
        raise OSError(
            f"cannot bind simulator preview to {host}:{port}: {exc}. "
            "Choose another port with --port."
        ) from exc
    return server


def run_simulator(
    application: Application,
    *,
    host: Optional[str] = None,
    port: Optional[int] = None,
    open_browser: bool = False,
) -> None:
    server = make_server(application, host, port)
    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"
    stop_event = threading.Event()
    app_thread = threading.Thread(target=application.run, args=(stop_event,), daemon=True)
    app_thread.start()
    LOG.info("simulator preview available at %s", url)
    if open_browser or application.config.simulator.open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            LOG.debug("could not open a browser")
    print(f"Domogotchi simulator: {url}")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()
        app_thread.join(timeout=5.0)
