"""`acr-map-generator --remote`: step 8 for an app on another PC. A console that shows its address, the key to pair with and
what it does; closing it stops it.

HTTPS, by the certificate of identity.py. GET /hello and POST /pair are for anyone; POST /call/<name> (JSON in and out,
service.CALLS) and PUT /file/<SHA-256> are for the apps paired, by their token, as
GET /texture/<SHA-256> is."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import BinaryIO

from ..core import paths
from ..core.english import in_english
from ..install import needs
from . import APP, PORT, PROTOCOL, discovery, pairing
from .files import SHA
from .identity import Identity, clean_name, paired, pc_name
from .service import Service

JSON_MOST = 32 << 20  # bytes of a call: a project's list of files is some 100 bytes a file
PAIR_MOST = 4096
UNREAD_MOST = JSON_MOST  # bytes of a refused request's body, read so that the answer arrives
REFRESH_S = 15.0  # between two looks at this PC's addresses
IDLE_S = 90.0  # a connection with nothing said on it is closed
NONCES_MOST, NONCE_S = 32, 60.0


class Pairer:
    """The key shown, and the pairings going on."""

    def __init__(self, identity: Identity):
        self.identity = identity
        self.key = identity.pairing_key()
        self._lock = threading.Lock()
        self._nonces: dict[str, tuple[str, float]] = {}  # the app's nonce: this side's, and until when

    def begin(self, theirs: str) -> dict:
        mine = secrets.token_hex(16)
        with self._lock:
            now = time.monotonic()
            self._nonces = {k: v for k, v in self._nonces.items() if v[1] > now}
            if len(self._nonces) >= NONCES_MOST:
                raise RuntimeError("too many pairings at once: try again in a minute")
            self._nonces[theirs] = (mine, now + NONCE_S)
        return {
            "nonce": mine,
            "proof": pairing.proof(self.key, pairing.REMOTE, self.identity.fingerprint, theirs, mine),
        }

    def end(self, theirs: str, proof, client: str, name: str) -> str | None:
        """The app's token, None when its proof is not the key's."""
        with self._lock:
            mine, until = self._nonces.pop(theirs, ("", 0.0))
            if until <= time.monotonic():
                return None
            good = pairing.proof(self.key, pairing.APP, self.identity.fingerprint, theirs, mine)
            if not pairing.same(proof, good):
                return None
            return self.identity.pair(client, name)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # Windows would let two programs share the port

    def __init__(self, port: int, identity: Identity, log=print, host: str = ""):
        self.identity = identity
        self.log = log
        self.service = Service(log)
        self.pairer = Pairer(identity)
        self._tls = identity.context()
        super().__init__((host, port), _Handler)

    def finish_request(self, request, client_address) -> None:
        """TLS from here, in the connection's own thread: one that says nothing holds up no other."""
        request.settimeout(IDLE_S)
        with self._tls.wrap_socket(request, server_side=True) as s:
            self.RequestHandlerClass(s, client_address, self)

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exception(), OSError):  # a connection cut, or not TLS
            traceback.print_exc()


