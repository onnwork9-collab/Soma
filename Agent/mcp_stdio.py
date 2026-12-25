"""Local Model Context Protocol transport for Soma's registered tools.

The controller owns validation and rendering. This module only routes requests,
keeps stdout clean and attaches one optional local preview to a tool result.
"""
from __future__ import annotations

import base64
import contextlib
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import sys
import threading

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
PREFIX = "io.modelcontextprotocol/"
VERSION = PREFIX + "protocolVersion"
CAPS = PREFIX + "clientCapabilities"
INFO = {"name": "soma-agent", "title": "Soma by Neuronn", "version": "3.0.0-beta.1"}
FEATURES = {"tools": {"listChanged": False}}
MAX_LINE = 1024 * 1024
MAX_IMAGE = 6 * 1024 * 1024  # Leave space for base64 and JSON in a 10 MB client buffer.
MAX_PENDING = 32


def _json(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":"), ensure_ascii=True)


def _number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return value


def _error(code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"error": err}


def _result(value, version, cacheable=False):
    if version == MODERN:
        value["resultType"] = "complete"
        value["_meta"] = {PREFIX + "serverInfo": INFO}
        if cacheable:
            value.update(ttlMs=0, cacheScope="private")
    return {"result": value}


def _image(root, name):
    """Read a bounded image only from inside the local output directory."""
    path = Path(name)
    if (not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts
            or not path.is_relative_to(root) or ":" in path.name):
        raise ValueError("Invalid output path")
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Invalid preview")
    extension = path.suffix.lower()
    if extension not in (".jpg", ".jpeg", ".png"):
        raise ValueError("Unsupported format")
    with path.open("rb") as f:
        data = f.read(MAX_IMAGE + 1)
    if len(data) > MAX_IMAGE:
        return None
    if extension == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif extension in (".jpg", ".jpeg") and data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise ValueError("Unexpected image data")
    return {"type": "image", "mimeType": mime, "data": base64.b64encode(data).decode("ascii")}


def _format_reply(reply, root, version, op):
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise ValueError("Invalid reply from Soma")
    image = None
    preview = reply.get("image")
    frames = reply.get("frames")
    if not preview and op == "preview" and isinstance(frames, list) and frames and isinstance(frames[0], dict):
        preview = frames[0].get("file")
    if reply["ok"] and preview:
        try:
            image = _image(root, preview)
            if image is None:
                reply = dict(reply, inline_warning="Image exceeds 6 MiB. Use the local file or request a smaller preview.")
        except (OSError, TypeError, ValueError, RuntimeError):
            reply = {"ok": False, "error": {
                "code": "PREVIEW_UNAVAILABLE",
                "message": "Cannot attach this preview.",
                "hint": "Request a new PNG or JPEG in the local Soma output folder."
            }}
    content = [{"type": "text", "text": _json(reply)}]
    if image:
        content.append(image)
    result = {"content": content, "isError": not reply["ok"]}
    if version >= "2025-06-18":
        result["structuredContent"] = reply
    return _result(result, version)


