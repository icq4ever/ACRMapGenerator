"""The PC with the game, seen from the app that draws: the one paired with (app data folder, remote/game_pc.json) and the
connection to it. Its certificate is looked at before anything is sent: only the one paired with is talked to."""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import BinaryIO

from ..core import paths
from . import APP, PORT, PROTOCOL, discovery, pairing
from .identity import clean_name, fingerprint, folder, pc_name, read_json, write_private

CONNECT_S = 4.0
CALL_S = 20.0
LONG_S = 300.0  # a call that reads whole Stage IRs from the disk
LOOK_AGAIN_S = 20.0  # between two looks on the network for a PC that does not answer
CHUNK = 1 << 18


class NoAnswer(ConnectionError):
    """The PC with the game does not answer: off, asleep, not in remote mode, or the network."""


class NotPaired(RuntimeError):
    """The PC with the game does not know this app any more."""


@dataclass(frozen=True)
class Machine:
    id: str
    name: str
    address: str
    port: int
    fingerprint: str
    token: str

    @property
    def where(self) -> str:
        return f"{self.address}:{self.port}"


def _store() -> Path:
    return folder() / "game_pc.json"


_keeping = threading.RLock()  # the page looks at the connection while it changes the pairing


def _keep(**changes) -> None:
    with _keeping:
        write_private(_store(), json.dumps({**read_json(_store()), **changes}, indent=1).encode())


def paired_with() -> Machine | None:
    """The PC paired with, used or not."""
    try:
        return Machine(**read_json(_store())["machine"])
    except (KeyError, TypeError):
        return None


def machine() -> Machine | None:
    """The PC that does step 8; None: this one."""
    return paired_with() if read_json(_store()).get("on") else None


def use(on: bool) -> None:
    if on and paired_with() is None:
        raise RuntimeError("pair with the PC that has the game first")
    _keep(on=bool(on))


def forget() -> None:
    """The pairing taken away here, and there when it answers."""
    m = paired_with()
    _keep(on=False, machine=None)
    if m:
        try:
            Link(m).call("unpair")
        except (NoAnswer, RuntimeError):
            pass


def parse(text: str) -> tuple[str, int]:
    """An address as typed: "192.168.1.20", "gaming-pc:47600"."""
    host, _, port = str(text).strip().partition(":")
    if not host or any(c.isspace() or c in "/\\@[]" for c in host) or (port and not port.isdigit()):
        raise ValueError(f"{text!r}: an address such as 192.168.1.20 or 192.168.1.20:{PORT}")
    number = int(port) if port else PORT
    if not 0 < number < 65536:
        raise ValueError(f"{port}: not a port")
    return host, number


class _Connection(http.client.HTTPSConnection):
    """HTTPS to the certificate of this fingerprint; None: any, for the pairing, which then proves whose it is."""

    def __init__(self, host: str, port: int, wanted: str | None):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # its fingerprint is looked at below
        super().__init__(host, port, timeout=CONNECT_S, context=ctx)
        self.wanted = wanted
        self.seen = ""

    def connect(self) -> None:
        super().connect()
        self.seen = fingerprint(self.sock.getpeercert(binary_form=True))
        if self.wanted is not None and self.seen != self.wanted:
            self.close()
            raise NoAnswer("another program or PC answers at this address")


def _ask(c: _Connection, method: str, path: str, args: dict | None, token: str = "", timeout: float = CALL_S) -> dict:
    if c.sock is None:
        c.connect()
    c.sock.settimeout(timeout)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    c.request(method, path, None if args is None else json.dumps(args).encode(), headers)
    return _answer(c)


def _answer(c: _Connection) -> dict:
    r = c.getresponse()
    body = r.read()
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise NoAnswer("not an answer of the app")
    if r.status == 401:
        raise NotPaired("this app is no longer paired with it")
    if r.status != 200:
        raise RuntimeError(str(data.get("error") or f"error {r.status}"))
    return data


NETWORK = (OSError, http.client.HTTPException)


def pair(addresses: list[str], port: int, key: str) -> Machine:
    """Pair with the PC in remote mode at one of these addresses by the key it shows, and use it for step 8."""
    key = pairing.typed(key)
    client = read_json(_store()).get("client") or secrets.token_hex(16)
    c = hello = why = None
    for address in addresses:
        c = _Connection(address, port, None)
        try:
            hello = _ask(c, "GET", "/hello", None)
            break
        except NETWORK as e:
            why = e
            c.close()
    if hello is None or c is None:
        raise NoAnswer(f"nothing answers at {', '.join(addresses)}, port {port} ({why})")
    try:
        if hello.get("app") != APP:
            raise RuntimeError("what answers there is not the app in remote mode")
        nonce = secrets.token_hex(16)
        r = _ask(c, "POST", "/pair", {"nonce": nonce})
        theirs = str(r.get("nonce"))
        if not pairing.same(r.get("proof"), pairing.proof(key, pairing.REMOTE, c.seen, nonce, theirs)):
            raise RuntimeError("the key is not the one it shows")
        mine = pairing.proof(key, pairing.APP, c.seen, nonce, theirs)
        r = _ask(c, "POST", "/pair", {"nonce": nonce, "proof": mine, "client": client, "name": pc_name()})
        m = Machine(c.seen[:32], clean_name(hello.get("name") or "") or c.host, c.host, port, c.seen, str(r["token"]))
    except NETWORK as e:
        raise NoAnswer(f"the connection was lost while pairing ({e})") from None
    finally:
        c.close()
    _keep(client=client, machine=asdict(m), on=True)
    return m


