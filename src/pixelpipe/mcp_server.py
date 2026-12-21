"""MCP stdio adapter and GUI-owned local transport."""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QCoreApplication, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import __version__
from .models import AudioMode, Container, EncoderPreference, QualityProfile, ResolutionMode, VideoCodec


MAX_PACKET = 1024 * 1024
IPC_TIMEOUT_MS = 15_000
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def _tool(name: str, description: str, properties: dict | None = None, required: tuple = ()) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": list(required),
            "additionalProperties": False,
        },
    }


def _enum_values(enum_type: type) -> dict:
    return {"enum": [value.value for value in enum_type]}


TOOLS = [
    _tool(
        "pipe_add_files",
        "Add video files or folders by absolute local path. Folders are searched recursively.",
        {"paths": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 100}},
        ("paths",),
    ),
    _tool(
        "pipe_set_config",
        "Update selected encoding options. Use 'source' for source frame timing.",
        {
            "resolution": _enum_values(ResolutionMode),
            "fps": {"anyOf": [{"const": "source"}, {"type": "number", "minimum": 1, "maximum": 240}]},
            "quality": _enum_values(QualityProfile),
            "audio": _enum_values(AudioMode),
            "encoder": _enum_values(EncoderPreference),
            "format": _enum_values(Container),
            "codec": {"enum": [codec.value for codec in VideoCodec] + ["copy"]},
            "target_reduction": {"enum": [-1, 0, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80],
                                 "description": "Percent savings. 0 smart auto, -1 quality only."},
            "audio_kbps": {"enum": [0, 64, 80, 96, 128, 160, 192, 256, 320]},
        },
    ),
    _tool("pipe_get_status", "Read the queue, per-file progress, and errors."),
    _tool("pipe_start_queue", "Start encoding or request approval in PixelPipe. Wait for file analysis first."),
    _tool("pipe_cancel_queue", "Cancel active encoding or withdraw an outstanding start request."),
]
TOOL_NAMES = {tool["name"] for tool in TOOLS}


def _encode(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")


class LocalAgentServer(QObject):
    """Owns the transport and invokes the handler on the GUI thread."""

    def __init__(self, handle: Callable[[str, dict], dict], parent: QObject) -> None:
        super().__init__(parent)
        self._handle = handle
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)
        self._private_dir: tempfile.TemporaryDirectory | None = None
        self._connections: set[QLocalSocket] = set()

    @property
    def endpoint(self) -> str:
        return self._server.fullServerName() if self._server.isListening() else ""

    def start(self) -> str:
        if self.endpoint:
            return self.endpoint
        name = f"pixelpipe-{secrets.token_hex(12)}"
        if os.name != "nt":
            # macOS does not enforce socket-file permission bits. Its parent
            # directory must itself exclude other users.
            self._private_dir = tempfile.TemporaryDirectory(prefix="pixelpipe-", dir="/tmp")
            name = str(Path(self._private_dir.name) / "ipc")
        if not self._server.listen(name):
            message = self._server.errorString()
            self.stop()
            raise OSError(message)
        return self.endpoint

    def stop(self) -> None:
        self._server.close()
        for connection in tuple(self._connections):
            connection.abort()
        if self._private_dir is not None:
            self._private_dir.cleanup()
            self._private_dir = None

    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            connection = self._server.nextPendingConnection()
            if connection is None:
                continue
            if len(self._connections) >= 16:
                connection.abort()
                connection.deleteLater()
                continue
            self._connections.add(connection)
            connection.setReadBufferSize(MAX_PACKET + 1)
            connection.disconnected.connect(lambda conn=connection: self._forget(conn))
            connection.readyRead.connect(lambda conn=connection: self._read(conn))
            self._read(connection)

    def _forget(self, connection: QLocalSocket) -> None:
        self._connections.discard(connection)
        connection.deleteLater()

    def _read(self, connection: QLocalSocket) -> None:
        if connection.bytesAvailable() > MAX_PACKET:
            connection.abort()
            return
        if not connection.canReadLine():
            return
        try:
            request = json.loads(bytes(connection.readLine()))
            if not isinstance(request, dict) or not isinstance(request.get("name"), str):
                raise ValueError("Invalid local request.")
            arguments = request.get("arguments", {})
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be an object.")
            response = self._handle(request["name"], arguments)
        except (ValueError, UnicodeError, OSError) as exc:
            response = {"error": str(exc)}
        data = _encode(response)
        if len(data) > MAX_PACKET:
            data = _encode({"error": "Response exceeds the local transport size limit."})
        connection.write(data)
        connection.disconnectFromServer()


def _request_gui(endpoint: str, name: str, arguments: dict) -> dict:
    connection = QLocalSocket()
    connection.setReadBufferSize(MAX_PACKET + 1)
    connection.connectToServer(endpoint)
    if not connection.waitForConnected(1500):
        return {"error": "Open PixelPipe and enable MCP. Copy fresh configuration if it was restarted."}
    try:
        if connection.write(_encode({"name": name, "arguments": arguments})) < 0:
            return {"error": "Could not send request to PixelPipe."}
        if connection.bytesToWrite() and not connection.waitForBytesWritten(1500):
            return {"error": "Could not send request to PixelPipe."}
        while not connection.canReadLine():
            if connection.bytesAvailable() > MAX_PACKET or not connection.waitForReadyRead(IPC_TIMEOUT_MS):
                if not connection.canReadLine():
                    return {"error": "PixelPipe did not return a response. Check its window before retrying."}
        try:
            return json.loads(bytes(connection.readLine()))
        except (ValueError, UnicodeError):
            return {"error": "PixelPipe returned an invalid response."}
    finally:
        connection.abort()


def _rpc_error(request_id: str | int | None, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class StdioSession:
    def __init__(self, call_tool: Callable[[str, dict], dict]) -> None:
        self._call_tool = call_tool
        self._initialized = False
        self._negotiated = False

    def dispatch(self, message: object) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _rpc_error(None, -32600, "Invalid Request")
        method = message.get("method")
        request_id = message.get("id")
        if not isinstance(method, str):
            return _rpc_error(None, -32600, "Invalid Request")
        if "id" not in message:
            if method == "notifications/initialized" and self._negotiated:
                self._initialized = True
            return None
        if type(request_id) not in (int, str):
            return _rpc_error(None, -32600, "Invalid Request")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return _rpc_error(request_id, -32602, "Invalid params")
        if method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str) or self._negotiated:
                return _rpc_error(request_id, -32602, "Invalid initialization")
            self._negotiated = True
            result = {
                "protocolVersion": version if version in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pixelpipe", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif not self._initialized:
            return _rpc_error(request_id, -32002, "Server not initialized")
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or name not in TOOL_NAMES or not isinstance(arguments, dict):
                return _rpc_error(request_id, -32602, "Unknown tool or invalid arguments")
            payload = self._call_tool(name, arguments)
            result = {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "isError": "error" in payload,
            }
        else:
            return _rpc_error(request_id, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--socket":
        print("Copy the MCP configuration from the PixelPipe window.", file=sys.stderr)
        return 2
    app = QCoreApplication([sys.argv[0]])
    session = StdioSession(lambda name, args: _request_gui(sys.argv[2], name, args))
    while line := sys.stdin.buffer.readline(MAX_PACKET + 1):
        if len(line) > MAX_PACKET:
            return 2
        try:
            result = session.dispatch(json.loads(line))
        except (ValueError, UnicodeError):
            result = _rpc_error(None, -32700, "Parse error")
        if result is not None:
            sys.stdout.buffer.write(_encode(result))
            sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
