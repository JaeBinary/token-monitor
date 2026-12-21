"""Local discovery, two-screen pairing and authenticated address changes."""
from __future__ import annotations

import concurrent.futures
import functools
import ipaddress
import json
import os
import socket
from pathlib import Path

import secure

PORT = 9000


class PairError(Exception):
    pass


def local_networks() -> list[ipaddress.IPv4Network]:
    """The /24 networks of this PC's private IPv4 addresses, the one with the default route first."""
    addresses = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))           # picks the outgoing interface; nothing is sent
            addresses.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        addresses += [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    networks: list[ipaddress.IPv4Network] = []
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            network = ipaddress.ip_network(f"{address}/24", strict=False)
            if network not in networks:
                networks.append(network)
    return networks


@functools.lru_cache(maxsize=1)
def discovery_link():
    return secure.Link(secure.create_identity(), enrollment=True)


@functools.lru_cache(maxsize=1)
def paired_link(credentials):
    return secure.Link(secure.unseal(credentials))


def hello(host: str, port: int = PORT, timeout: float = 2.0, *, credentials=None) -> dict | None:
    try:
        link = paired_link(credentials) if credentials else discovery_link()
        reply = link.request(host, port, {"type": "hello"}, timeout)
        if reply.get("status") != "ok" or bool(reply.get("trusted")) != bool(credentials):
            return None
        return {"host": host, "name": str(reply.get("name", "Token Monitor"))[:80],
                "version": str(reply.get("version", ""))[:32], "paired": bool(credentials),
                "pairing": bool(reply.get("pairing"))}
    except (ValueError, OSError, KeyError, TypeError):
        return None


def discover(hosts=None, port=PORT, timeout=1.2, workers=32, *, credentials=None):
    if hosts is None:
        hosts = [str(h) for network in local_networks() for h in network.hosts()]
    if not credentials:
        discovery_link()
    else:
        paired_link(credentials)
    def probe(host):
        return hello(host, port, timeout, credentials=credentials)
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        return [found for found in pool.map(probe, hosts) if found]


def pair(host: str, code: str, *, confirm, port=PORT, timeout=8.0) -> str:
    """Pin only after both users approve the same certificate comparison on this TLS session."""
    code = code.replace(" ", "")
    if not (len(code) == 6 and code.isascii() and code.isdigit()):
        raise PairError("6자리 숫자를 입력하세요.")
    try:
        identity = secure.create_identity()
        with secure.Link(identity, enrollment=True).connect(host, port, timeout) as (channel, cert):
            secure.send(channel, {"type": "pair", "code": code})
            reply = secure.receive(channel)
            if reply.get("status") != "compare":
                raise PairError("연결 코드가 맞지 않거나 만료됐습니다. Front를 확인하세요.")
            check = secure.comparison(cert, identity["client"])
            pending = secure.seal(identity, cert)
            channel.settimeout(105)
            approved = confirm(check) is True
            secure.send(channel, {"type": "confirm", "approved": approved})
            if not approved or secure.receive(channel).get("status") != "paired":
                raise PairError("양쪽 기기에서 인증을 승인해야 합니다.")
        return pending
    except (ValueError, OSError, KeyError) as err:
        raise PairError("보안 연결에 실패했습니다. Front에서 연결 코드를 새로 열어 주세요.") from err


def load_config(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    staging.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(staging, path)


def save_pairing(path: Path, front: dict, credentials: str, port: int = PORT) -> None:
    cfg = load_config(path)
    for old in ("key", "frontId", "host"):
        cfg.pop(old, None)
    cfg.update(front=f"tls://{secure.address(front['host'])}:{port}", credentials=credentials,
               frontName=front.get("name") or "Token Monitor")
    write_config(path, cfg)


def relocate(path: Path, credentials: str, current_url: str, hosts=None, port=PORT) -> str | None:
    for found in discover(hosts, port, credentials=credentials):
        url = f"tls://{found['host']}:{port}"
        cfg = load_config(path)
        if cfg.get("credentials") != credentials or cfg.get("front") != current_url or url == current_url:
            return None
        cfg["front"] = url
        cfg["frontName"] = found["name"]
        write_config(path, cfg)
        return url
    return None
