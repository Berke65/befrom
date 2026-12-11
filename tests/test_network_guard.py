"""Dış ağ testlerden kapalıdır. Yerel adres açık kalır."""

import socket

import pytest
from pytest_socket import SocketConnectBlockedError


def test_external_network_is_blocked() -> None:
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("1.1.1.1", 443), timeout=1)


def test_localhost_is_not_blocked() -> None:
    client = socket.socket()
    try:
        with pytest.raises(ConnectionRefusedError):
            client.connect(("127.0.0.1", 1))
    finally:
        client.close()