class _Body:
    """A request's body, of a known length."""

    def __init__(self, source: BinaryIO, size: int):
        self._source = source
        self._left = size

    def read(self, n: int) -> bytes:
        data = self._source.read(min(n, self._left))
        self._left -= len(data)
        return data

    def skip(self) -> None:
        while self._left and self.read(1 << 20):
            pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # a connection kept for the next call
    server: Server

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if self.path.startswith("/texture/"):
            return self._texture(self.path.removeprefix("/texture/"))
        if self.path != "/hello":
            return self._refuse(404, "not found")
        self._answer({"app": APP, "protocol": PROTOCOL, "version": paths.app_version(),
                      "id": self.server.identity.id, "name": pc_name()})  # fmt: skip

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/pair":
            args = self._json(PAIR_MOST)
            return None if args is None else self._pair(args)
        app = self._app()
        if app is None:
            return self._refuse_unread(401, "not paired with this PC")
        args = self._json(JSON_MOST)
        if args is None:
            return None
        name = self.path.removeprefix("/call/")
        self._do(lambda: self.server.service.call(name, app, args))

    def do_PUT(self) -> None:  # noqa: N802
        app = self._app()
        if app is None:
            return self._refuse_unread(401, "not paired with this PC")
        sha, size = self.path.removeprefix("/file/"), self._length()
        if size is None or not SHA.fullmatch(sha):
            return self._refuse_unread(400, "not a file")

        body = _Body(self.rfile, size)

        def take() -> dict:
            try:
                self.server.service.take(app, sha, size, body)
            except ConnectionError:
                raise
            except Exception:
                body.skip()  # an answer before its end would be lost: the app is still sending
                raise
            return {}

        self._do(take)

    def _texture(self, sha: str) -> None:
        """A file of the game kept here, by its content; nothing else has an address. Sent as it is read: it can be large."""
        if self._app() is None:
            return self._refuse(401, "not paired with this PC")
        file = self.server.service.texture(sha) if SHA.fullmatch(sha) else None
        try:
            source = open(file, "rb") if file else None  # noqa: SIM115 - closed below
        except OSError:
            source = None
        if source is None:
            return self._refuse(404, "not a file of the game kept here")
        with source:
            self._head(os.fstat(source.fileno()).st_size, "application/octet-stream")
            shutil.copyfileobj(source, self.wfile, 1 << 20)

    def _pair(self, args: dict) -> None:
        nonce = args.get("nonce")
        if not isinstance(nonce, str) or not 16 <= len(nonce) <= 64:
            return self._refuse(400, "not a pairing")
        if "proof" not in args:
            return self._do(lambda: self.server.pairer.begin(nonce))
        client, name = args.get("client"), clean_name(args.get("name") or "")
        if not isinstance(client, str) or not 32 <= len(client) <= 64 or not name:
            return self._refuse(400, "not a pairing")
        try:
            token = self.server.pairer.end(nonce, args["proof"], client, name)
        except (OSError, RuntimeError) as e:
            self.server.log(f"Not paired with {name}: {e}")
            return self._refuse(409, f"the pairing could not be kept there: {e}")
        if token is None:
            self.server.log(f"A pairing from {self.client_address[0]} was refused: the key was not the one shown")
            return self._refuse(403, "the key is not the one shown")
        self.server.log(f"Paired with {name}")
        return self._answer({"token": token})

    def _app(self) -> dict | None:
        kind, _, token = (self.headers.get("Authorization") or "").partition(" ")
        return self.server.identity.app_of(token) if kind == "Bearer" and token else None

    def _length(self) -> int | None:
        n = self.headers.get("Content-Length") or ""
        return int(n) if n.isascii() and n.isdigit() and len(n) < 16 else None

    def _json(self, most: int) -> dict | None:
        """The call's arguments; None when refused, already answered."""
        n = self._length()
        if n is None or n > most:
            self._refuse_unread(413, "too long")
            return None
        try:
            args = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, RecursionError):
            args = None
        if not isinstance(args, dict):
            self._refuse(400, "not JSON")
            return None
        return args

    def _do(self, work) -> None:
        try:
            out = work()
        except ConnectionError:
            self.close_connection = True
            return
        except Exception as e:  # noqa: BLE001 - said to the app, which shows it
            self.server.log(f"{self.path.split('/')[1]}: {type(e).__name__}: {e}")
            self._answer({"error": in_english(str(e)) or type(e).__name__}, 409)
            return
        self._answer(out)

    def _refuse(self, code: int, why: str) -> None:
        self._answer({"error": why}, code, close=True)

    def _refuse_unread(self, code: int, why: str) -> None:
        """Before its body was read. Closed with some of it unread, the connection is reset, and the answer may be lost:
        the app would see no answer. A longer body (a file) is not read to its end: the app then asks why (Link.send)."""
        _Body(self.rfile, min(self._length() or 0, UNREAD_MOST)).skip()
        self._refuse(code, why)

    def _answer(self, data: dict, code: int = 200, close: bool = False) -> None:
        self._send(json.dumps(data).encode(), "application/json", code, close)

    def _send(self, body: bytes, kind: str, code: int = 200, close: bool = False) -> None:
        self._head(len(body), kind, code, close)
        self.wfile.write(body)

    def _head(self, size: int, kind: str, code: int = 200, close: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(size))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()


