"""Optional Raspberry Pi BLE GATT Peripheral bridge matching docs/BLE_PROTOCOL.md.

Requires `bless` (BlueZ backend on Linux/Raspberry Pi):
    pip install -r bus-watcher/requirements-pi.txt
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Callable

DEVICE_NAME = "MoombaN2K"
SERVICE_UUID = "4d6f6f6d-6261-4e32-4b00-000000000001"
CHAR_TELEMETRY_UUID = "4d6f6f6d-6261-4e32-4b00-000000000002"
CHAR_PGN_SNIFF_UUID = "4d6f6f6d-6261-4e32-4b00-000000000003"
CHAR_CONTROL_UUID = "4d6f6f6d-6261-4e32-4b00-000000000004"


class PiBleBridge:
    """Publishes telemetry snapshots and PGN sniffer updates over BLE GATT."""

    def __init__(self, on_command: Callable[[str], None] | None = None) -> None:
        self._on_command = on_command
        self._server = None
        self._latest_telemetry = b'{"v":1,"ts":0,"pgns":0,"fps":0}'

    async def start(self) -> None:
        try:
            from bless import (  # type: ignore[import-not-found]
                BlessGATTCharacteristic,
                BlessServer,
                GATTAttributePermissions,
                GATTCharacteristicProperties,
            )
        except ImportError as exc:
            raise RuntimeError(
                "Optional BLE dependency 'bless' is not installed. "
                "On a Raspberry Pi run: pip install -r bus-watcher/requirements-pi.txt"
            ) from exc

        server = BlessServer(name=DEVICE_NAME)

        def on_read(characteristic: BlessGATTCharacteristic, **_: object) -> bytearray:
            if characteristic.uuid.lower() == CHAR_TELEMETRY_UUID:
                return bytearray(self._latest_telemetry)
            return bytearray()

        def on_write(characteristic: BlessGATTCharacteristic, value: bytes, **_: object) -> None:
            if characteristic.uuid.lower() == CHAR_CONTROL_UUID and self._on_command is not None:
                cmd = value.decode("utf-8", errors="ignore").strip()
                if cmd:
                    self._on_command(cmd)

        server.read_request_func = on_read
        server.write_request_func = on_write

        await server.add_new_service(SERVICE_UUID)
        await server.add_new_characteristic(
            SERVICE_UUID,
            CHAR_TELEMETRY_UUID,
            GATTCharacteristicProperties.read | GATTCharacteristicProperties.notify,
            self._latest_telemetry,
            GATTAttributePermissions.readable,
        )
        await server.add_new_characteristic(
            SERVICE_UUID,
            CHAR_PGN_SNIFF_UUID,
            GATTCharacteristicProperties.notify,
            b"",
            GATTAttributePermissions.readable,
        )
        await server.add_new_characteristic(
            SERVICE_UUID,
            CHAR_CONTROL_UUID,
            GATTCharacteristicProperties.write | GATTCharacteristicProperties.write_without_response,
            b"",
            GATTAttributePermissions.writeable,
        )
        await server.start()
        self._server = server

    async def notify_telemetry(self, snapshot: dict) -> None:
        payload = json.dumps(snapshot, separators=(",", ":")).encode("utf-8")
        self._latest_telemetry = payload
        if self._server is not None:
            char = self._server.get_characteristic(CHAR_TELEMETRY_UUID)
            char.value = bytearray(payload)
            self._server.update_value(SERVICE_UUID, CHAR_TELEMETRY_UUID)

    async def notify_pgn(self, sniffer_entry: dict) -> None:
        if self._server is not None:
            payload = json.dumps(sniffer_entry, separators=(",", ":")).encode("utf-8")
            char = self._server.get_characteristic(CHAR_PGN_SNIFF_UUID)
            char.value = bytearray(payload)
            self._server.update_value(SERVICE_UUID, CHAR_PGN_SNIFF_UUID)

    async def stop(self) -> None:
        if self._server is not None:
            await self._server.stop()
            self._server = None


if __name__ == "__main__":
    print(
        f"PiBleBridge module ready (service={SERVICE_UUID}, name={DEVICE_NAME}). "
        "Run on a Raspberry Pi with BlueZ and `pip install bless` to advertise.",
        file=sys.stderr,
    )
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        pass
