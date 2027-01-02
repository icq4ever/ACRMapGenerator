"""What the PC with the game is known by, in the app data folder's remote/: a certificate it makes for itself, once, an
identifier, the key to pair with, and the apps paired with it (their token's hash, never the token)."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import secrets
import socket
import ssl
import time
from collections.abc import Callable
from pathlib import Path

from ..core import paths
from ..install.work_lock import FileLock
from . import pairing


def folder() -> Path:
    return paths.app_data_dir() / "remote"


def _when_free[T](work: Callable[[], T]) -> T:
    """Windows refuses to replace a file that is being read, and to read one being replaced: tried again for two seconds."""
    for _ in range(40):
        try:
            return work()
        except PermissionError:
            time.sleep(0.05)
    return work()


def write_private(path: Path, data: bytes) -> None:
    """A file for this user only, written whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
    _when_free(lambda: os.replace(tmp, path))


def read_json(path: Path) -> dict:
    """{} without the file; one that is there and cannot be read raises OSError, as it is not empty."""
    try:
        got = json.loads(_when_free(lambda: path.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def pc_name() -> str:
    return clean_name(socket.gethostname()) or "PC"


def clean_name(name) -> str:
    """A PC's name as another machine gives it, fit to show."""
    return "".join(c for c in str(name) if c.isprintable())[:63].strip()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def _make_certificate() -> bytes:
    """A key and its self-signed certificate (PEM). The apps know it by its fingerprint: its name and its dates say
    nothing to them."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ACR Map Generator remote mode")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365 * 30))
        .sign(key, hashes.SHA256())
    )
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ) + cert.public_bytes(serialization.Encoding.PEM)


class Identity:
    def __init__(self):
        self.pem = folder() / "certificate.pem"
        self.store = folder() / "paired.json"
        if not self.pem.is_file():
            write_private(self.pem, _make_certificate())
        text = self.pem.read_text(encoding="ascii")
        self.fingerprint = fingerprint(ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE") :]))
        self.id = self.fingerprint[:32]

    def context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(self.pem)
        return ctx

    def pairing_key(self, new: bool = False) -> str:
        """The key to pair with, the same at each start; new: another one in its place. The apps paired stay so."""
        f = folder() / "pairing-key"
        if not new:
            try:
                return pairing.typed(f.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):  # none yet, or not a key
                pass
        key = pairing.new_key()
        write_private(f, key.encode())
        return key

    def pair(self, client: str, name: str) -> str:
        """Pair an app: its token, given once. The same app paired again has its copies back, and a new token."""
        token = secrets.token_urlsafe(32)
        app = sha256(client)[:12]
        with _changing():
            apps = paired()
            apps[app] = {"name": name, "token": sha256(token)}
            write_private(self.store, json.dumps(apps, indent=1).encode())
        return token

    def app_of(self, token: str) -> dict | None:
        """The paired app with this token: {id, name}."""
        mine = sha256(token)
        for app, a in paired().items():
            if secrets.compare_digest(str(a.get("token")), mine):
                return {"id": app, "name": str(a.get("name") or app)}
        return None


def _changing() -> FileLock:
    """paired.json read, then written: by remote mode and by the app's window."""
    return FileLock(folder() / "paired.lock", "the list of paired apps is in use: try again", wait=5)


def paired() -> dict[str, dict]:
    """The apps paired with this PC, read each time: the app's window can take one away while remote mode runs."""
    return {k: v for k, v in read_json(folder() / "paired.json").items() if isinstance(v, dict)}


def unpair(app: str) -> None:
    with _changing():
        apps = paired()
        if apps.pop(app, None) is not None:
            write_private(folder() / "paired.json", json.dumps(apps, indent=1).encode())