BY_HAND = {  # what remote mode cannot make: how to give it
    "game": "start remote mode with --game <its folder>",
    "work": "start remote mode with --work <a folder on the game's drive>",
}


class Preparation:
    """What an install needs of this PC, seen to as remote mode starts: what it can make is made, the rest is said."""

    def __init__(self, service: Service, again: bool = False):
        self._service = service
        self._again = again
        self._told = False
        self.settled = False

    def look(self) -> None:
        """Called again and again until it is settled: it waits for the game to be closed."""
        job = self._service.job
        if self.settled or (job and job.running):
            return
        reqs = needs.requirements()
        missing = [r for r in reqs if not r["ok"] and r["key"] != "closed" and r["key"] not in needs.FIXED_BY]
        if missing:
            print("To install, this PC still needs:")
            for r in missing:
                print(f"  {r['title']}: {r['detail']}")
                how = BY_HAND.get(r["key"]) or r.get("command")
                if how:
                    print(f"    {how}")
            print("Then start remote mode again.")
        elif needs.to_prepare(reqs, self._again):
            if needs.game_running():
                if not self._told:
                    print("To get ready, it has to read the game's files: close the game, and it starts")
                self._told = True
                return
            try:
                self._service.prepare(self._again)
            except (OSError, RuntimeError) as e:
                print(f"Not ready to install: {e}")
        self.settled = True


def main(port: int = PORT, new_key: bool = False, refresh: bool = False) -> None:
    """Remote mode until it is closed, or Ctrl+C. new_key: another pairing key than the one of the last time. refresh:
    the game's mappings and base files made again."""
    from ..install import play

    if hasattr(sys.stdout, "reconfigure"):
        # each line at once, into a file too, whose encoding may not have every character
        sys.stdout.reconfigure(line_buffering=True, errors="replace")
    identity = Identity()
    if new_key:
        identity.pairing_key(new=True)
    try:
        server = Server(port, identity)
    except OSError as e:
        sys.exit(f"Remote mode cannot use port {port} ({e.strerror or e}): is it open already? Another one: --port")
    where = ", ".join(f"{ip}:{port}" for ip in discovery.addresses()) or f"port {port}"
    print(f"Remote mode on {pc_name()} ({where})")
    print(f"Pairing key: {pairing.shown(server.pairer.key)}")
    names = [str(a.get("name") or k) for k, a in paired().items()]
    if names:
        print(f"Paired already, with no need of the key: {', '.join(names)}")
    print("In the app on the other PC: Settings, The game on another PC. Close this window to stop.")
    play.clean_left()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    preparation = Preparation(server.service, refresh)
    announcer, told = None, False
    try:
        while True:
            preparation.look()
            try:
                if announcer:
                    announcer.refresh()
                else:
                    announcer = discovery.Announcer(server.identity.id, pc_name(), paths.app_version(), port)
                told = False
            except Exception as e:  # noqa: BLE001 - no network yet, or it is changing: tried again, an install goes on
                if not told:
                    print(f"Not announced on the network for now ({e or type(e).__name__}): its address can be typed")
                told = True
            time.sleep(REFRESH_S)
    except KeyboardInterrupt:
        job = server.service.job
        if job and job.running:
            print("Stopping the install…")
            job.cancel()
            job.wait()
    finally:
        if announcer:
            announcer.close()
        server.shutdown()
        play.clean_left()
