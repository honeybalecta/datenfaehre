"""Zustand und Abläufe: Verbindung, beide Dateiansichten, Warteschlange, Profile und Einstellungen."""
from __future__ import annotations

import ftplib
import json
import os
import queue
import socket
import ssl
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Optional

from . import system
from .modell import PROTOKOLLE, Eintrag, Pfad, Serverprofil, groesse_text, schnellprofil
from .verbindung import KeinTls, UnbekannterSchluessel, neue_verbindung

VORHANDEN = ("ueberschreiben", "ueberspringen", "fortsetzen")
STANDARD = {
    "vorhanden": "ueberschreiben", "versteckt": False, "schnellSpeichern": True,
    "zeigeSchnell": True, "zeigeLog": True, "zeigeSchlange": True,
    "lokalPfad": "", "fingerabdruecke": {}, "layout": {},
}


class Abgebrochen(Exception):
    pass


class Auftrag:
    __slots__ = ("id", "profil", "richtung", "lokal", "fern", "ordner", "groesse", "uebertragen", "status", "fehler")

    def __init__(self, id_: int, profil: Serverprofil, richtung: str, lokal: str, fern: str, ordner: bool, groesse: int):
        self.id, self.profil, self.richtung, self.lokal, self.fern = id_, profil, richtung, lokal, fern
        self.ordner, self.groesse, self.uebertragen, self.status, self.fehler = ordner, groesse, 0, "wartet", ""

    def als_dict(self) -> dict:
        return {"id": self.id, "richtung": self.richtung, "lokal": self.lokal, "fern": self.fern, "ordner": self.ordner,
                "groesse": self.groesse, "uebertragen": self.uebertragen, "status": self.status, "fehler": self.fehler}


def fehlertext(e: BaseException) -> str:
    if isinstance(e, socket.gaierror):
        return "Server wurde nicht gefunden"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "Zeitüberschreitung der Verbindung"
    if isinstance(e, ConnectionRefusedError):
        return "Verbindung abgelehnt oder Server nicht erreichbar"
    if isinstance(e, EOFError):
        return "Der Server hat die Verbindung geschlossen"
    if isinstance(e, ssl.SSLError):
        return f"TLS-Fehler: {getattr(e, 'reason', None) or e}"
    if isinstance(e, OSError) and e.strerror:
        return e.strerror
    return str(e).strip() or type(e).__name__


def _lesen(datei: Path, ersatz):
    try:
        return json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ersatz


def _schreiben(datei: Path, daten) -> None:
    neu = datei.with_suffix(datei.suffix + ".neu")
    neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(neu, datei)


