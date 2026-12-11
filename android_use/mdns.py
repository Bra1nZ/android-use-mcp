"""Dependency-free mDNS discovery for Android wireless debugging.

Android 11+ advertises `_adb-tls-connect._tcp` and, while the pairing dialog is
open, `_adb-tls-pairing._tcp`. Multicast mDNS does not cross every VM/NAT
boundary, so this module sends a unicast DNS query with the QU bit set directly
to the device (or to every host in a /24). Android's responder answers that.
"""

from __future__ import annotations

import ipaddress
import random
import select
import socket
import struct
import time
from dataclasses import dataclass, field
from typing import Iterable

CONNECT_SERVICE = "_adb-tls-connect._tcp.local"
PAIRING_SERVICE = "_adb-tls-pairing._tcp.local"
MDNS_PORT = 5353
MAX_PACKET = 9000


@dataclass
class MdnsService:
    instance: str
    service_type: str
    host: str
    port: int
    addresses: tuple[str, ...] = ()
    txt: tuple[str, ...] = ()
    source_ip: str | None = None


@dataclass
class DiscoveryResult:
    connect: list[MdnsService] = field(default_factory=list)
    pairing: list[MdnsService] = field(default_factory=list)
    hosts_queried: int = 0
    responses: int = 0


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        encoded = label.encode("utf-8")
        if len(encoded) > 63:
            raise ValueError(f"mDNS label too long: {label!r}")
        out += bytes([len(encoded)]) + encoded
    return out + b"\x00"


