#!/usr/bin/env python3
"""
Q-HEN XMB GUI server (runs inside WSL, stdlib only — no pip packages).

Serves the XMB web UI and drives engine.py. The browser talks to it over:
  GET  /events   Server-Sent Events: log lines, stage changes, prompts
  POST /cmd      {type: start|answer|skip|abort}

Bound to 127.0.0.1 so only this PC (via WSL localhost forwarding) can reach it.
"""

import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import engine

# Bind on all interfaces so Windows can reach it either via localhost forwarding
# OR directly at the WSL VM's IP (more reliable than depending on forwarding).
HOST = "0.0.0.0"
PORT = 8099
WEB = Path(__file__).resolve().parent / "web"

# ---------------------------------------------------------------------------
# Event bus: broadcast to all connected SSE clients, with replay history.
# ---------------------------------------------------------------------------
class Bus:
    def __init__(self):
        self.clients = []           # list[queue.Queue]
        self.history = []           # replayed to new clients
        self.lock = threading.Lock()

    def subscribe(self):
        q = queue.Queue()
        with self.lock:
            for ev in self.history:
                q.put(ev)
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def emit(self, ev):
        with self.lock:
            # Keep history bounded; always keep stage/proxy/prompt context.
            self.history.append(ev)
            if len(self.history) > 2000:
                self.history = self.history[-1500:]
            for q in self.clients:
                q.put(ev)


BUS = Bus()


# ---------------------------------------------------------------------------
# GuiIO: engine talks to the browser through this.
# ---------------------------------------------------------------------------
class GuiIO(engine.WizardIO):
    def __init__(self, bus):
        self.bus = bus
        self._answer = None
        self._answer_evt = threading.Event()
        self._prompt_id = 0
        self._cancel_wait = False

    # ---- output ----
    def log(self, text, level="c"):
        for line in str(text).split("\n"):
            self.bus.emit({"kind": "log", "text": line, "level": level})

    def stage_begin(self, index, name):
        self.bus.emit({"kind": "stage", "index": index, "name": name})
        self.log(f"== Stage {index}: {name} ==", "b")

    def manual(self, title, lines):
        self.bus.emit({"kind": "manual", "title": title, "lines": list(lines)})

    def danger(self, lines):
        self.bus.emit({"kind": "danger", "lines": list(lines)})

    def show_proxy(self, ip, port):
        self.bus.emit({"kind": "proxy", "ip": ip, "port": port})

    # ---- input: emit a prompt, block the worker until the browser answers ----
    def _prompt(self, ptype, text, default="", signal=""):
        self._prompt_id += 1
        pid = self._prompt_id
        self._answer = None
        self._answer_evt.clear()
        self.bus.emit({"kind": "prompt", "id": pid, "ptype": ptype,
                       "text": text, "default": default, "signal": signal})
        self._answer_evt.wait()
        self.bus.emit({"kind": "resolved", "id": pid})
        return self._answer

    def resolve(self, value):
        self._answer = value
        self._answer_evt.set()

    def ask_bool(self, question):
        return bool(self._prompt("bool", question))

    def ask_text(self, prompt, default=""):
        v = self._prompt("text", prompt, default=default)
        return (v or "").strip()

    def confirm_signal(self, signal):
        return bool(self._prompt("signal", "Confirm you saw this signal:", signal=signal))

    def wait_continue(self, msg="Continue when ready"):
        self._prompt("continue", msg)
        return True

    def should_cancel_wait(self):
        return self._cancel_wait

    def request_cancel_wait(self):
        self._cancel_wait = True

    def begin_wait(self, what):
        self._cancel_wait = False
        self.bus.emit({"kind": "wait_begin", "what": what})

    def end_wait(self):
        self.bus.emit({"kind": "wait_end"})


GUI_IO = GuiIO(BUS)
_worker = None
_worker_lock = threading.Lock()


def start_worker(start_index):
    global _worker
    with _worker_lock:
        if _worker and _worker.is_alive():
            return False
        GUI_IO._cancel_wait = False

        def runjob():
            try:
                ok = engine.run_all(GUI_IO, start_index)
            except Exception as e:  # never let the worker die silently
                GUI_IO.log(f"Internal error: {e}", "r")
                ok = False
            BUS.emit({"kind": "done", "ok": bool(ok)})

        _worker = threading.Thread(target=runjob, daemon=True)
        _worker.start()
        return True


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
STAGE_NAMES = ["Preflight & safety"] + [n for n, _ in engine.STAGES]
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/bg.png": ("bg.png", "image/png"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # quiet

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/meta":
            return self._send(200, json.dumps({"stages": STAGE_NAMES}),
                              "application/json")
        if path == "/events":
            return self.sse()
        if path in STATIC:
            fname, ctype = STATIC[path]
            f = WEB / fname
            if not f.exists():
                return self._send(404, "missing " + fname)
            return self._send(200, f.read_bytes(), ctype)
        return self._send(404, "not found")

    def sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = BUS.subscribe()
        try:
            while True:
                try:
                    ev = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")  # keep-alive
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            BUS.unsubscribe(q)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/cmd":
            return self._send(404, "not found")
        n = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, "bad json")
        t = data.get("type")
        if t == "start":
            ok = start_worker(int(data.get("index", 0)))
            return self._send(200, json.dumps({"started": ok}), "application/json")
        if t == "answer":
            GUI_IO.resolve(data.get("value"))
            return self._send(200, "{}", "application/json")
        if t == "skip":
            GUI_IO.request_cancel_wait()
            return self._send(200, "{}", "application/json")
        if t == "abort":
            GUI_IO.resolve(False)
            return self._send(200, "{}", "application/json")
        return self._send(400, "unknown")


def main():
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[+] Q-HEN GUI server on http://{HOST}:{PORT}  (open it in a browser)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop_proxy()


if __name__ == "__main__":
    main()
