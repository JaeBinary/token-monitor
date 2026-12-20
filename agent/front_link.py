"""Finding the Toss Front on the local network and pairing with it.

The Front app answers GET /v1/hello on port 9000 without a key, so the PC asks every address of
its own /24 networks; only outgoing connections, so the Windows firewall needs no rule. Pairing
sends the six-digit code shown on the Front together with a key generated here; from then on the
agent pushes with that key. The Front's install id, kept in agent.json, finds it again after its
address changes.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import os
import secrets
import socket
import urllib.error
import urllib.request
from pathlib import Path

PORT = 9000
APP = "tokenmonitor"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # LAN only, never through a proxy

PAIR_ERRORS = {
    400: "Front가 요청을 거부했습니다.",
    403: "코드가 맞지 않습니다.",
    409: "Front에 연결 코드가 표시돼 있지 않습니다. Front 메뉴에서 'PC 연결 코드 보기'를 누르세요.",
    429: "잘못된 코드를 여러 번 입력했습니다. 30초 뒤 Front에 새로 표시되는 코드로 다시 시도하세요.",
}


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


def hello(host: str, port: int = PORT, timeout: float = 1.0) -> dict | None:
    """The Front's self-description, or None when host is not a Token Monitor Front."""
    try:
        with _OPENER.open(f"http://{host}:{port}/v1/hello", timeout=timeout) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("app") != APP:
        return None
    return {**data, "host": host}


def discover(hosts: list[str] | None = None, port: int = PORT, timeout: float = 0.8, workers: int = 64) -> list[dict]:
    """Every Front that answers, searching this PC's /24 networks unless hosts are given."""
    if hosts is None:
        hosts = [str(h) for network in local_networks() for h in network.hosts()]
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        return [found for found in pool.map(lambda h: hello(h, port, timeout), hosts) if found]


def pair(host: str, code: str, port: int = PORT, timeout: float = 5.0) -> str:
    """Hands the Front a new access key, authorized by the code on its screen. Returns the key."""
    key = secrets.token_urlsafe(32)
    body = json.dumps({"code": code.strip().replace(" ", ""), "key": key, "host": socket.gethostname()}).encode("utf-8")
    request = urllib.request.Request(f"http://{host}:{port}/v1/pair", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            response.read()
    except urllib.error.HTTPError as err:
        err.close()
        raise PairError(PAIR_ERRORS.get(err.code, f"Front 응답 오류 (HTTP {err.code})")) from None
    except OSError as err:
        raise PairError(f"Front에 연결하지 못했습니다 ({err}).") from None
    return key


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


def save_pairing(path: Path, front: dict, key: str, port: int = PORT) -> dict:
    """Stores the paired Front in agent.json, keeping any other agent options."""
    cfg = load_config(path)
    cfg.update(front=f"http://{front['host']}:{port}", key=key, frontId=front.get("id"), frontName=front.get("name"))
    write_config(path, cfg)
    return cfg


def relocate(path: Path, front_id: str, current_url: str, hosts: list[str] | None = None, port: int = PORT) -> str | None:
    """Looks for the paired Front at a new address; rewrites agent.json and returns the new URL if it moved."""
    for found in discover(hosts, port):
        if found.get("id") == front_id:
            url = f"http://{found['host']}:{port}"
            if current_url.rstrip("/").removesuffix("/v1/snapshot") == url:
                return None
            cfg = load_config(path)
            cfg["front"] = url
            write_config(path, cfg)
            return url
    return None
