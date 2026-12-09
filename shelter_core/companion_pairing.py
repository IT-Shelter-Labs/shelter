"""Local QR pairing for the desktop control endpoint (never sent to a service)."""
import ipaddress
import re
import socket
import ssl
from urllib.parse import urlencode, urlsplit

from shelter_core import companion_devices, telegram_qr

_PRIVATE = tuple(ipaddress.ip_network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I)


def https_base(value):
    """The owner may opt into an existing HTTPS address; never add a listener."""
    if value in ("", None):
        return ""
    if not isinstance(value, str) or len(value) > 250 or any(ord(c) < 33 or ord(c) > 126 for c in value) or "\\" in value:
        raise ValueError("Укажите полный HTTPS-адрес пульта без пути и параметров.")
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname or ""
        if url.scheme != "https" or not host or url.username is not None or url.password is not None or url.path not in ("", "/") or "?" in value or "#" in value or port == 0:
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if host.lower() == "localhost" or "." not in host or not all(_HOSTNAME.fullmatch(part) for part in host.split(".")):
                raise ValueError from None
        else:
            if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast:
                raise ValueError
        return f"https://{url.netloc}"
    except ValueError:
        raise ValueError("Укажите полный HTTPS-адрес пульта без пути и параметров.") from None


def lan_endpoints(listener):
    import psutil
    host, port = listener.server_address[:2]
    scheme = "https" if isinstance(listener.socket, ssl.SSLSocket) else "http"
    stats, addresses = psutil.net_if_stats(), psutil.net_if_addrs()
    candidates = {}
    for adapter, records in addresses.items():
        if adapter in stats and not stats[adapter].isup:
            continue
        for record in records:
            if record.family != socket.AF_INET or host not in ("0.0.0.0", record.address):
                continue
            address = ipaddress.IPv4Address(record.address)
            if any(address in network for network in _PRIVATE):
                network_prefix = str(record.netmask or "")
                if network_prefix == "255.255.255.255":
                    continue
                candidates.setdefault(address, adapter)
    def score(entry):
        address, adapter = entry
        name = adapter.casefold()
        virtual = any(label in name for label in ("virtual", "vethernet", "wsl", "hyper-v", "docker", "vpn", "vmware", "tailscale")) or name.startswith(("tun", "tap", "wg"))
        return virtual, int(address)
    return [{"endpoint": f"{scheme}://{address}:{port}", "adapter": adapter}
            for address, adapter in sorted(candidates.items(), key=score)[:8]]


def pair_uri(endpoint, code):
    return "shelter://pair?" + urlencode({"v": "1", "endpoint": endpoint, "code": code})


def offer(service, https=None):
    external = https_base(https)
    listener = getattr(service, "server", None)
    if listener is None:
        if service is None or not service.enabled:
            raise ValueError("Включите пульт для телефона и перезапустите Джарвиса.")
        raise ValueError("Пульт не запущен. Проверьте, не занят ли порт, и настройки HTTPS, затем перезапустите Джарвиса.")
    choices = lan_endpoints(listener)
    if external:
        choices = [{"endpoint": external, "adapter": "HTTPS"}] + [e for e in choices if e["endpoint"] != external]
    if not choices:
        host = listener.server_address[0]
        return {"endpoints": [], "reason": "loopback" if ipaddress.ip_address(host).is_loopback else "no-lan"}
    result = companion_devices.pairing_code(kind="phone")
    available = telegram_qr.available()
    result["endpoints"] = [{**entry, "qrImage": telegram_qr.image(pair_uri(entry["endpoint"], result["code"])) if available else ""}
                           for entry in choices]
    result["qrAvailable"] = available
    return result