class Link:
    """The connection to a paired PC, kept for the next call, opened again when it was lost. A PC that does not answer at
    its address is looked for on the network: it may have another one now."""

    def __init__(self, m: Machine):
        self.machine = m
        self._c: _Connection | None = None
        self._lock = threading.RLock()
        self._looked = -LOOK_AGAIN_S

    def close(self) -> None:
        with self._lock:
            if self._c:
                self._c.close()
                self._c = None

    def _open(self) -> _Connection:
        m = self.machine
        c = _Connection(m.address, m.port, m.fingerprint)
        try:
            c.connect()
        except NETWORK as e:
            c.close()
            if time.monotonic() - self._looked < LOOK_AGAIN_S:
                raise NoAnswer(str(e)) from None
            c = self._elsewhere()
            if c is None:
                raise NoAnswer(str(e)) from None
        self._c = c
        return c

    def _elsewhere(self) -> _Connection | None:
        self._looked = time.monotonic()
        try:
            found = next((pc for pc in discovery.find(ident=self.machine.id) if pc["id"] == self.machine.id), None)
        except Exception:  # noqa: BLE001 - no multicast on this network
            return None
        for address in found["addresses"] if found else []:
            c = _Connection(address, found["port"], self.machine.fingerprint)
            try:
                c.connect()
            except NETWORK:
                c.close()
                continue
            self.machine = replace(self.machine, address=address, port=found["port"])
            with _keeping:
                now = paired_with()
                if now and now.id == self.machine.id:
                    _keep(machine=asdict(replace(now, address=address, port=found["port"])))
            return c
        return None

    def _with[T](self, work: Callable[[_Connection], T]) -> T:
        with self._lock:
            kept = self._c is not None
            while True:
                c = self._c or self._open()
                try:
                    return work(c)
                except NETWORK as e:
                    self.close()
                    if not kept:
                        raise NoAnswer(str(e) or type(e).__name__) from None
                    kept = False  # the other side had closed the one kept: once more on a new one

    def hello(self) -> dict:
        return self._with(lambda c: _ask(c, "GET", "/hello", None, timeout=CONNECT_S))

    def call(self, name: str, timeout: float = CALL_S, **args) -> dict:
        return self._with(lambda c: _ask(c, "POST", f"/call/{name}", args, self.machine.token, timeout))

    def fetch(self, sha: str, size: int, to: Path) -> None:
        """A file of the game there (Service.textures), into the file `to` as it comes; checked by its SHA-256."""

        def get(c: _Connection, f: BinaryIO) -> str:
            f.seek(0)
            f.truncate()
            c.sock.settimeout(CALL_S)
            c.request("GET", f"/texture/{sha}", headers={"Authorization": f"Bearer {self.machine.token}"})
            r = c.getresponse()
            if r.status == 200 and r.length == size:
                found, left = hashlib.sha256(), size
                while left and (data := r.read(min(left, 1 << 20))):
                    try:
                        f.write(data)
                    except OSError as e:  # a full disk is not a PC that does not answer
                        self.close()
                        raise RuntimeError(f"the file could not be written here: {e}") from None
                    found.update(data)
                    left -= len(data)
                if not left and r.isclosed():
                    return found.hexdigest()
            self.close()  # the rest of the answer, if any, is not read
            if r.status == 401:
                raise NotPaired("this app is no longer paired with it")
            raise RuntimeError(f"the file could not be fetched (error {r.status})")

        with open(to, "wb", buffering=0) as f:
            got = self._with(lambda c: get(c, f))
        if got != sha:
            raise RuntimeError("the file came damaged: try again")

    def send(self, path: Path, sha: str, size: int, sent: Callable[[int], None]) -> None:
        """A file's content; sent(bytes) as it goes."""

        def put(c: _Connection) -> dict:
            c.sock.settimeout(CALL_S)
            c.putrequest("PUT", f"/file/{sha}")
            c.putheader("Authorization", f"Bearer {self.machine.token}")
            c.putheader("Content-Length", str(size))
            c.endheaders()
            left = size
            with open(path, "rb") as f:
                while left and (data := f.read(min(CHUNK, left))):
                    c.send(data)
                    left -= len(data)
                    sent(len(data))
            if left:
                self.close()
                raise RuntimeError(f"{path.name} changed while it was sent: try again")
            return _answer(c)

        try:
            self._with(put)
        except NoAnswer:
            self.call("here", timeout=CONNECT_S)  # refused before its end, the file has no answer: NotPaired says why
            raise


def state(link: Link) -> str:
    """How the PC with the game is now: "ok", "preparing" (it makes what an install needs), "down" (no answer),
    "unpaired" or "version" (not this one)."""
    try:
        if differs(link.hello()):
            return "version"
        if link.call("here", timeout=CONNECT_S).get("preparing"):
            return "preparing"
    except NotPaired:
        return "unpaired"
    except NoAnswer:
        return "down"
    return "ok"


def differs(hello: dict) -> dict | None:
    """What says that the two apps are not of one version, None when they are: {here, there, old: "here" or "there", the
    one to update, "" when it cannot be told}."""
    here, there = paths.app_version(), clean_name(hello.get("version") or "")
    if here == there and hello.get("protocol") == PROTOCOL:
        return None

    def numbers(v: str) -> tuple[int, ...]:
        return tuple(int(n) for n in v.split(".") if n.isdigit())

    def order(v: str) -> tuple:
        release, beta, of = v.partition("-beta")  # a beta comes before its release
        return numbers(release), not beta, numbers(of)

    a, b = order(here), order(there)
    return {"here": here, "there": there, "old": "here" if a < b else "there" if b < a else ""}
