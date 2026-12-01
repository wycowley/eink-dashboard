"""Which IP addresses sandboxed code may reach."""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable

Resolver = Callable[[str, int], Awaitable[list[str]]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


async def resolve(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(entry[4][0] for entry in found))


def _unwrap(ip: IPAddress) -> IPAddress:
    """The IPv4 address an IPv6 one stands for, if any."""
    if isinstance(ip, ipaddress.IPv6Address):
        if embedded := ip.ipv4_mapped or ip.sixtofour:
            return embedded
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def _is_own(ip: IPAddress) -> bool:
    """Whether this machine has the address: only then can a socket bind to it."""
    family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.bind((str(ip), 0))
    except OSError:
        return False
    return True


def blocked_reason(address: str, *, allow_local: bool) -> str | None:
    ip = _unwrap(ipaddress.ip_address(address))
    # Never, even with allow_local: the dashboard's own API has no login.
    if ip.is_loopback or ip.is_unspecified or _is_own(ip):
        return "it is this dashboard itself"
    if ip.is_link_local or ip.is_multicast or ip.is_reserved:
        return "it is a reserved address"
    if isinstance(ip, ipaddress.IPv6Address) and ip.teredo:
        return "it is a reserved address"
    if not ip.is_global and not allow_local:
        return "it is on the local network"
    return None
