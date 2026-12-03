#!/usr/bin/env python3
"""Cross-platform pure-Python Chrome DevTools Protocol (CDP) controller for standalone Brave/Chromium.

Enforces the One-Tab sequential rule and supports direct DOM file uploads immune to sandbox cross-domain wipes.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import struct
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9222


def resolve_workspace_root(explicit: str | None = None) -> Path:
    """Resolve the user's job-hunt workspace root across skill or workspace layouts."""
    if explicit:
        return Path(explicit).expanduser().resolve()

    script_dir = Path(__file__).resolve().parent
    if (
        len(script_dir.parents) >= 4
        and script_dir.parent.name != ""
        and script_dir.parents[1].name == "skills"
        and script_dir.parents[2].name == ".agents"
    ):
        return script_dir.parents[3]

    parent = script_dir.parent
    if (parent / "tracker").is_dir() or (parent / "profile").is_dir():
        return parent

    return Path.cwd().resolve()


DEFAULT_PROFILE = str(resolve_workspace_root() / ".brave_job_profile")


def find_browser_exe(explicit_path: str | None = None) -> str:
    """Locate Brave (preferred) or Chrome/Chromium/Edge executable across Windows, macOS, and Linux."""
    env_path = explicit_path or os.environ.get("CDP_BROWSER_PATH")
    if env_path:
        cand = Path(env_path).expanduser().resolve()
        if cand.is_file():
            return str(cand)
        raise FileNotFoundError(f"Configured browser executable not found: {cand}")

    for name in (
        "brave",
        "brave-browser",
        "brave-browser-stable",
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "msedge",
        "chrome",
    ):
        found = shutil.which(name)
        if found:
            return found

    system = platform.system().lower()
    candidates: list[str] = []
    if system == "windows":
        candidates = [
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
    elif system == "darwin":
        candidates = [
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        candidates = [
            "/usr/bin/brave-browser",
            "/usr/bin/brave",
            "/snap/bin/brave",
            "/usr/bin/google-chrome",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
        ]

    for raw in candidates:
        if os.path.isfile(raw):
            return raw

    raise FileNotFoundError(
        "No supported CDP browser executable found (Brave, Chrome, Chromium, or Edge). "
        "Install one or pass --browser / set CDP_BROWSER_PATH."
    )


def http_json(url: str, method: str = "GET", timeout: float = 5.0):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw


def cdp_base(port: int = DEFAULT_PORT) -> str:
    return f"http://{DEFAULT_HOST}:{port}"


def is_cdp_up(port: int = DEFAULT_PORT) -> dict | None:
    try:
        return http_json(f"{cdp_base(port)}/json/version", timeout=1.5)
    except Exception:
        return None


def ensure_brave(
    port: int = DEFAULT_PORT,
    profile_dir: str = DEFAULT_PROFILE,
    headless: bool = False,
    browser_path: str | None = None,
) -> dict:
    """Ensure a standalone Brave/Chromium instance is running with CDP enabled."""
    info = is_cdp_up(port)
    if info:
        return {"status": "already_running", "port": port, "profile": profile_dir, "version": info}

    exe = find_browser_exe(browser_path)
    os.makedirs(profile_dir, exist_ok=True)
    args = [
        exe,
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
    ]
    if headless:
        args.append("--headless=new")
    args.append("about:blank")

    popen_kwargs: dict = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x8)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        )
        popen_kwargs["close_fds"] = False
    else:
        popen_kwargs["start_new_session"] = True
        popen_kwargs["close_fds"] = True

    subprocess.Popen(args, **popen_kwargs)

    deadline = time.time() + 12.0
    while time.time() < deadline:
        info = is_cdp_up(port)
        if info:
            return {"status": "launched", "port": port, "profile": profile_dir, "browser": exe, "version": info}
        time.sleep(0.35)
    raise RuntimeError(f"CDP endpoint on port {port} did not respond within 12s.")