class _Server:
    def __init__(self, controller, pool, writer):
        self.controller = controller
        self.pool = pool
        self.writer = writer
        self.out = Path(controller.out).resolve()
        self.legacy = None
        self.ready = False
        self.lock = threading.Lock()
        self.pending = {}
        self.tools = {}
        for tool in controller.tools():
            name = tool["name"]
            if not re.fullmatch(r"soma_[A-Za-z0-9_.-]{1,122}", name) or name in self.tools:
                raise ValueError("Invalid or duplicate MCP tool name")
            self.tools[name] = tool

    def _send(self, ident, response, ticket=None):
        try:
            line = _json({"jsonrpc": "2.0", "id": ident, **response})
        except (TypeError, ValueError, RecursionError):
            line = _json({"jsonrpc": "2.0", "id": ident, **_error(-32603, "Cannot encode the tool response.")})
        with self.lock:
            if ticket is not None:
                if self.pending.get(ident) is not ticket:
                    return  # Cancelled. A later request can reuse the same ID.
                del self.pending[ident]
            self.writer.write(line.encode("ascii") + b"\n")
            self.writer.flush()

    def _tool(self, ident, ticket, version, request):
        with self.lock:
            if self.pending.get(ident) is not ticket:
                return
        try:
            reply = self.controller.request(request)
            result = _format_reply(reply, self.out, version, request["op"])
        except Exception as exc:
            print(f"Soma MCP controller error: {type(exc).__name__}", file=sys.stderr)
            result = _error(-32603, "Soma could not process this request.")
        self._send(ident, result, ticket)

    def _route(self, ident, method, params):
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            return _error(-32602, "Expected _meta to be an object.")
        if VERSION in meta or CAPS in meta:
            version = meta.get(VERSION)
            if not isinstance(version, str) or not isinstance(meta.get(CAPS), dict):
                return _error(-32602, "Include protocolVersion and clientCapabilities in request metadata.")
            if version != MODERN:
                return _error(-32022, "Unsupported protocol version",
                              {"requested": version, "supported": [MODERN]})
            if method == "server/discover":
                return _result({"supportedVersions": [MODERN], "capabilities": FEATURES}, version, True)
        elif method == "initialize":
            if self.legacy:
                return _error(-32600, "This client already initialized the connection.")
            offered = params.get("protocolVersion")
            if not isinstance(offered, str) or not isinstance(params.get("capabilities"), dict):
                return _error(-32602, "Include a legacy protocolVersion and capabilities.")
            self.legacy = offered if offered in LEGACY else LEGACY[0]
            return _result({"protocolVersion": self.legacy, "serverInfo": INFO,
                            "capabilities": FEATURES}, self.legacy)
        elif method == "ping":
            return {"result": {}}
        elif not self.ready or method == "server/discover":
            return _error(-32602, "Provide MCP request metadata or complete the initialization handshake.")
        else:
            version = self.legacy

        if method == "tools/list":
            if "cursor" in params:
                return _error(-32602, "The tool list has a single page. Omit cursor.")
            return _result({"tools": list(self.tools.values())}, version, True)
        if method != "tools/call":
            return _error(-32601, "Method not found")
        name = params.get("name")
        if not isinstance(name, str) or name not in self.tools:
            return _error(-32602, "Unknown tool. Use tools/list for available names.")
        args = params.get("arguments", {})
        if not isinstance(args, dict) or "op" in args or "id" in args:
            return _error(-32602, "Pass a tool argument object without reserved op or id fields.")
        # Never dispatch using a method or operation supplied as a tool argument.
        request = {"op": name.removeprefix("soma_"), **args}
        ticket = object()
        with self.lock:
            if len(self.pending) >= MAX_PENDING:
                return _error(-32603, "Soma is busy. Wait for outstanding calls and retry.")
            self.pending[ident] = ticket
        self.pool.submit(self._tool, ident, ticket, version, request)
        return None

    def accept(self, msg):
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            self._send(None, _error(-32600, "Invalid JSON-RPC request"))
            return
        method, params = msg["method"], msg.get("params", {})
        if "id" not in msg:
            if isinstance(params, dict):
                if method == "notifications/initialized" and self.legacy:
                    self.ready = True
                if method == "notifications/cancelled" and type(params.get("requestId")) in (int, str):
                    with self.lock:
                        self.pending.pop(params["requestId"], None)
            return  # A notification never executes a tool or receives a response.
        ident = msg["id"]
        if type(ident) not in (int, str):
            self._send(None, _error(-32600, "Expected an integer or string request ID."))
            return
        with self.lock:
            duplicate = ident in self.pending
        if duplicate:
            self._send(None, _error(-32600, "The request ID is already in use."))
            return
        if not isinstance(params, dict):
            self._send(ident, _error(-32602, "Expected an object for params."))
            return
        response = self._route(ident, method, params)
        if response is not None:
            self._send(ident, response)

    def read(self, stream):
        while line := stream.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_LINE + 1)
                self._send(None, _error(-32600, "The request exceeds 1 MiB."))
                continue
            try:
                obj = json.loads(line.decode("utf-8"), parse_float=_number, parse_constant=_number)
            except (ValueError, RecursionError):
                self._send(None, _error(-32700, "Parse error"))
                continue
            self.accept(obj)


@contextlib.contextmanager
def _protocol_stream():
    """Reserve a private stdout handle. Redirect Python and inherited logs."""
    sys.stdout.flush()
    stdout = sys.stdout.fileno()
    with os.fdopen(os.dup(stdout), "wb") as writer:
        os.dup2(sys.stderr.fileno(), stdout)
        try:
            with contextlib.redirect_stdout(sys.stderr):
                yield writer
        finally:
            os.dup2(writer.fileno(), stdout)


def serve(controller):
    """Serve one trusted local client until EOF. The caller closes the controller."""
    try:
        with _protocol_stream() as writer, ThreadPoolExecutor(max_workers=1) as pool:
            _Server(controller, pool, writer).read(sys.stdin.buffer)
    except BrokenPipeError:
        pass

