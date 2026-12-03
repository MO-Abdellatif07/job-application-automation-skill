#!/usr/bin/env python3
"""Pure-Python Stdio MCP Server wrapping scripts/brave_cdp.py for standalone Brave/Chromium browser control."""

from __future__ import annotations

import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import brave_cdp  # noqa: E402

SERVER_INFO = {"name": "brave-cdp", "version": "1.0.0"}

TOOLS = [
    {
        "name": "brave_ensure",
        "description": "Ensure standalone Brave/Chromium browser is running with CDP enabled on port 9222 using the persistent job-hunt profile.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "headless": {"type": "boolean", "description": "Launch headless (default false)."},
                "port": {"type": "integer", "description": "CDP port (default 9222)."},
                "profile": {"type": "string", "description": "Optional browser user-data-dir profile path."},
                "browser": {"type": "string", "description": "Optional explicit path to Brave/Chrome/Chromium/Edge."},
            },
        },
    },
    {
        "name": "brave_open_single_tab",
        "description": "Enforce One-Tab Rule (closing extra tabs) and navigate the standalone browser to the target URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Target HTTP/HTTPS URL."},
                "port": {"type": "integer"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "brave_inspect_form",
        "description": "Return a compact JSON snapshot of visible form inputs, selects, file attachments, and action buttons.",
        "inputSchema": {
            "type": "object",
            "properties": {"port": {"type": "integer"}},
        },
    },
    {
        "name": "brave_batch_fill",
        "description": "Batch-fill multiple form fields in a single turn using CSS selectors, field names/IDs, or label substrings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "fields": {"type": "object", "description": "Map of selector/name/label -> value."},
                "port": {"type": "integer"},
            },
            "required": ["fields"],
        },
    },
    {
        "name": "brave_upload_files",
        "description": "Attach local PDF files directly to a file input via CDP DOM.setFileInputFiles (no sandbox wipe).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "CSS selector for input[type=file]."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Absolute local file paths."},
                "port": {"type": "integer"},
            },
            "required": ["selector", "files"],
        },
    },
    {
        "name": "brave_click",
        "description": "Click a button/link matching a CSS selector or visible text substring.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "selector_or_text": {"type": "string"},
                "port": {"type": "integer"},
            },
            "required": ["selector_or_text"],
        },
    },
    {
        "name": "brave_screenshot",
        "description": "Capture a PNG screenshot of the active tab to disk before closing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out_path": {"type": "string"},
                "port": {"type": "integer"},
            },
            "required": ["out_path"],
        },
    },
    {
        "name": "brave_close_tab",
        "description": "Close the active non-blank portal tab cleanly and leave a clean about:blank tab ready.",
        "inputSchema": {
            "type": "object",
            "properties": {"port": {"type": "integer"}},
        },
    },
]


def call_tool(name: str, args: dict) -> dict:
    port = int(args.get("port") or brave_cdp.DEFAULT_PORT)
    if name == "brave_ensure":
        return brave_cdp.ensure_brave(
            port=port,
            profile_dir=args.get("profile") or brave_cdp.DEFAULT_PROFILE,
            headless=bool(args.get("headless", False)),
            browser_path=args.get("browser"),
        )
    if name == "brave_open_single_tab":
        return brave_cdp.open_single_tab(args["url"], port=port)
    if name == "brave_inspect_form":
        return brave_cdp.inspect_form(port=port)
    if name == "brave_batch_fill":
        return brave_cdp.batch_fill(args.get("fields") or {}, port=port)
    if name == "brave_upload_files":
        return brave_cdp.upload_files(args["selector"], args["files"], port=port)
    if name == "brave_click":
        return brave_cdp.click_element(args["selector_or_text"], port=port)
    if name == "brave_screenshot":
        return brave_cdp.screenshot(args["out_path"], port=port)
    if name == "brave_close_tab":
        return brave_cdp.close_tab(port=port)
    raise ValueError(f"Unknown tool: {name}")


def read_rpc_message() -> dict | None:
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                hdr = sys.stdin.buffer.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = sys.stdin.buffer.read(length)
            return json.loads(body.decode("utf-8"))
        return json.loads(stripped.decode("utf-8"))


def write_rpc_message(obj: dict) -> None:
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def handle_request(req: dict) -> dict | None:
    mid = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "notifications/initialized" or mid is None:
        return None
    if method == "initialize":
        proto = params.get("protocolVersion") or "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tname = params.get("name", "")
        targs = params.get("arguments") or {}
        try:
            out = call_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}],
                    "isError": True,
                },
            }
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    while True:
        try:
            msg = read_rpc_message()
        except Exception as e:
            sys.stderr.write(f"brave_mcp_server parse error: {e}\n")
            continue
        if msg is None:
            break
        resp = handle_request(msg)
        if resp is not None:
            write_rpc_message(resp)


if __name__ == "__main__":
    main()
