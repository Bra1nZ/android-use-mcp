"""Shared exception types."""

from __future__ import annotations


class AdbError(RuntimeError):
    """An ADB command failed or the device is unavailable."""


class ConnectionError(AdbError):
    """The bridge could not find or establish a device connection."""


class PairingRequired(ConnectionError):
    """A device is advertising wireless debugging but is not paired yet."""

    def __init__(self, message: str, *, host: str, port: int | None):
        super().__init__(message)
        self.host = host
        self.port = port