def _read_name(data: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    end = offset
    seen: set[int] = set()

    while True:
        if offset >= len(data):
            return ".".join(labels), end
        length = data[offset]
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                return ".".join(labels), end
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                end = offset + 2
            if pointer in seen:
                return ".".join(labels), end
            seen.add(pointer)
            offset = pointer
            jumped = True
            continue
        offset += 1
        if length == 0:
            if not jumped:
                end = offset
            break
        if offset + length > len(data):
            return ".".join(labels), end
        labels.append(data[offset:offset + length].decode("utf-8", "replace"))
        offset += length
    return ".".join(labels), end


def _parse_records(data: bytes) -> list[tuple[str, int, int, int, object]]:
    if len(data) < 12:
        return []
    _, _, question_count, answer_count, authority_count, additional_count = struct.unpack(
        "!6H", data[:12]
    )
    offset = 12
    for _ in range(question_count):
        _, offset = _read_name(data, offset)
        offset += 4

    records: list[tuple[str, int, int, int, object]] = []
    for _ in range(answer_count + authority_count + additional_count):
        name, offset = _read_name(data, offset)
        if offset + 10 > len(data):
            break
        rtype, rclass, ttl, rdlength = struct.unpack("!HHIH", data[offset:offset + 10])
        offset += 10
        if offset + rdlength > len(data):
            break
        rdata = data[offset:offset + rdlength]
        rdata_start = offset
        offset += rdlength

        value: object = None
        if rtype == 12:  # PTR
            value, _ = _read_name(data, rdata_start)
        elif rtype == 33 and len(rdata) >= 6:  # SRV
            priority, weight, port = struct.unpack("!HHH", rdata[:6])
            target, _ = _read_name(data, rdata_start + 6)
            value = {
                "priority": priority,
                "weight": weight,
                "port": port,
                "target": target,
            }
        elif rtype == 16:  # TXT
            strings: list[str] = []
            pos = 0
            while pos < len(rdata):
                size = rdata[pos]
                pos += 1
                strings.append(rdata[pos:pos + size].decode("utf-8", "replace"))
                pos += size
            value = strings
        elif rtype == 1 and len(rdata) == 4:  # A
            value = socket.inet_ntop(socket.AF_INET, rdata)
        elif rtype == 28 and len(rdata) == 16:  # AAAA
            value = socket.inet_ntop(socket.AF_INET6, rdata)
        records.append((name, rtype, rclass & 0x7FFF, ttl, value))
    return records


def _services_from_records(
    records: Iterable[tuple[str, int, int, int, object]],
    source_ip: str,
) -> list[MdnsService]:
    addresses: dict[str, list[str]] = {}
    instances: dict[str, dict] = {}
    ptrs: list[tuple[str, str]] = []

    for name, rtype, _rclass, _ttl, value in records:
        if rtype in (1, 28) and isinstance(value, str):
            addresses.setdefault(name, []).append(value)
        elif rtype == 12 and isinstance(value, str):
            ptrs.append((name, value))
        elif rtype == 33 and isinstance(value, dict):
            item = instances.setdefault(name, {})
            item["srv"] = value
        elif rtype == 16 and isinstance(value, list):
            item = instances.setdefault(name, {})
            item["txt"] = value

    for service_type, instance in ptrs:
        instances.setdefault(instance, {})["service_type"] = service_type

    services: list[MdnsService] = []
    for instance, item in instances.items():
        if "_adb-tls-connect._tcp" not in instance and "_adb-tls-pairing._tcp" not in instance:
            continue
        srv = item.get("srv") or {}
        if not srv:
            continue
        service_type = item.get("service_type")
        if not service_type:
            service_type = (
                CONNECT_SERVICE if "_adb-tls-connect._tcp" in instance else PAIRING_SERVICE
            )
        target = srv.get("target") or ""
        addrs = tuple(dict.fromkeys(addresses.get(target, []) + [source_ip]))
        services.append(
            MdnsService(
                instance=instance,
                service_type=service_type,
                host=source_ip,
                port=int(srv.get("port") or 0),
                addresses=addrs,
                txt=tuple(item.get("txt") or ()),
                source_ip=source_ip,
            )
        )
    return services


def _query_packet(service: str, txid: int | None = None) -> bytes:
    txid = random.randint(0, 0xFFFF) if txid is None else txid
    header = struct.pack("!6H", txid, 0, 1, 0, 0, 0)
    question = _encode_name(service) + struct.pack("!HH", 12, 0x8001)  # PTR + QU
    return header + question


def query_hosts(
    hosts: Iterable[str],
    services: Iterable[str] = (CONNECT_SERVICE,),
    *,
    timeout: float = 0.8,
) -> list[MdnsService]:
    """Send unicast mDNS queries and collect the ADB services that answer."""
    host_list = [str(ipaddress.ip_address(host)) for host in hosts]
    if not host_list:
        return []

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    sock.setblocking(False)
    query_by_service = {service: _query_packet(service) for service in services}

    sent = 0
    for host in host_list:
        for packet in query_by_service.values():
            try:
                sock.sendto(packet, (host, MDNS_PORT))
                sent += 1
            except OSError:
                pass

    deadline = time.monotonic() + max(0.1, timeout)
    seen_packets: set[bytes] = set()
    found: list[MdnsService] = []

    try:
        while time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            ready, _, _ = select.select([sock], [], [], min(0.2, remaining))
            if not ready:
                continue
            try:
                data, addr = sock.recvfrom(MAX_PACKET)
            except BlockingIOError:
                continue
            if data in seen_packets:
                continue
            seen_packets.add(data)
            found.extend(_services_from_records(_parse_records(data), addr[0]))
    finally:
        sock.close()

    deduped: dict[tuple[str, str, int], MdnsService] = {}
    for service in found:
        key = (service.instance, service.service_type, service.port)
        deduped.setdefault(key, service)
    return list(deduped.values())


def discover(
    host: str,
    *,
    timeout: float = 0.8,
    include_pairing: bool = True,
) -> DiscoveryResult:
    services = [CONNECT_SERVICE]
    if include_pairing:
        services.append(PAIRING_SERVICE)
    found = query_hosts([host], services, timeout=timeout)
    result = DiscoveryResult(hosts_queried=1, responses=len(found))
    for service in found:
        if service.service_type == CONNECT_SERVICE or "_adb-tls-connect._tcp" in service.instance:
            result.connect.append(service)
        elif service.service_type == PAIRING_SERVICE or "_adb-tls-pairing._tcp" in service.instance:
            result.pairing.append(service)
    return result


def subnet_from_ip(host: str, prefix: int = 24) -> ipaddress.IPv4Network:
    candidate = host if "/" in host else f"{host}/{prefix}"
    network = ipaddress.ip_network(candidate, strict=False)
    if not isinstance(network, ipaddress.IPv4Network):
        raise ValueError("Only IPv4 subnets are supported")
    return network


def scan_subnet(
    subnet: str | ipaddress.IPv4Network,
    *,
    timeout: float = 1.5,
    include_pairing: bool = True,
    max_hosts: int = 254,
) -> DiscoveryResult:
    network = subnet if isinstance(subnet, ipaddress.IPv4Network) else subnet_from_ip(subnet)
    hosts = [str(host) for host in network.hosts()]
    hosts = hosts[:max_hosts]
    services = [CONNECT_SERVICE]
    if include_pairing:
        services.append(PAIRING_SERVICE)
    found = query_hosts(hosts, services, timeout=timeout)
    result = DiscoveryResult(hosts_queried=len(hosts), responses=len(found))
    for service in found:
        if service.service_type == CONNECT_SERVICE or "_adb-tls-connect._tcp" in service.instance:
            result.connect.append(service)
        elif service.service_type == PAIRING_SERVICE or "_adb-tls-pairing._tcp" in service.instance:
            result.pairing.append(service)
    return result
