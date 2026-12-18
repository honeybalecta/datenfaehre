"""Datentypen, Pfad- und Formatierungshilfen, Schnellverbindung."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Optional

# Kennung -> (Titel, Standardport)
PROTOKOLLE = {
    "FTP": ("FTP – unverschlüsselt", 21),
    "FTPS": ("FTP über TLS (explizit)", 21),
    "FTPS_IMPLIZIT": ("FTP über TLS (implizit)", 990),
    "SFTP": ("SFTP – SSH-Dateiübertragung", 22),
}


@dataclass
class Serverprofil:
    id: str = ""
    name: str = ""
    protokoll: str = "FTPS"
    host: str = ""
    port: int = 21
    benutzer: str = ""
    passwort: str = ""
    passiv: bool = True
    startverzeichnis: str = ""
    lokalverzeichnis: str = ""
    # Bestätigter Fingerabdruck von Zertifikat (FTPS) oder Serverschlüssel (SFTP)
    fingerabdruck: str = ""

    @property
    def port_oder_standard(self) -> int:
        return self.port if 1 <= int(self.port or 0) <= 65535 else PROTOKOLLE[self.protokoll][1]

    def kopie(self, **aenderungen) -> "Serverprofil":
        d = asdict(self)
        d.update(aenderungen)
        return Serverprofil(**d)


@dataclass
class Eintrag:
    name: str
    ordner: bool
    groesse: int
    geaendert: int  # Millisekunden seit 1970, 0 = unbekannt

    def als_dict(self) -> dict:
        return {"name": self.name, "ordner": self.ordner, "groesse": self.groesse, "geaendert": self.geaendert}


class Pfad:
    """Pfade auf dem Server (immer mit /)."""

    @staticmethod
    def verbinde(basis: str, name: str) -> str:
        return basis + name if basis.endswith("/") else f"{basis}/{name}"

    @staticmethod
    def eltern(pfad: str) -> str:
        s = pfad.rstrip("/")
        i = s.rfind("/")
        return "/" if i <= 0 else s[:i]

    @staticmethod
    def name(pfad: str) -> str:
        return pfad.rstrip("/").rsplit("/", 1)[-1]


def groesse_text(n: int) -> str:
    if n < 0:
        return ""
    if n < 1024:
        return f"{n} B"
    wert = n / 1024
    for einheit in ("KB", "MB", "GB", "TB"):
        if wert < 1024 or einheit == "TB":
            return (f"{wert:.1f}" if wert < 10 else f"{wert:.0f}").replace(".", ",") + f" {einheit}"
        wert /= 1024
    return ""


def schnellprofil(host_roh: str, benutzer: str, passwort: str, port_roh: str) -> Optional[Serverprofil]:
    """Schnellverbindung wie bei FileZilla: „sftp://host“, „ftp://host“ (unverschlüsselt), „ftps://host“
    (implizites TLS), „ftpes://host“ (explizites TLS). Ohne Angabe: Port 22 bedeutet SFTP, sonst FTP über TLS."""
    roh = (host_roh or "").strip()
    m = re.match(r"^([a-zA-Z]+)://(.*)$", roh)
    schema = m.group(1).lower() if m else None
    rest = (m.group(2) if m else roh).rstrip("/")
    port_im_host = None
    if rest.count(":") == 1 and rest.index(":") > 0:
        h, p = rest.split(":")
        if p.isdigit():
            rest, port_im_host = h, int(p)
    if not rest:
        return None
    port = int(port_roh) if str(port_roh or "").strip().isdigit() else port_im_host
    if schema is None:
        protokoll = "SFTP" if port == 22 else "FTPS"
    else:
        protokoll = {"sftp": "SFTP", "ftp": "FTP", "ftps": "FTPS_IMPLIZIT", "ftpes": "FTPS"}.get(schema)
        if protokoll is None:
            return None
    return Serverprofil(id="", name=rest, protokoll=protokoll, host=rest,
                        port=port or PROTOKOLLE[protokoll][1], benutzer=(benutzer or "").strip(), passwort=passwort or "")