class CDPWebSocket:
    """Minimal RFC 6455 client WebSocket over stdlib socket for local CDP communication."""

    def __init__(self, ws_url: str, timeout: float = 20.0):
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or DEFAULT_HOST
        port = parsed.port or DEFAULT_PORT
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = bytearray()
        self._msg_id = 0

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode("ascii"))
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed prematurely.")
            self._buf.extend(chunk)
        idx = self._buf.index(b"\r\n\r\n") + 4
        hdr = bytes(self._buf[:idx]).decode("latin1")
        del self._buf[:idx]
        if "101" not in hdr.splitlines()[0]:
            raise ConnectionError(f"WebSocket upgrade failed: {hdr.splitlines()[0]}")
        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected_accept not in hdr:
            raise ConnectionError("Invalid Sec-WebSocket-Accept from CDP.")

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("CDP WebSocket closed unexpectedly.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])  # FIN + text frame
        length = len(payload)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack("!Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _send_pong(self, data: bytes) -> None:
        header = bytearray([0x8A, 0x80 | min(len(data), 125)])
        mask = os.urandom(4)
        header.extend(mask)
        payload = data[:125]
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_message(self) -> str:
        fragments = bytearray()
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                raise ConnectionError("CDP closed WebSocket.")
            if opcode == 0x9:  # Ping
                self._send_pong(payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            fragments.extend(payload)
            if fin:
                return fragments.decode("utf-8", errors="replace")

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        self._msg_id += 1
        cid = self._msg_id
        self.send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(self.recv_message())
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP error in {method}: {msg['error']}")
                return msg.get("result") or {}
        raise TimeoutError(f"Timed out waiting for CDP response: {method}")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def list_page_targets(port: int = DEFAULT_PORT) -> list[dict]:
    items = http_json(f"{cdp_base(port)}/json/list")
    return [t for t in items if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


def get_single_page(port: int = DEFAULT_PORT, enforce_one_tab: bool = True) -> dict:
    pages = list_page_targets(port)
    if not pages:
        try:
            created = http_json(f"{cdp_base(port)}/json/new?about:blank", method="PUT")
        except Exception:
            created = http_json(f"{cdp_base(port)}/json/new?about:blank", method="GET")
        return created
    primary = pages[0]
    if enforce_one_tab and len(pages) > 1:
        for extra in pages[1:]:
            try:
                urllib.request.urlopen(f"{cdp_base(port)}/json/close/{extra['id']}", timeout=3).read()
            except Exception:
                pass
    return primary


def eval_js(ws: CDPWebSocket, expr: str):
    res = ws.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
    if "exceptionDetails" in res:
        raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
    return (res.get("result") or {}).get("value")


def open_single_tab(
    url: str,
    port: int = DEFAULT_PORT,
    profile_dir: str = DEFAULT_PROFILE,
    browser_path: str | None = None,
) -> dict:
    ensure_brave(port=port, profile_dir=profile_dir, browser_path=browser_path)
    target = get_single_page(port=port, enforce_one_tab=True)
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("Page.enable")
        ws.call("Runtime.enable")
        ws.call("Page.navigate", {"url": url})
        deadline = time.time() + 15.0
        while time.time() < deadline:
            state = eval_js(ws, "document.readyState")
            if state == "complete":
                break
            time.sleep(0.3)
        time.sleep(0.4)
        info = eval_js(ws, "({url: location.href, title: document.title, readyState: document.readyState})")
        return {"target_id": target["id"], **(info or {})}


def inspect_form(port: int = DEFAULT_PORT) -> dict:
    target = get_single_page(port=port, enforce_one_tab=False)
    js = r"""
    (() => {
      const vis = (el) => {
        const s = getComputedStyle(el);
        return s.display !== 'none' && s.visibility !== 'hidden' && (el.offsetWidth > 0 || el.offsetHeight > 0 || el.type === 'file');
      };
      const labelFor = (el) => {
        if (el.id) {
          const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
          if (l) return l.innerText.trim().slice(0, 80);
        }
        return (el.getAttribute('aria-label') || el.placeholder || el.name || el.id || '').trim().slice(0, 80);
      };
      const fields = [];
      for (const el of document.querySelectorAll('input, select, textarea')) {
        if (!vis(el) && el.type !== 'file') continue;
        fields.push({
          tag: el.tagName.toLowerCase(),
          type: el.type || '',
          id: el.id || '',
          name: el.name || '',
          label: labelFor(el),
          required: !!(el.required || el.getAttribute('aria-required') === 'true'),
          value: el.type === 'password' ? '***' : (el.type === 'file' ? Array.from(el.files || []).map(f => f.name).join(',') : (el.value || '').slice(0, 80)),
          checked: (el.type === 'checkbox' || el.type === 'radio') ? !!el.checked : undefined,
        });
        if (fields.length >= 80) break;
      }
      const buttons = [];
      for (const b of document.querySelectorAll('button, input[type="submit"], a[role="button"]')) {
        if (!vis(b)) continue;
        const txt = (b.innerText || b.value || b.getAttribute('aria-label') || '').trim().slice(0, 60);
        if (txt) buttons.push({id: b.id || '', text: txt});
        if (buttons.length >= 25) break;
      }
      return {url: location.href, title: document.title, fields, buttons};
    })()
    """
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("Runtime.enable")
        return eval_js(ws, js)


def batch_fill(assignments: dict, port: int = DEFAULT_PORT) -> dict:
    target = get_single_page(port=port, enforce_one_tab=False)
    payload_json = json.dumps(assignments, ensure_ascii=False)
    js = f"""
    (() => {{
      const map = {payload_json};
      const results = {{}};
      const findEl = (k) => {{
        try {{
          const direct = document.querySelector(k);
          if (direct) return direct;
        }} catch (_) {{}}
        return document.getElementById(k)
          || document.querySelector(`[name="${{CSS.escape(k)}}"]`)
          || Array.from(document.querySelectorAll('input,select,textarea')).find(el => {{
               const l = el.id ? document.querySelector(`label[for="${{CSS.escape(el.id)}}"]`) : null;
               const t = (l ? l.innerText : '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (el.placeholder || '');
               return t.toLowerCase().includes(k.toLowerCase());
             }});
      }};
      for (const [k, val] of Object.entries(map)) {{
        const el = findEl(k);
        if (!el) {{ results[k] = 'NOT_FOUND'; continue; }}
        if (el.type === 'checkbox' || el.type === 'radio') {{
          const want = Boolean(val);
          if (el.checked !== want) el.click();
          results[k] = `checked=${{el.checked}}`;
        }} else if (el.tagName.toLowerCase() === 'select') {{
          const opts = Array.from(el.options);
          const match = opts.find(o => o.value === val || o.text.trim().toLowerCase().includes(String(val).toLowerCase()));
          if (match) {{
            el.value = match.value;
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
            results[k] = `selected=${{match.text.trim()}}`;
          }} else {{
            results[k] = 'OPTION_NOT_FOUND';
          }}
        }} else {{
          const proto = el.tagName.toLowerCase() === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
          if (setter) setter.call(el, String(val)); else el.value = String(val);
          el.dispatchEvent(new Event('input', {{bubbles: true}}));
          el.dispatchEvent(new Event('change', {{bubbles: true}}));
          el.dispatchEvent(new Event('blur', {{bubbles: true}}));
          results[k] = 'filled';
        }}
      }}
      return results;
    }})()
    """
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("Runtime.enable")
        return eval_js(ws, js)


def upload_files(selector: str, files: list[str], port: int = DEFAULT_PORT) -> dict:
    abs_files = [os.path.abspath(f) for f in files]
    missing = [f for f in abs_files if not os.path.exists(f)]
    if missing:
        raise FileNotFoundError(f"Missing files for upload: {missing}")

    target = get_single_page(port=port, enforce_one_tab=False)
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("DOM.enable")
        doc = ws.call("DOM.getDocument", {"depth": 2, "pierce": True})
        root_id = doc["root"]["nodeId"]
        qres = ws.call("DOM.querySelector", {"nodeId": root_id, "selector": selector})
        node_id = qres.get("nodeId", 0)
        if not node_id:
            raise RuntimeError(f"No element matching selector '{selector}' found on page.")
        ws.call("DOM.setFileInputFiles", {"nodeId": node_id, "files": abs_files})
        return {"status": "uploaded", "selector": selector, "files": abs_files}


def click_element(selector_or_text: str, port: int = DEFAULT_PORT) -> dict:
    target = get_single_page(port=port, enforce_one_tab=False)
    arg_json = json.dumps(selector_or_text)
    js = f"""
    (() => {{
      const q = {arg_json};
      let el = null;
      try {{ el = document.querySelector(q); }} catch (_) {{}}
      if (!el) {{
        const ql = q.toLowerCase();
        el = Array.from(document.querySelectorAll('button, a, input[type="submit"], [role="button"]'))
          .find(n => (n.innerText || n.value || n.getAttribute('aria-label') || '').toLowerCase().includes(ql));
      }}
      if (!el) return {{clicked: false, reason: 'NOT_FOUND'}};
      el.scrollIntoView({{block: 'center'}});
      el.click();
      return {{clicked: true, tag: el.tagName.toLowerCase(), text: (el.innerText || el.value || '').trim().slice(0, 60)}};
    }})()
    """
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("Runtime.enable")
        res = eval_js(ws, js)
        time.sleep(0.8)
        return res


def screenshot(out_path: str, port: int = DEFAULT_PORT) -> dict:
    abs_out = os.path.abspath(out_path)
    parent_dir = os.path.dirname(abs_out)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    target = get_single_page(port=port, enforce_one_tab=False)
    with CDPWebSocket(target["webSocketDebuggerUrl"]) as ws:
        ws.call("Page.enable")
        res = ws.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        data = base64.b64decode(res["data"])
        with open(abs_out, "wb") as f:
            f.write(data)
        return {"status": "saved", "path": abs_out, "bytes": len(data)}


def close_tab(port: int = DEFAULT_PORT) -> dict:
    pages = list_page_targets(port)
    closed = []
    if not pages:
        return {"closed": []}
    for p in pages:
        if p.get("url") != "about:blank":
            try:
                urllib.request.urlopen(f"{cdp_base(port)}/json/close/{p['id']}", timeout=3).read()
                closed.append({"id": p["id"], "url": p.get("url")})
            except Exception:
                pass
    remaining = list_page_targets(port)
    if not remaining:
        try:
            http_json(f"{cdp_base(port)}/json/new?about:blank", method="PUT")
        except Exception:
            try:
                http_json(f"{cdp_base(port)}/json/new?about:blank", method="GET")
            except Exception:
                pass
    return {"closed": closed}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Standalone cross-platform Brave/Chromium CDP CLI (One-Tab sequential mode).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--workspace", default=None, help="Job-hunt workspace root directory (for default .brave_job_profile).")
    ap.add_argument("--browser", default=None, help="Optional explicit path to Brave/Chrome/Chromium/Edge binary.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ens = sub.add_parser("ensure")
    p_ens.add_argument("--profile", default=None)
    p_ens.add_argument("--headless", action="store_true")

    p_open = sub.add_parser("open")
    p_open.add_argument("url")

    sub.add_parser("inspect")

    p_fill = sub.add_parser("fill")
    p_fill.add_argument("json_or_path")

    p_up = sub.add_parser("upload")
    p_up.add_argument("selector")
    p_up.add_argument("files", nargs="+")

    p_click = sub.add_parser("click")
    p_click.add_argument("selector_or_text")

    p_ss = sub.add_parser("screenshot")
    p_ss.add_argument("out_path")

    sub.add_parser("close-tab")

    args = ap.parse_args(argv)
    default_profile = str(resolve_workspace_root(args.workspace) / ".brave_job_profile")

    if args.cmd == "ensure":
        res = ensure_brave(
            port=args.port,
            profile_dir=args.profile or default_profile,
            headless=args.headless,
            browser_path=args.browser,
        )
    elif args.cmd == "open":
        res = open_single_tab(
            args.url,
            port=args.port,
            profile_dir=default_profile,
            browser_path=args.browser,
        )
    elif args.cmd == "inspect":
        res = inspect_form(port=args.port)
    elif args.cmd == "fill":
        raw = args.json_or_path
        if os.path.exists(raw):
            with open(raw, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = json.loads(raw)
        res = batch_fill(data, port=args.port)
    elif args.cmd == "upload":
        res = upload_files(args.selector, args.files, port=args.port)
    elif args.cmd == "click":
        res = click_element(args.selector_or_text, port=args.port)
    elif args.cmd == "screenshot":
        res = screenshot(args.out_path, port=args.port)
    elif args.cmd == "close-tab":
        res = close_tab(port=args.port)
    else:
        raise ValueError(f"Unknown command: {args.cmd}")
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
