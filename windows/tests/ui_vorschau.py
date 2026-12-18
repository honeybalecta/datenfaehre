"""Oberfläche im Browser gegen das echte Programm und den FTP-Testserver bedienen und fotografieren.
Aufruf:  python tests/ui_vorschau.py <zielordner>   (braucht playwright; kein Teil der automatischen Tests)"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from playwright.sync_api import sync_playwright  # noqa: E402

from datenfaehre.server import Server  # noqa: E402
from datenfaehre.werk import Werk  # noqa: E402
from ftpserver import FtpTestserver, zertifikat  # noqa: E402

ziel = Path(sys.argv[1] if len(sys.argv) > 1 else "vorschau")
ziel.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp())
fern, lokal, daten = tmp / "server", tmp / "Videos", tmp / "daten"
for p in (fern, lokal, daten):
    p.mkdir()
for name, groesse in (("Aufnahme 2026-12-17.mp4", 3_400_000), ("Intro.mov", 900_000), ("Notizen.txt", 2100), ("Thumbnail.png", 310_000)):
    (lokal / name).write_bytes(os.urandom(groesse))
(lokal / "B-Roll").mkdir()
(lokal / "B-Roll" / "Folie 1.png").write_bytes(os.urandom(50_000))
for name in ("httpdocs", "logs", "sicherung"):
    (fern / name).mkdir()
(fern / "httpdocs" / "index.html").write_text("<h1>Hallo</h1>", encoding="utf-8")
(fern / "robots.txt").write_text("User-agent: *", encoding="utf-8")
(fern / "archiv.zip").write_bytes(os.urandom(1_200_000))

ftp = FtpTestserver(fern, tls="explizit", zert=zertifikat(tmp))
werk = Werk(daten)
werk.lokal_oeffnen(str(lokal))
srv = Server(werk, Path(__file__).resolve().parent.parent / "ui", "1.0.0")
srv.starten()
fehler = []

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    seite = browser.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=1)
    seite.on("console", lambda m: fehler.append(m.text) if m.type == "error" else None)
    seite.on("pageerror", lambda e: fehler.append(str(e)))
    seite.goto(srv.basis + "/")
    seite.wait_for_selector('.seite[data-seite="lokal"] .zeile')
    seite.screenshot(path=str(ziel / "1-start.png"))

    seite.fill("#s-host", f"127.0.0.1:{ftp.port}")
    seite.fill("#s-benutzer", "tester")
    seite.fill("#s-passwort", "geheim")
    seite.click("#schnell button[type=submit]")
    seite.wait_for_selector(".dialog")
    seite.screenshot(path=str(ziel / "2-zertifikat.png"))
    seite.click(".dialog .knopf:has-text('Vertrauen')")
    seite.wait_for_selector('.seite[data-seite="fern"] .zeile.datei')
    seite.screenshot(path=str(ziel / "3-verbunden.png"))

    # Doppelklick lädt hoch, Mehrfachauswahl + Kontextmenü lädt herunter
    seite.dblclick('.seite[data-seite="lokal"] .zeile:has-text("Intro.mov")')
    seite.click('.seite[data-seite="fern"] .zeile:has-text("archiv.zip")')
    seite.click('.seite[data-seite="fern"] .zeile:has-text("httpdocs")', modifiers=["Control"])
    seite.click('.seite[data-seite="fern"] .zeile:has-text("archiv.zip")', button="right")
    seite.wait_for_selector(".menue")
    seite.screenshot(path=str(ziel / "4-kontextmenue.png"))
    seite.click(".menue button:has-text('Herunterladen')")
    seite.wait_for_function("document.querySelector('#reiter').textContent.includes('Erfolgreiche Übertragungen (4)')", timeout=20000)
    assert (fern / "Intro.mov").read_bytes() == (lokal / "Intro.mov").read_bytes()
    assert (lokal / "archiv.zip").read_bytes() == (fern / "archiv.zip").read_bytes()
    assert (lokal / "httpdocs" / "index.html").exists()
    seite.click("#reiter button:has-text('Erfolgreiche')")
    seite.wait_for_selector('.seite[data-seite="lokal"] .zeile:has-text("archiv.zip")')
    seite.screenshot(path=str(ziel / "5-uebertragen.png"))

    # Verzeichnis erstellen über das Kontextmenü, dann per Tastatur hinein und zurück
    seite.click('.seite[data-seite="fern"] .liste', button="right", position={"x": 300, "y": 200})
    seite.click(".menue button:has-text('Verzeichnis erstellen')")
    seite.fill(".dialog input", "Neue Lieferung")
    seite.keyboard.press("Enter")
    seite.wait_for_selector('.seite[data-seite="fern"] .zeile:has-text("Neue Lieferung")')
    assert (fern / "Neue Lieferung").is_dir()
    seite.dblclick('.seite[data-seite="fern"] .zeile:has-text("Neue Lieferung")')
    seite.wait_for_function("document.querySelector('#p-fern').value === '/Neue Lieferung'")
    seite.focus('.seite[data-seite="fern"] .liste')
    seite.keyboard.press("Backspace")
    seite.wait_for_function("document.querySelector('#p-fern').value === '/'")

    # Ziehen vom lokalen Fenster in das Server-Fenster
    seite.drag_and_drop('.seite[data-seite="lokal"] .zeile:has-text("Notizen.txt")', '.seite[data-seite="fern"] .liste')
    seite.wait_for_function("document.querySelector('#reiter').textContent.includes('Erfolgreiche Übertragungen (5)')", timeout=20000)
    assert (fern / "Notizen.txt").exists()

    # Menüleiste, Servermanager, Einstellungen
    seite.click("#menueleiste button:has-text('Ansicht')")
    seite.screenshot(path=str(ziel / "6-menue.png"))
    seite.keyboard.press("Escape")
    seite.click("#werkzeuge button[title^='Servermanager']")
    seite.wait_for_selector(".manager")
    assert seite.locator(".manager .eintraege div").count() == 1, "Schnellverbindung hat keinen Eintrag gespeichert"
    seite.screenshot(path=str(ziel / "7-servermanager.png"))
    seite.click(".dialog .knopf:has-text('Neuer Server')")
    seite.fill(".manager .formular input >> nth=0", "Zweiter")
    seite.click(".dialog .knopf:text-is('OK')")
    seite.wait_for_function("!document.querySelector('.dialog')")
    seite.wait_for_timeout(800)
    seite.click("#s-liste")
    seite.wait_for_selector(".menue")
    assert seite.locator(".menue button:has-text('Zweiter')").count() == 1
    seite.screenshot(path=str(ziel / "8-serverliste.png"))
    seite.keyboard.press("Escape")
    seite.click("#menueleiste button:has-text('Datei')")
    seite.click(".menue button:has-text('Einstellungen')")
    seite.wait_for_selector(".dialog")
    seite.screenshot(path=str(ziel / "9-einstellungen.png"))
    seite.click(".dialog .knopf:has-text('Abbrechen')")

    # Trennen und über die Liste neu verbinden (ohne Passwort, ohne Rückfrage)
    seite.click("#werkzeuge button[title^='Verbindung zum Server trennen']")
    seite.wait_for_selector('.seite[data-seite="fern"] .leer:has-text("Mit keinem Server verbunden")')
    seite.click("#s-liste")
    seite.click(".menue button >> nth=0")
    seite.wait_for_selector('.seite[data-seite="fern"] .zeile.datei')
    assert seite.locator(".dialog").count() == 0
    seite.set_viewport_size({"width": 900, "height": 600})
    time.sleep(0.4)
    seite.screenshot(path=str(ziel / "10-klein.png"))
    browser.close()

srv.stoppen()
ftp.stoppen()
print("Konsole:", fehler or "keine Fehler")
print("Protokollfehler:", [t for _, a, t in werk._log if a == "fehler"] or "keine")