class Werk:
    def __init__(self, ordner: Path):
        self.ordner = ordner
        self.sperre = threading.RLock()
        self._log: list[tuple[int, str, str]] = []
        self._log_nr = 0

        self.einst = dict(STANDARD)
        gespeichert = _lesen(ordner / "einstellungen.json", {})
        if isinstance(gespeichert, dict):
            self.einst.update({k: v for k, v in gespeichert.items() if k in STANDARD and isinstance(v, type(STANDARD[k]))})
        self.profile: list[Serverprofil] = self._profile_laden()
        self.profile_rev = 1

        self.aktiv: Optional[Serverprofil] = None
        self.letztes: Optional[Serverprofil] = None
        self.verbunden = False
        self.laufend = 0
        self.lokal_pfad = ""
        self.lokal: list[Eintrag] = []
        self.lokal_rev = 0
        self.fern_pfad = ""
        self.fern: list[Eintrag] = []
        self.fern_rev = 1
        self.fern_verlauf: list[str] = []

        self.schlange: list[Auftrag] = []
        self.schlange_rev = 1
        self._naechste_id = 1
        self.arbeitet = False
        self.tempo = 0
        self.frage: Optional[dict] = None
        self._wartend: Optional[Serverprofil] = None
        self._wartend_speichern = False
        self._wartend_abdruck = ""

        self._verbindung = None
        self._transfer = None
        self._abbruch = False
        self._arbeiter: Optional[threading.Thread] = None
        self._aufgaben: "queue.Queue[tuple[Callable, bool]]" = queue.Queue()
        threading.Thread(target=self._fern_schleife, name="server", daemon=True).start()

        start = self.einst["lokalPfad"]
        self._lokal_laden(start if start and os.path.isdir(start) else system.start_ordner())

    # ------------------------------------------------------------------ Protokoll, Einstellungen, Profile

    def meldung(self, art: str, text: str) -> None:
        with self.sperre:
            self._log_nr += 1
            self._log.append((self._log_nr, art, text))
            if len(self._log) > 1500:
                del self._log[:300]

    def _einst_speichern(self) -> None:
        try:
            _schreiben(self.ordner / "einstellungen.json", self.einst)
        except OSError:
            pass

    def einstellung(self, name: str, wert) -> None:
        erlaubt = {"vorhanden": lambda w: w in VORHANDEN, "layout": lambda w: isinstance(w, dict)}
        for schalter in ("versteckt", "schnellSpeichern", "zeigeSchnell", "zeigeLog", "zeigeSchlange"):
            erlaubt[schalter] = lambda w: isinstance(w, bool)
        if name not in erlaubt or not erlaubt[name](wert):
            raise ValueError("Unbekannte Einstellung")
        with self.sperre:
            self.einst[name] = wert
            self._einst_speichern()
        if name == "versteckt":
            self._lokal_laden(self.lokal_pfad)

    def _profile_laden(self) -> list[Serverprofil]:
        liste = []
        for d in _lesen(self.ordner / "profile.json", []) or []:
            try:
                p = Serverprofil(**{k: d[k] for k in Serverprofil.__dataclass_fields__ if k in d})
                if p.protokoll not in PROTOKOLLE or not p.id:
                    continue
                p.passwort = system.entschluesseln(p.passwort)
                liste.append(p)
            except (TypeError, ValueError):
                continue
        return liste

    def _profile_schreiben(self) -> None:
        daten = []
        for p in self.profile:
            d = asdict(p)
            d["passwort"] = system.verschluesseln(p.passwort)
            daten.append(d)
        try:
            _schreiben(self.ordner / "profile.json", daten)
        except OSError as e:
            self.meldung("fehler", f"Serverliste lässt sich nicht speichern: {fehlertext(e)}")
        self.profile_rev += 1

    def profile_speichern(self, liste: list[dict]) -> None:
        """Übernimmt die Liste aus dem Servermanager. passwort = None lässt das gespeicherte Passwort stehen."""
        with self.sperre:
            alt = {p.id: p for p in self.profile}
            neu = []
            for d in liste:
                protokoll = d.get("protokoll")
                if protokoll not in PROTOKOLLE:
                    continue
                vorher = alt.get(str(d.get("id") or ""))
                p = Serverprofil(
                    id=str(d.get("id") or uuid.uuid4()), name=str(d.get("name") or "").strip(), protokoll=protokoll,
                    host=str(d.get("host") or "").strip(), port=int(d.get("port") or 0), benutzer=str(d.get("benutzer") or ""),
                    passwort=(vorher.passwort if vorher else "") if d.get("passwort") is None else str(d["passwort"]),
                    passiv=bool(d.get("passiv", True)), startverzeichnis=str(d.get("startverzeichnis") or "").strip(),
                    lokalverzeichnis=str(d.get("lokalverzeichnis") or "").strip())
                if vorher and (vorher.host, vorher.port_oder_standard, vorher.protokoll) == (p.host, p.port_oder_standard, p.protokoll):
                    p.fingerabdruck = vorher.fingerabdruck
                neu.append(p)
            self.profile = neu
            self._profile_schreiben()

    def _profil_merken(self, p: Serverprofil) -> Serverprofil:
        """Legt die Zugangsdaten einer Schnellverbindung als Eintrag an oder frischt den passenden Eintrag auf."""
        with self.sperre:
            alt = self._passend(p)
            if alt is not None:
                if (alt.passwort, alt.fingerabdruck) != (p.passwort, p.fingerabdruck):
                    alt.passwort, alt.fingerabdruck = p.passwort, p.fingerabdruck
                    self._profile_schreiben()
                    self.meldung("status", f"Gespeicherte Zugangsdaten für „{alt.name}“ aktualisiert")
                return alt
            name = p.host if all(x.name != p.host for x in self.profile) else f"{p.benutzer or 'anonym'}@{p.host}"
            neu = p.kopie(id=str(uuid.uuid4()), name=name)
            self.profile.append(neu)
            self._profile_schreiben()
            self.meldung("status", f"Zugangsdaten als „{name}“ im Servermanager gespeichert")
            return neu

    def _passend(self, p: Serverprofil) -> Optional[Serverprofil]:
        for x in self.profile:
            if (x.host.lower(), x.port_oder_standard, x.benutzer, x.protokoll) == (p.host.lower(), p.port_oder_standard, p.benutzer, p.protokoll):
                return x
        return None

    # ------------------------------------------------------------------ Verbindung zum Server

    def _fern(self, fn: Callable, pruefen: bool = True) -> None:
        self._aufgaben.put((fn, pruefen))

    def _fern_schleife(self) -> None:
        """Alle Befehle an den Server laufen nacheinander über diesen einen Faden."""
        while True:
            fn, pruefen = self._aufgaben.get()
            with self.sperre:
                self.laufend += 1
            try:
                if not pruefen:
                    fn()
                    continue
                v = self._verbindung
                if v is None:
                    self.meldung("fehler", "Nicht mit einem Server verbunden")
                    continue
                if not v.lebt():
                    self.meldung("status", "Verbindung zum Server getrennt – verbinde neu…")
                    v.hart_trennen()
                    v.verbinden()
                fn(v)
            except Exception as e:  # noqa: BLE001
                self.meldung("fehler", fehlertext(e))
            finally:
                with self.sperre:
                    self.laufend -= 1

    def _schluessel_name(self, p: Serverprofil) -> str:
        return f"{p.host.lower()}:{p.port_oder_standard}"

    def verbinden(self, roh: Serverprofil, speichern: bool = False) -> None:
        if not roh.host.strip():
            self.meldung("fehler", "Kein Server angegeben")
            return

        def aufgabe():
            profil = roh if roh.fingerabdruck else roh.kopie(
                fingerabdruck=self.einst["fingerabdruecke"].get(self._schluessel_name(roh), ""))
            self._trennen_jetzt()
            with self.sperre:
                self.frage = None
            self.meldung("status", f"Verbinde mit {profil.host}:{profil.port_oder_standard}…")
            v = neue_verbindung(profil, True, self.meldung)
            try:
                start = v.verbinden()
            except UnbekannterSchluessel as e:
                hinweis = (f"ACHTUNG: {e.art} des Servers hat sich seit der letzten Verbindung geändert. Das kann auf einen Angriff hindeuten."
                           if e.geaendert else f"{e.art} dieses Servers ist unbekannt. Bitte prüfen, ob es der richtige Server ist.")
                with self.sperre:
                    self._wartend, self._wartend_speichern = profil, speichern
                    self._wartend_abdruck = e.fingerabdruck
                    self.frage = {
                        "art": "schluessel", "ja": "Vertrauen",
                        "titel": "Unbekanntes Zertifikat" if e.art == "Zertifikat" else "Unbekannter Serverschlüssel",
                        "text": f"{hinweis}\n\n{e.details}\n\nFingerabdruck:\n{e.fingerabdruck}\n\n"
                                "Diesem Server vertrauen und die Verbindung herstellen?"}
                return
            except KeinTls as e:
                self.meldung("fehler", str(e))
                with self.sperre:
                    self._wartend, self._wartend_speichern = profil, speichern
                    self.frage = {
                        "art": "klartext", "ja": "Unverschlüsselt verbinden", "titel": "Unsichere FTP-Verbindung",
                        "text": "Dieser Server unterstützt kein FTP über TLS.\n\nBei einer unverschlüsselten Verbindung werden "
                                "Passwort und Dateien im Klartext übertragen und lassen sich mitlesen.\n\n"
                                "Trotzdem unverschlüsselt verbinden?"}
                return
            except Exception as e:  # noqa: BLE001
                self.meldung("fehler", fehlertext(e))
                self.meldung("fehler", "Herstellen der Verbindung zum Server fehlgeschlagen")
                return
            self.meldung("status", "Angemeldet")
            gemerkt = self._profil_merken(profil) if speichern and not profil.id else profil
            with self.sperre:
                self._verbindung, self.aktiv, self.letztes, self.verbunden = v, gemerkt, gemerkt, True
                self.fern_verlauf = []
            if gemerkt.lokalverzeichnis:
                self._lokal_laden(gemerkt.lokalverzeichnis)
            self._fern_laden(v, gemerkt.startverzeichnis or start)

        self._fern(aufgabe, pruefen=False)

    def verbinden_schnell(self, host: str, benutzer: str, passwort: str, port: str) -> None:
        p = schnellprofil(host, benutzer, passwort, port)
        if p is None:
            self.meldung("fehler", "Serveradresse fehlt oder ist ungültig (erlaubt: host, sftp://, ftp://, ftps://, ftpes://)")
            return
        with self.sperre:
            bekannt = self._passend(p)
        if bekannt is not None and not passwort:
            self.verbinden(bekannt)   # gespeicherter Server, Passwortfeld leer gelassen
        else:
            self.verbinden(p, bool(self.einst["schnellSpeichern"]))

    def verbinden_profil(self, id_: str) -> None:
        with self.sperre:
            p = next((x for x in self.profile if x.id == id_), None)
        if p is None:
            self.meldung("fehler", "Diesen Server gibt es nicht mehr")
        else:
            self.verbinden(p)

    def frage_antwort(self, ja: bool) -> None:
        with self.sperre:
            frage, p, speichern = self.frage, self._wartend, self._wartend_speichern
            self.frage, self._wartend = None, None
        if frage is None or p is None:
            return
        if not ja:
            self.meldung("fehler", "Verbindung abgebrochen" if frage["art"] == "schluessel"
                         else "Herstellen der Verbindung zum Server fehlgeschlagen")
            return
        if frage["art"] == "klartext":
            self.verbinden(p.kopie(protokoll="FTP", fingerabdruck=""), speichern)
            return
        abdruck = self._wartend_abdruck
        with self.sperre:
            self.einst["fingerabdruecke"][self._schluessel_name(p)] = abdruck
            self._einst_speichern()
            if p.id:
                for x in self.profile:
                    if x.id == p.id:
                        x.fingerabdruck = abdruck
                        self._profile_schreiben()
        self.verbinden(p.kopie(fingerabdruck=abdruck), speichern)

    def _trennen_jetzt(self) -> bool:
        with self.sperre:
            v, self._verbindung = self._verbindung, None
            war = self.verbunden
            self.verbunden, self.aktiv = False, None
            self.fern, self.fern_pfad = [], ""
            self.fern_rev += 1
        if v is not None:
            try:
                v.trennen()
            except Exception:  # noqa: BLE001
                pass
        return war

    def trennen(self) -> None:
        def aufgabe():
            if self._trennen_jetzt():
                self.meldung("status", "Verbindung zum Server getrennt")
        self._fern(aufgabe, pruefen=False)

    def neu_verbinden(self) -> None:
        p = self.letztes
        if p is not None:
            self.verbinden(p)

    # ------------------------------------------------------------------ Server-Ansicht

    def _fern_laden(self, v, pfad: str) -> None:
        liste = v.liste(pfad)
        with self.sperre:
            self.fern_pfad, self.fern = pfad, liste
            self.fern_rev += 1
            if pfad in self.fern_verlauf:
                self.fern_verlauf.remove(pfad)
            self.fern_verlauf.insert(0, pfad)
            del self.fern_verlauf[12:]
        self.meldung("status", f"Anzeigen des Verzeichnisinhalts für „{pfad}“ abgeschlossen")

    def fern_oeffnen(self, pfad: str) -> None:
        ziel = (pfad or "").strip() or "/"
        self._fern(lambda v: self._fern_laden(v, ziel))

    def fern_kind(self, name: str) -> None:
        self.fern_oeffnen(Pfad.verbinde(self.fern_pfad, name))

    def fern_eltern(self) -> None:
        self.fern_oeffnen(Pfad.eltern(self.fern_pfad))

    def fern_aktualisieren(self) -> None:
        if self.verbunden and self.fern_pfad:
            self.fern_oeffnen(self.fern_pfad)

    def fern_ordner(self, name: str) -> None:
        basis = self.fern_pfad

        def aufgabe(v):
            v.ordner_anlegen(Pfad.verbinde(basis, name))
            self._fern_laden(v, basis)
        self._fern(aufgabe)

    def fern_umbenennen(self, name: str, neu: str) -> None:
        basis = self.fern_pfad

        def aufgabe(v):
            v.umbenennen(Pfad.verbinde(basis, name), Pfad.verbinde(basis, neu))
            self._fern_laden(v, basis)
        self._fern(aufgabe)

    def fern_loeschen(self, namen: list[str]) -> None:
        basis = self.fern_pfad
        with self.sperre:
            ziele = [(e.name, e.ordner) for e in self.fern if e.name in set(namen)]

        def aufgabe(v):
            try:
                for name, ordner in ziele:
                    self.meldung("status", f"Lösche „{Pfad.verbinde(basis, name)}“")
                    v.loeschen(Pfad.verbinde(basis, name), ordner)
            finally:
                self._fern_laden(v, basis)
        self._fern(aufgabe)

    # ------------------------------------------------------------------ Lokale Ansicht

    def _lokal_laden(self, pfad: str) -> bool:
        pfad = (pfad or "").strip()
        liste: list[Eintrag] = []
        if not pfad and system.WIN:
            liste = [Eintrag(lw, True, 0, 0) for lw in system.laufwerke()]
        else:
            pfad = os.path.normpath(pfad or system.start_ordner())
            alles = bool(self.einst["versteckt"])
            try:
                with os.scandir(pfad) as inhalt:
                    for e in inhalt:
                        if not alles and system.versteckt(e):
                            continue
                        try:
                            ordner = e.is_dir()
                            st = e.stat()
                            liste.append(Eintrag(e.name, ordner, 0 if ordner else st.st_size, int(st.st_mtime * 1000)))
                        except OSError:
                            liste.append(Eintrag(e.name, False, 0, 0))
            except OSError as e:
                self.meldung("fehler", f"Lokales Verzeichnis „{pfad}“ lässt sich nicht lesen: {fehlertext(e)}")
                return False
        with self.sperre:
            self.lokal_pfad, self.lokal = pfad, liste
            self.lokal_rev += 1
            if pfad and self.einst["lokalPfad"] != pfad:
                self.einst["lokalPfad"] = pfad
                self._einst_speichern()
        return True

    def lokal_oeffnen(self, pfad: str) -> None:
        self._lokal_laden(pfad)

    def lokal_kind(self, name: str) -> None:
        self._lokal_laden(os.path.join(self.lokal_pfad, name) if self.lokal_pfad else name)

    def lokal_eltern(self) -> None:
        self._lokal_laden(system.eltern(self.lokal_pfad))

    def lokal_aktualisieren(self) -> None:
        self._lokal_laden(self.lokal_pfad)

    def _lokal_aufgabe(self, fn: Callable) -> None:
        def lauf():
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.meldung("fehler", fehlertext(e))
            self.lokal_aktualisieren()
        threading.Thread(target=lauf, name="lokal", daemon=True).start()

    def _lokal_ziel(self, name: str) -> str:
        if not self.lokal_pfad:
            raise OSError("Bitte zuerst ein Laufwerk öffnen")
        if not name or name in (".", "..") or any(z in name for z in '/\\:*?"<>|'):
            raise OSError(f"„{name}“ ist kein gültiger Name")
        return os.path.join(self.lokal_pfad, name)

    def lokal_ordner(self, name: str) -> None:
        self._lokal_aufgabe(lambda: os.makedirs(self._lokal_ziel(name), exist_ok=True))

    def lokal_umbenennen(self, name: str, neu: str) -> None:
        def lauf():
            von, nach = os.path.join(self.lokal_pfad, name), self._lokal_ziel(neu)
            if os.path.exists(nach):
                raise OSError(f"„{neu}“ gibt es bereits")
            os.rename(von, nach)
        self._lokal_aufgabe(lauf)

    def lokal_loeschen(self, namen: list[str]) -> None:
        basis = self.lokal_pfad
        with self.sperre:
            ziele = [os.path.join(basis, e.name) for e in self.lokal if e.name in set(namen)] if basis else []

        def lauf():
            for ziel in ziele:
                system.papierkorb(ziel)
        self._lokal_aufgabe(lauf)

    # ------------------------------------------------------------------ Warteschlange

    def _auftrag(self, profil, richtung, lokal, fern, ordner, groesse) -> Auftrag:
        a = Auftrag(self._naechste_id, profil, richtung, lokal, fern, ordner, -1 if ordner else groesse)
        self._naechste_id += 1
        return a

    def einreihen(self, richtung: str, namen: list[str], sofort: bool) -> None:
        with self.sperre:
            p = self.aktiv
            if p is None or not self.verbunden:
                self.meldung("fehler", "Nicht mit einem Server verbunden")
                return
            if not self.lokal_pfad:
                self.meldung("fehler", "Bitte auf der lokalen Seite zuerst ein Laufwerk und einen Ordner öffnen")
                return
            quelle = self.lokal if richtung == "hoch" else self.fern
            gewaehlt = set(namen)
            for e in quelle:
                if e.name in gewaehlt and e.name not in (".", "..") and not any(z in e.name for z in "/\\"):
                    self.schlange.append(self._auftrag(p, richtung, os.path.join(self.lokal_pfad, e.name),
                                                       Pfad.verbinde(self.fern_pfad, e.name), e.ordner, e.groesse))
            self.schlange_rev += 1
        if sofort:
            self.schlange_starten()

    def schlange_entfernen(self, welche: list[str]) -> None:
        with self.sperre:
            self.schlange = [a for a in self.schlange if a.status == "laeuft" or a.status not in welche]
            self.schlange_rev += 1

    def erneut_versuchen(self) -> None:
        with self.sperre:
            for a in self.schlange:
                if a.status == "fehler":
                    a.status, a.fehler, a.uebertragen = "wartet", "", 0
            self.schlange_rev += 1
        self.schlange_starten()

    def abbrechen(self) -> None:
        with self.sperre:
            if not self.arbeitet:
                return
            self._abbruch = True
            t = self._transfer
        if t is not None:
            threading.Thread(target=t.hart_trennen, daemon=True).start()
        self.meldung("status", "Übertragung angehalten")

    def schlange_starten(self) -> None:
        with self.sperre:
            if self.arbeitet or not any(a.status == "wartet" for a in self.schlange):
                return
            self.arbeitet, self._abbruch = True, False
            self._arbeiter = threading.Thread(target=self._schlange_lauf, name="uebertragung", daemon=True)
            self._arbeiter.start()

    def _setze(self, a: Auftrag, status: str, fehler: str = "") -> None:
        with self.sperre:
            a.status, a.fehler = status, fehler
            self.schlange_rev += 1

    def _schlange_lauf(self) -> None:
        system.wach(True)
        profil = None
        try:
            while not self._abbruch:
                with self.sperre:
                    a = next((x for x in self.schlange if x.status == "wartet"), None)
                if a is None:
                    break
                self._setze(a, "laeuft")
                try:
                    leitung = self._transfer
                    if leitung is None or profil is not a.profil:
                        if leitung is not None:
                            leitung.trennen()
                        self._transfer = None
                        leitung = neue_verbindung(a.profil, False, self.meldung)
                        leitung.verbinden()
                        self._transfer, profil = leitung, a.profil
                    kinder = self._bearbeite(leitung, a)
                    with self.sperre:
                        if kinder and a in self.schlange:
                            i = self.schlange.index(a) + 1
                            self.schlange[i:i] = kinder
                        if a.status == "laeuft":
                            a.status = "fertig"
                        self.schlange_rev += 1
                except Exception as e:  # noqa: BLE001
                    alt, self._transfer, profil = self._transfer, None, None
                    if alt is not None:
                        alt.hart_trennen()
                    if self._abbruch or isinstance(e, Abgebrochen):
                        self._setze(a, "wartet")
                        break
                    self._setze(a, "fehler", fehlertext(e))
                    self.meldung("fehler", f"{Pfad.name(a.fern)}: {a.fehler}")
            if not self._abbruch:
                fehl = sum(1 for a in self.schlange if a.status == "fehler")
                if fehl:
                    self.meldung("fehler", f"Warteschlange abgearbeitet – {fehl} Übertragung(en) fehlgeschlagen")
                else:
                    self.meldung("status", "Warteschlange abgearbeitet")
        finally:
            alt, self._transfer = self._transfer, None
            if alt is not None:
                try:
                    alt.trennen()
                except Exception:  # noqa: BLE001
                    pass
            self.lokal_aktualisieren()   # erst die lokale Liste, dann „fertig“ melden – sonst fehlt Heruntergeladenes kurz in der Ansicht
            with self.sperre:
                self.arbeitet, self.tempo = False, 0
                self.schlange_rev += 1
            system.wach(False)
            self.fern_aktualisieren()

    def _zaehler(self, a: Auftrag, start: int) -> Callable[[int], None]:
        a.uebertragen = start
        merker = {"zeit": time.monotonic(), "menge": 0}

        def melde(n: int) -> None:
            if self._abbruch:
                raise Abgebrochen()
            a.uebertragen += n
            merker["menge"] += n
            jetzt = time.monotonic()
            if jetzt - merker["zeit"] >= 0.4:
                self.tempo = int(merker["menge"] / (jetzt - merker["zeit"]))
                merker["zeit"], merker["menge"] = jetzt, 0
        return melde

    def _bearbeite(self, v, a: Auftrag) -> list[Auftrag]:
        """Überträgt eine Datei oder löst ein Verzeichnis in einzelne Aufträge auf (Rückgabe)."""
        beginn = time.monotonic()
        regel = self.einst["vorhanden"]
        ab = 0
        if a.richtung == "hoch":
            if os.path.isdir(a.lokal):
                v.ordner_anlegen(a.fern)
                kinder = []
                with os.scandir(a.lokal) as inhalt:
                    for e in sorted(inhalt, key=lambda x: x.name.lower()):
                        ordner = e.is_dir()
                        with self.sperre:
                            kinder.append(self._auftrag(a.profil, "hoch", e.path, Pfad.verbinde(a.fern, e.name),
                                                        ordner, 0 if ordner else e.stat().st_size))
                return kinder
            if not os.path.isfile(a.lokal):
                raise OSError("Lokale Datei nicht gefunden")
            gesamt = os.path.getsize(a.lokal)
            a.groesse = gesamt
            da = v.groesse(a.fern)
            if da >= 0:
                if regel == "ueberspringen" or (regel == "fortsetzen" and da == gesamt):
                    a.status = "uebersprungen"
                    return []
                if regel == "fortsetzen" and da < gesamt:
                    ab = da
            self.meldung("status", f"Starte Upload von {a.lokal}")
            with open(a.lokal, "rb") as datei:
                datei.seek(ab)
                v.hochladen(datei, a.fern, ab, self._zaehler(a, ab))
        else:
            if a.ordner:
                os.makedirs(a.lokal, exist_ok=True)
                with self.sperre:
                    return [self._auftrag(a.profil, "runter", os.path.join(a.lokal, e.name), Pfad.verbinde(a.fern, e.name),
                                          e.ordner, e.groesse)
                            for e in sorted(v.liste(a.fern), key=lambda x: x.name.lower())
                            if e.name not in (".", "..") and not any(z in e.name for z in "/\\")]
            os.makedirs(os.path.dirname(a.lokal), exist_ok=True)
            if os.path.exists(a.lokal):
                da = os.path.getsize(a.lokal)
                if regel == "ueberspringen" or (regel == "fortsetzen" and a.groesse >= 0 and da == a.groesse):
                    a.status = "uebersprungen"
                    return []
                if regel == "fortsetzen" and da < a.groesse:
                    ab = da
            self.meldung("status", f"Starte Download von {a.fern}")
            melde = self._zaehler(a, ab)
            with open(a.lokal, "ab" if ab else "wb") as datei:
                def schreiben(block: bytes) -> None:
                    datei.write(block)
                    melde(len(block))
                v.herunterladen(a.fern, ab, schreiben)
            a.groesse = os.path.getsize(a.lokal)
        a.uebertragen = a.groesse
        sekunden = max(1, round(time.monotonic() - beginn))
        self.meldung("status", f"Dateiübertragung erfolgreich, {groesse_text(a.groesse - ab)} in {sekunden} "
                               f"Sekunde{'' if sekunden == 1 else 'n'} übertragen")
        return []

    # ------------------------------------------------------------------ Schnittstelle zur Oberfläche

    def zustand(self, bekannt: dict) -> dict:
        """Momentaufnahme für die Oberfläche; Listen kommen nur mit, wenn sie sich geändert haben."""
        with self.sperre:
            aktiv = self.aktiv
            z = {
                "verbunden": self.verbunden, "aktiv": {"name": aktiv.name, "host": aktiv.host} if aktiv else None,
                "kannNeu": self.letztes is not None, "laufend": self.laufend > 0, "arbeitet": self.arbeitet,
                "tempo": self.tempo, "frage": self.frage,
                "einst": {k: v for k, v in self.einst.items() if k != "fingerabdruecke"},
                "lokalRev": self.lokal_rev, "fernRev": self.fern_rev, "schlangeRev": self.schlange_rev,
                "profileRev": self.profile_rev, "logNr": self._log_nr,
            }
            if bekannt.get("lokal") != self.lokal_rev:
                z["lokal"] = {"pfad": self.lokal_pfad, "wurzel": not self.lokal_pfad,
                              "eintraege": [e.als_dict() for e in self.lokal]}
            if bekannt.get("fern") != self.fern_rev:
                z["fern"] = {"pfad": self.fern_pfad, "wurzel": self.fern_pfad in ("", "/"),
                             "eintraege": [e.als_dict() for e in self.fern], "verlauf": list(self.fern_verlauf)}
            if bekannt.get("schlange") != self.schlange_rev:
                z["schlange"] = [a.als_dict() for a in self.schlange]
            else:
                z["laeuft"] = [{"id": a.id, "uebertragen": a.uebertragen, "groesse": a.groesse}
                               for a in self.schlange if a.status == "laeuft"]
            if bekannt.get("profile") != self.profile_rev:
                z["profile"] = [{k: v for k, v in asdict(p).items() if k not in ("passwort", "fingerabdruck")}
                                | {"hatPasswort": bool(p.passwort)} for p in self.profile]
            seit = int(bekannt.get("log") or 0)
            if seit < self._log_nr:
                z["log"] = [{"nr": nr, "art": art, "text": text} for nr, art, text in self._log if nr > seit]
            return z

    def befehl(self, d: dict) -> None:
        cmd = d.get("cmd")
        namen = [str(n) for n in d.get("namen") or []]
        if cmd == "verbinden_schnell":
            self.verbinden_schnell(str(d.get("host") or ""), str(d.get("benutzer") or ""), str(d.get("passwort") or ""), str(d.get("port") or ""))
        elif cmd == "verbinden_profil":
            self.verbinden_profil(str(d.get("id") or ""))
        elif cmd == "trennen":
            self.trennen()
        elif cmd == "neu_verbinden":
            self.neu_verbinden()
        elif cmd == "frage_antwort":
            self.frage_antwort(bool(d.get("ja")))
        elif cmd in ("lokal_oeffnen", "fern_oeffnen"):
            getattr(self, cmd)(str(d.get("pfad") or ""))
        elif cmd in ("lokal_kind", "fern_kind", "lokal_ordner", "fern_ordner"):
            getattr(self, cmd)(str(d.get("name") or ""))
        elif cmd in ("lokal_eltern", "fern_eltern", "lokal_aktualisieren", "fern_aktualisieren",
                     "schlange_starten", "abbrechen", "erneut_versuchen"):
            getattr(self, cmd)()
        elif cmd in ("lokal_umbenennen", "fern_umbenennen"):
            getattr(self, cmd)(str(d.get("name") or ""), str(d.get("neu") or ""))
        elif cmd in ("lokal_loeschen", "fern_loeschen"):
            getattr(self, cmd)(namen)
        elif cmd == "uebertragen":
            self.einreihen("hoch" if d.get("richtung") == "hoch" else "runter", namen, bool(d.get("sofort")))
        elif cmd == "schlange_entfernen":
            self.schlange_entfernen([str(s) for s in d.get("welche") or []])
        elif cmd == "profile_speichern":
            self.profile_speichern(list(d.get("profile") or []))
        elif cmd == "einstellung":
            self.einstellung(str(d.get("name") or ""), d.get("wert"))
        elif cmd == "log_leeren":
            with self.sperre:
                self._log.clear()
        else:
            raise ValueError(f"Unbekannter Befehl: {cmd}")
