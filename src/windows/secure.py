"""TLS 1.3 with one peer certificate per installation. No HTTP, proxy or bearer fallback."""
from __future__ import annotations

import base64
import ctypes
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import struct
import tempfile
from contextlib import contextmanager

LIMIT = 256 * 1024
PROTOCOL = "tm-mtls-1"


class Blob(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def protect(data: bytes, encrypt: bool) -> bytes:
    """DPAPI user scope. Neither the password nor an unencrypted PEM is written to disk."""
    if os.name != "nt":
        raise OSError("This build requires Windows DPAPI")
    src = ctypes.create_string_buffer(data)
    inp = Blob(len(data), ctypes.addressof(src))
    out = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.data, out.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


def create_identity() -> dict:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Token Monitor PC")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    password = secrets.token_urlsafe(40).encode("ascii")
    pem = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.BestAvailableEncryption(password))
    return {"pem": (cert.public_bytes(ser.Encoding.PEM) + pem).decode("ascii"),
            "password": password.decode("ascii"), "client": cert.fingerprint(hashes.SHA256()).hex()}


def seal(identity: dict, server: bytes) -> str:
    record = dict(identity, server=base64.b64encode(server).decode("ascii"), protocol=PROTOCOL)
    return base64.b64encode(protect(json.dumps(record).encode(), True)).decode("ascii")


def unseal(value: str) -> dict:
    if not isinstance(value, str) or not 0 < len(value) < 32768:
        raise ValueError("Missing link credentials")
    record = json.loads(protect(base64.b64decode(value, validate=True), False))
    if not isinstance(record, dict) or record.get("protocol") != PROTOCOL:
        raise ValueError("Invalid link credentials")
    return record


def address(host: str) -> str:
    ip = ipaddress.IPv4Address(host)
    if not any(ip in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")):
        raise ValueError("Local IPv4 address required")
    return str(ip)


def comparison(server: bytes, client_hex: str) -> str:
    # Corresponds to the two leaf certificates that actually completed this handshake.
    digest = hashlib.sha256(hashlib.sha256(server).digest() + bytes.fromhex(client_hex)).hexdigest()
    return " ".join(digest[i:i+4].upper() for i in range(0, 32, 4))


def send(channel, obj: dict) -> None:
    data = json.dumps(obj, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()
    if not 0 < len(data) <= LIMIT:
        raise ValueError("Invalid frame size")
    channel.sendall(struct.pack(">I", len(data)) + data)


def receive(channel) -> dict:
    def read(size):
        buf = bytearray()
        while len(buf) < size:
            part = channel.recv(size - len(buf))
            if not part:
                raise ConnectionError("TLS peer closed the connection")
            buf.extend(part)
        return buf
    size, = struct.unpack(">I", read(4))
    if not 0 < size <= 8192:
        raise ValueError("Invalid response size")
    data = json.loads(read(size))
    if not isinstance(data, dict) or data.get("protocol") != PROTOCOL:
        raise ValueError("Unexpected protocol")
    return data


class Link:
    """Enrollment contexts cannot send snapshots. Normal connections require the saved leaf."""
    def __init__(self, identity: dict, *, enrollment=False):
        self.enrollment = enrollment
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False  # Exact certificate, independent of DHCP or DNS.
        if enrollment:
            # Only discovery and the physical, two-screen confirmation run before pinning.
            ctx.verify_mode = ssl.CERT_NONE
            self.server = None
        else:
            self.server = base64.b64decode(identity["server"], validate=True)
            ctx.load_verify_locations(cadata=self.server)
            ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            ctx.verify_mode = ssl.CERT_REQUIRED
        self.client = identity["client"]
        with tempfile.TemporaryDirectory(prefix="tm-tls-") as folder:
            path = Path(folder) / "encrypted.pem"
            path.write_bytes(identity["pem"].encode("ascii"))
            ctx.load_cert_chain(path, password=identity["password"])
        self.context = ctx

    @contextmanager
    def connect(self, host, port, timeout):
        with socket.create_connection((address(host), port), timeout=timeout) as raw:
            with self.context.wrap_socket(raw) as channel:
                leaf = channel.getpeercert(binary_form=True)
                if not leaf or (not self.enrollment and not hmac.compare_digest(self.server, leaf)):
                    raise ssl.SSLError("Unpaired Front")
                yield channel, leaf

    def request(self, host, port, body, timeout):
        if self.enrollment and body != {"type": "hello"}:
            raise ValueError("Paired channel required")
        with self.connect(host, port, timeout) as (channel, _):
            send(channel, body)
            return receive(channel)
