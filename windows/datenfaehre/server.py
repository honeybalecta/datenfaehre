"""Lokaler Server (nur 127.0.0.1): liefert die Oberfläche aus und nimmt ihre Befehle entgegen."""
from __future__ import annotations

import http.server
import json
import secrets
import threading
import urllib.parse
from pathlib import Path
from typing import Optional

from . import system
from .modell import PROTOKOLLE
from .werk import Werk, fehlertext

TYPEN = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json; charset=utf-8"}
MAX_BEFEHL = 4 * 1024 * 1024


class Server:
    def __init__(self, werk: Werk, ui: Path, version: str):
        self.werk, self.ui, self.version = werk, ui.resolve(), version
        self.geheim = secrets.token_urlsafe(24)
        self.port = 0
        self._srv: Optional[http.server.ThreadingHTTPServer] = None

    @property
    def basis(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def starten(self, port: int = 0) -> int:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        srv.daemon_threads = True
        self._srv, self.port = srv, srv.server_address[1]
        threading.Thread(target=srv.serve_forever, name="oberflaeche", daemon=True).start()
        return self.port

    def stoppen(self) -> None:
        if self._srv:
            self._srv.shutdown()

    def start_daten(self) -> dict:
        return {"version": self.version, "windows": system.WIN, "orte": [{"titel": t, "pfad": p} for t, p in system.orte()],
                "protokolle": [{"id": k, "titel": v[0], "port": v[1]} for k, v in PROTOKOLLE.items()]}

    def _handler(self):
        server = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _senden(self, code: int, daten: bytes, art: str = "text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", art)
                self.send_header("Content-Length", str(len(daten)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(daten)

            def _json(self, code: int, obj):
                self._senden(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

            def _erlaubt(self, api: bool) -> bool:
                # Schutz vor fremden Seiten: nur Aufrufe an 127.0.0.1 mit unserem Port, Befehle nur mit dem Geheimnis
                host = (self.headers.get("Host") or "").lower()
                if host not in (f"127.0.0.1:{server.port}", f"localhost:{server.port}"):
                    return False
                return not api or secrets.compare_digest(self.headers.get("X-Datenfaehre") or "", server.geheim)

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                pfad = url.path
                if pfad.startswith("/api/"):
                    if not self._erlaubt(True):
                        return self._json(403, {"fehler": "Nicht erlaubt"})
                    if pfad == "/api/zustand":
                        q = urllib.parse.parse_qs(url.query)
                        bekannt = {k: int(v[0]) for k, v in q.items() if v and v[0].lstrip("-").isdigit()}
                        return self._json(200, server.werk.zustand(bekannt))
                    if pfad == "/api/start":
                        return self._json(200, server.start_daten())
                    return self._json(404, {"fehler": "Unbekannt"})
                if not self._erlaubt(False):
                    return self._senden(403, b"Nicht erlaubt")
                rel = "index.html" if pfad in ("/", "") else urllib.parse.unquote(pfad.lstrip("/"))
                try:
                    ziel = (server.ui / rel).resolve()
                except (OSError, ValueError):
                    return self._senden(404, b"Nicht gefunden")
                if server.ui not in ziel.parents or not ziel.is_file():
                    return self._senden(404, b"Nicht gefunden")
                daten = ziel.read_bytes()
                if ziel.name == "index.html":
                    daten = daten.replace(b"/*START*/", ("window.__DF=" + json.dumps({"geheim": server.geheim}) + ";").encode("utf-8"))
                self._senden(200, daten, TYPEN.get(ziel.suffix.lower(), "application/octet-stream"))

            def do_POST(self):
                if self.path != "/api/befehl" or not self._erlaubt(True):
                    return self._json(403, {"fehler": "Nicht erlaubt"})
                try:
                    laenge = int(self.headers.get("Content-Length") or 0)
                    if not 0 < laenge <= MAX_BEFEHL:
                        raise ValueError("Befehl fehlt oder ist zu groß")
                    d = json.loads(self.rfile.read(laenge).decode("utf-8"))
                    if not isinstance(d, dict):
                        raise ValueError("Befehl ist ungültig")
                    server.werk.befehl(d)
                except Exception as e:  # noqa: BLE001
                    return self._json(400, {"fehler": fehlertext(e)})
                self._json(200, {"ok": True})

        return H
