"""TCP JSON bench bridge and Linux SocketCAN raw reader (stdlib only)."""

from __future__ import annotations

import json
import socket
import struct
import threading
from typing import Callable

from .protocol import CanFrame

# Linux SocketCAN constants
CAN_EFF_FLAG = 0x80000000
CAN_EFF_MASK = 0x1FFFFFFF
CAN_RTR_FLAG = 0x40000000
CAN_ERR_FLAG = 0x20000000
CAN_FRAME_FMT = "<IB3x8s"
CAN_FRAME_SIZE = struct.calcsize(CAN_FRAME_FMT)


class TcpBridgeServer:
    """Threaded newline-delimited JSON TCP server matching docs/BLE_PROTOCOL.md."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 2000,
        on_command: Callable[[str], None] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._on_command = on_command
        self._sock: socket.socket | None = None
        self._clients: list[socket.socket] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._accept_thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._sock is None:
            return self.port
        return int(self._sock.getsockname()[1])

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def start(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(8)
        srv.settimeout(0.5)
        self._sock = srv
        self._stop.clear()
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        with self._lock:
            for c in self._clients:
                try:
                    c.close()
                except OSError:
                    pass
            self._clients.clear()
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=1.5)
            self._accept_thread = None

    def broadcast(self, msg_type: str, data: dict) -> None:
        """Broadcast one framed JSON line to all connected clients."""
        line = (json.dumps({"type": msg_type, "data": data}, separators=(",", ":")) + "\n").encode("utf-8")
        dead: list[socket.socket] = []
        with self._lock:
            for c in self._clients:
                try:
                    c.sendall(line)
                except OSError:
                    dead.append(c)
            for c in dead:
                self._clients.remove(c)
                try:
                    c.close()
                except OSError:
                    pass

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(0.5)
            with self._lock:
                self._clients.append(conn)
            threading.Thread(target=self._client_rx_loop, args=(conn,), daemon=True).start()

    def _client_rx_loop(self, conn: socket.socket) -> None:
        buf = bytearray()
        while not self._stop.is_set():
            try:
                chunk = conn.recv(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            buf.extend(chunk)
            while b"\n" in buf:
                line, _, rest = buf.partition(b"\n")
                buf = bytearray(rest)
                cmd = line.decode("utf-8", errors="ignore").strip()
                if cmd and self._on_command is not None:
                    self._on_command(cmd)
        with self._lock:
            if conn in self._clients:
                self._clients.remove(conn)
        try:
            conn.close()
        except OSError:
            pass


class SocketCanReader:
    """Reads 29-bit extended frames from Linux SocketCAN (can0 / vcan0) using stdlib sockets."""

    def __init__(self, interface: str = "can0", timeout_s: float = 0.2) -> None:
        self.interface = interface
        self.timeout_s = timeout_s
        self._sock: socket.socket | None = None

    def open(self) -> None:
        if not hasattr(socket, "AF_CAN"):
            raise RuntimeError(
                "Linux SocketCAN (AF_CAN) is not available on this OS. "
                "Use --source sim or --source replay on non-Linux hosts."
            )
        sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        sock.settimeout(self.timeout_s)
        sock.bind((self.interface,))
        self._sock = sock

    def read_frame(self, timestamp: float | None = None) -> CanFrame | None:
        if self._sock is None:
            raise RuntimeError("SocketCanReader not opened")
        import time

        try:
            raw = self._sock.recv(CAN_FRAME_SIZE)
        except socket.timeout:
            return None
        if len(raw) < CAN_FRAME_SIZE:
            return None
        can_id_raw, dlc, data = struct.unpack(CAN_FRAME_FMT, raw)
        if can_id_raw & (CAN_ERR_FLAG | CAN_RTR_FLAG):
            return None
        if not (can_id_raw & CAN_EFF_FLAG):
            # Ignore 11-bit standard frames; NMEA 2000 always uses 29-bit extended IDs
            return None
        return CanFrame(
            timestamp=time.monotonic() if timestamp is None else timestamp,
            can_id=can_id_raw & CAN_EFF_MASK,
            data=data[: min(dlc, 8)],
        )

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None
