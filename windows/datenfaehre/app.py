"""
Datenfähre für Windows: Dateien per FTP, FTP über TLS und SFTP übertragen.
Start:  Datenfaehre.exe [--selbsttest bericht.json | --ohne-fenster [port]]
"""
from __future__ import annotations

import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import system

FROZEN = bool(getattr(sys, "frozen", False))
WURZEL = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent
UI = WURZEL / "ui"
TITEL = "Datenfähre"
log = logging.getLogger("datenfaehre")


def version() -> str:
    for datei in (WURZEL / "app-version.txt", WURZEL / "version.txt"):
        try:
            return datei.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return "0.0.0"


def protokoll_einrichten() -> None:
    try:
        h = RotatingFileHandler(system.daten_ordner() / "datenfaehre.log", maxBytes=400_000, backupCount=1, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(h)
        logging.getLogger().setLevel(logging.INFO)
        logging.getLogger("paramiko").setLevel(logging.WARNING)
    except OSError:
        pass


def fenster_einrichten(fenster) -> None:
    """Fenster mittig auf den Bildschirm setzen (Windows legt neue Fenster sonst versetzt ab)."""
    if not system.WIN:
        return
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        try:
            hwnd = int(fenster.native.Handle.ToInt64())
        except Exception:  # noqa: BLE001
            hwnd = u.FindWindowW(None, TITEL)
        if not hwnd:
            return

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
        a = mi.rcWork
        aw, ah = a.right - a.left, a.bottom - a.top
        w, h = min(r.right - r.left, int(aw * 0.96)), min(r.bottom - r.top, int(ah * 0.96))
        u.SetWindowPos(hwnd, 0, a.left + (aw - w) // 2, a.top + (ah - h) // 2, w, h, 0x0004 | 0x0010)
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--selbsttest"]:
        from .selbsttest import ausfuehren
        sys.exit(ausfuehren(Path(args[1] if len(args) > 1 else "selbsttest.json"), UI, version()))

    protokoll_einrichten()
    log.info("Start %s %s", version(), " ".join(args))
    from .server import Server
    from .werk import Werk
    werk = Werk(system.daten_ordner())
    server = Server(werk, UI, version())

    if args[:1] == ["--ohne-fenster"]:   # Oberfläche im Browser ansehen (Entwicklung und Tests)
        server.starten(int(args[1]) if len(args) > 1 else 0)
        print(f"{server.basis}/", flush=True)
        while True:
            time.sleep(3600)

    server.starten()
    system.setze_app_id()
    try:
        import webview
    except ImportError:
        system.meldung("Für das Programmfenster fehlt „pywebview“.")
        sys.exit(1)
    breite, hoehe = 1280, 860
    try:   # auf kleinen Bildschirmen nicht unter die Taskleiste ragen
        s = webview.screens[0]
        breite = max(900, min(breite, int(s.width) - 40))
        hoehe = max(600, min(hoehe, int(s.height) - 90))
    except Exception:  # noqa: BLE001
        pass
    fenster = webview.create_window(TITEL, f"{server.basis}/", width=breite, height=hoehe, min_size=(860, 560),
                                    background_color="#F0F0F0", text_select=True)
    fenster.events.shown += lambda: fenster_einrichten(fenster)
    try:
        webview.start(private_mode=False, storage_path=str(system.daten_ordner() / "webview"))
    finally:
        werk.abbrechen()
        werk.trennen()
        server.stoppen()
        log.info("Ende")


if __name__ == "__main__":
    main()
