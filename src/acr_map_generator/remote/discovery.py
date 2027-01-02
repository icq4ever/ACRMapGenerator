"""Finding the PC with the game on the local network (mDNS, DNS-SD). What is announced is never trusted: any machine can
announce anything. It gives an address to try; the pairing, then the certificate, say who answers there."""

from __future__ import annotations

import re
import time

from . import PORT, PROTOCOL
from .identity import clean_name

SERVICE = "_acrmapgen._tcp.local."
ID = re.compile(r"[0-9a-f]{32}")


def addresses() -> list[str]:
    """This PC's IPv4 addresses on its networks."""
    import ifaddr

    found = [ip.ip for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4]
    return sorted({ip for ip in found if not ip.startswith(("127.", "169.254."))})


class Announcer:
    """Remote mode announced until close()."""

    def __init__(self, ident: str, name: str, version: str, port: int):
        from zeroconf import IPVersion, Zeroconf

        self._said = {"id": ident, "name": name, "version": version, "protocol": str(PROTOCOL)}
        self._port = port
        self._at = addresses()
        self._zc = Zeroconf(ip_version=IPVersion.V4Only)
        try:
            self._zc.register_service(self._info())
        except BaseException:
            self._zc.close()
            raise

    def _info(self):
        from zeroconf import ServiceInfo

        host = f"acrmg-{self._said['id'][:12]}"
        return ServiceInfo(
            SERVICE,
            f"{host}.{SERVICE}",
            port=self._port,
            properties=self._said,
            server=f"{host}.local.",
            parsed_addresses=self._at,
        )

    def refresh(self) -> None:
        """Announce the addresses again when they changed."""
        now = addresses()
        if now != self._at:
            before, self._at = self._at, now
            try:
                self._zc.update_interfaces()  # its sockets are those of the adapters it knows
                self._zc.update_service(self._info())
            except BaseException:
                self._at = before  # to announce again next time
                raise

    def close(self) -> None:
        self._zc.unregister_all_services()
        self._zc.close()


def find(seconds: float = 2.0, ident: str | None = None) -> list[dict]:
    """The PCs in remote mode that answer in this time: [{id, name, version, addresses, port}]. ident: stops as soon as
    this one does."""
    from zeroconf import IPVersion, ServiceBrowser, ServiceStateChange, Zeroconf

    names: list[str] = []

    def seen(zeroconf, service_type, name, state_change) -> None:
        if state_change is ServiceStateChange.Added:
            names.append(name)

    out: dict[str, dict] = {}
    asked = 0
    end = time.monotonic() + seconds
    with Zeroconf(ip_version=IPVersion.V4Only) as zc:
        browser = ServiceBrowser(zc, SERVICE, handlers=[seen])
        try:
            while time.monotonic() < end and not (ident and ident in out):
                if asked == len(names):
                    time.sleep(0.05)
                    continue
                info = zc.get_service_info(SERVICE, names[asked], timeout=1000)
                asked += 1
                if info and (pc := _read(info)):
                    out[pc["id"]] = pc
        finally:
            browser.cancel()
    return sorted(out.values(), key=lambda pc: pc["name"].lower())


def _read(info) -> dict | None:
    said = info.decoded_properties
    ident = said.get("id") or ""
    at = info.parsed_addresses()
    if not ID.fullmatch(ident) or not at:
        return None
    return {
        "id": ident,
        "name": clean_name(said.get("name") or "") or at[0],
        "version": clean_name(said.get("version") or ""),
        "addresses": at,
        "port": info.port or PORT,
    }
