"""Render temporary Telegram login tokens locally and await Telegram's approval."""

import asyncio
import base64
from io import BytesIO
import time


def available():
    try:
        from qrcode.image.pure import PyPNGImage  # noqa: F401
    except ImportError:
        return False
    return True


def image(url):
    import qrcode
    from qrcode.image.pure import PyPNGImage

    output = BytesIO()
    qrcode.make(url, image_factory=PyPNGImage, box_size=6, border=4).save(output)
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


async def wait_for_approval(client, publish):
    while True:
        async with asyncio.timeout(20):
            # An idle proxy can close the socket while the owner scans the code.
            # Reuse the same Telethon session and connect again before asking for a replacement.
            await client.connect()
            qr = await client.qr_login()
        expires = qr.expires.timestamp()
        if expires <= time.time():
            raise TimeoutError("Telegram issued an expired QR code")
        waiting = asyncio.create_task(qr.wait())
        try:
            # Telethon must subscribe to UpdateLoginToken before a code can be scanned.
            await asyncio.sleep(0)
            publish(image(qr.url), expires)
            return await waiting
        except TimeoutError:
            # The async timer and the wall clock can disagree slightly near expiry.
            if expires - time.time() > 0.5:
                raise
            publish("", 0)
        finally:
            if not waiting.done():
                waiting.cancel()
                await asyncio.gather(waiting, return_exceptions=True)


async def cancelled(stop):
    while not stop.is_set():
        await asyncio.sleep(0.15)
