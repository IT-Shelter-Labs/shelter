"""Telegram MTProto over TLS WebSocket when an HTTP proxy is configured."""

import asyncio

from telethon.network.connection.tcpobfuscated import ConnectionTcpObfuscated
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.proxy import get_proxy
from websockets.uri import parse_uri

# Telegram's published secure WebSocket endpoints for production DCs.
_DATA_CENTERS = {1: "pluto", 2: "venus", 3: "aurora", 4: "vesta", 5: "flora"}


class _WebSocketStream:
    """Present the binary WebSocket payload as the byte stream Telethon expects."""

    def __init__(self, socket):
        self.socket = socket
        self.incoming = bytearray()
        self.outgoing = bytearray()

    async def readexactly(self, size):
        try:
            while len(self.incoming) < size:
                payload = await self.socket.recv()
                if not isinstance(payload, bytes):
                    raise ConnectionError("Unexpected Telegram WebSocket frame")
                self.incoming.extend(payload)
        except ConnectionClosed as error:
            raise ConnectionError("Telegram closed the connection") from error
        data = bytes(self.incoming[:size])
        del self.incoming[:size]
        return data

    def write(self, data):
        self.outgoing.extend(data)

    async def drain(self):
        if self.outgoing:
            data = bytes(self.outgoing)
            self.outgoing.clear()
            try:
                await self.socket.send(data)
            except ConnectionClosed as error:
                raise ConnectionError("Telegram closed the connection") from error

    def close(self):
        asyncio.create_task(self.socket.close())

    async def wait_closed(self):
        await self.socket.wait_closed()


class TelegramConnection(ConnectionTcpObfuscated):
    def _websocket_url(self):
        name = _DATA_CENTERS.get(self._dc_id)
        return f"wss://{name}.web.telegram.org/apiws" if name else None

    async def _connect(self, timeout=None, ssl=None):
        url = self._websocket_url()
        proxy = get_proxy(parse_uri(url)) if url else None
        if not proxy or not proxy.lower().startswith(("http://", "https://")):
            await super()._connect(timeout=timeout, ssl=ssl)
            return
        try:
            socket = await connect(url, proxy=proxy, subprotocols=["binary"], open_timeout=timeout,
                                   close_timeout=1, compression=None, max_size=16 * 1024 * 1024)
            try:
                if socket.subprotocol != "binary":
                    raise ConnectionError("Telegram did not accept the binary protocol")
                self._reader = self._writer = _WebSocketStream(socket)
                self._codec = self.packet_codec(self)
                self._init_conn()
                await self._writer.drain()
            except BaseException:
                await socket.close()
                raise
        except (WebSocketException, ValueError) as error:
            raise ConnectionError("Telegram WebSocket connection failed") from error
