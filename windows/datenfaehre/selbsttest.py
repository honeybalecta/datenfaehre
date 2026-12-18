"""Selbsttest des gebauten Programms: Datenfaehre.exe --selbsttest bericht.json (Rückgabewert 0 = alles in Ordnung)."""
from __future__ import annotations

import json
import os
import tempfile
import traceback
import urllib.request
from pathlib import Path

from . import system


def ausfuehren(bericht: Path, ui: Path, version: str) -> int:
    ergebnis: dict = {"version": version, "schritte": []}

    def schritt(name: str, fn) -> None:
        try:
            ergebnis["schritte"].append({"name": name, "ok": True, "wert": fn()})
        except Exception as e:  # noqa: BLE001
            ergebnis["schritte"].append({"name": name, "ok": False, "fehler": f"{type(e).__name__}: {e}",
                                         "spur": traceback.format_exc()[-1200:]})

    def bibliotheken():
        import cryptography
        import paramiko
        import webview  # noqa: F401
        return f"paramiko {paramiko.__version__}, cryptography {cryptography.__version__}"

    def passwort():
        geheim = system.verschluesseln("Prüfwort äöü")
        assert system.entschluesseln(geheim) == "Prüfwort äöü"
        assert not system.WIN or geheim.startswith("dpapi:")
        return geheim[:6]

    def oberflaeche():
        for name in ("index.html", "app.js", "app.css"):
            assert (ui / name).is_file(), f"{name} fehlt"
        return sorted(p.name for p in ui.iterdir())

    def papierkorb():
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "selbsttest.txt"
            datei.write_text("x", encoding="utf-8")
            system.papierkorb(str(datei))
            assert not datei.exists()
        return "ok"

    def server():
        from .server import Server
        from .werk import Werk
        with tempfile.TemporaryDirectory() as ordner:
            werk = Werk(Path(ordner))
            srv = Server(werk, ui, version)
            srv.starten()
            try:
                seite = urllib.request.urlopen(f"{srv.basis}/", timeout=10).read().decode("utf-8")
                assert srv.geheim in seite
                anfrage = urllib.request.Request(f"{srv.basis}/api/zustand", headers={"X-Datenfaehre": srv.geheim})
                z = json.loads(urllib.request.urlopen(anfrage, timeout=10).read().decode("utf-8"))
                assert "lokal" in z and z["lokal"]["pfad"]
                return {"lokal": z["lokal"]["pfad"], "eintraege": len(z["lokal"]["eintraege"]), "orte": len(srv.start_daten()["orte"])}
            finally:
                srv.stoppen()

    schritt("Bibliotheken", bibliotheken)
    schritt("Passwort verschlüsseln", passwort)
    schritt("Oberfläche vorhanden", oberflaeche)
    schritt("Papierkorb", papierkorb)
    schritt("Server und Zustand", server)
    ergebnis["ok"] = all(s["ok"] for s in ergebnis["schritte"])
    try:
        bericht.parent.mkdir(parents=True, exist_ok=True)
        bericht.write_text(json.dumps(ergebnis, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    return 0 if ergebnis["ok"] else 1
