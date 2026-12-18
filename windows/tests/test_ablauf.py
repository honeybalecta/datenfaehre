"""Ablauf-Tests gegen den eingebauten FTP-Testserver: verbinden, Listen, Übertragungen, Rückfragen, Profile."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from datenfaehre.werk import Werk  # noqa: E402
from ftpserver import FtpTestserver, zertifikat  # noqa: E402


def warte(bedingung, sekunden=20.0, was=""):
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        if bedingung():
            return
        time.sleep(0.03)
    raise AssertionError(f"Zeit abgelaufen: {was}")


class Ablauf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        basis = Path(self.tmp.name)
        self.fern, self.lokal, self.daten = basis / "server", basis / "lokal", basis / "daten"
        for p in (self.fern, self.lokal, self.daten):
            p.mkdir()
        (self.fern / "öffentlich").mkdir()
        (self.fern / "öffentlich" / "lies mich.txt").write_text("Hallo vom Server", encoding="utf-8")
        (self.fern / "groß.bin").write_bytes(os.urandom(300_000))
        (self.lokal / "video.bin").write_bytes(os.urandom(500_000))
        (self.lokal / "ordner" / "tief").mkdir(parents=True)
        (self.lokal / "ordner" / "a.txt").write_text("a", encoding="utf-8")
        (self.lokal / "ordner" / "tief" / "b.txt").write_text("bb", encoding="utf-8")
        self.zert = zertifikat(basis)
        self.server = None
        self.werk = Werk(self.daten)
        self.werk.lokal_oeffnen(str(self.lokal))

    def tearDown(self):
        self.werk.abbrechen()
        self.werk.trennen()
        time.sleep(0.2)
        if self.server:
            self.server.stoppen()
        self.tmp.cleanup()

    def fehler(self):
        return [t for _, art, t in self.werk._log if art == "fehler"]

    def verbinde(self, schema, **server):
        self.server = FtpTestserver(self.fern, zert=self.zert, **server)
        self.werk.verbinden_schnell(f"{schema}://127.0.0.1:{self.server.port}", "tester", "geheim", "")

    def fertig(self):
        warte(lambda: not self.werk.arbeitet and all(a.status != "wartet" for a in self.werk.schlange), 30, "Warteschlange")

    def test_ftp_klartext_alles(self):
        self.verbinde("ftp")
        warte(lambda: self.werk.verbunden and self.werk.fern_rev > 1 and self.werk.fern, was="verbunden")
        self.assertEqual(self.werk.fern_pfad, "/")
        namen = {e.name: e for e in self.werk.fern}
        self.assertEqual(set(namen), {"öffentlich", "groß.bin"})
        self.assertTrue(namen["öffentlich"].ordner)
        self.assertEqual(namen["groß.bin"].groesse, 300_000)
        self.assertGreater(namen["groß.bin"].geaendert, 0)

        # Datei und Ordner hochladen (Ordner wird in einzelne Aufträge aufgelöst)
        self.werk.einreihen("hoch", ["video.bin", "ordner"], True)
        self.fertig()
        self.assertEqual(self.fehler(), [])
        self.assertEqual((self.fern / "video.bin").read_bytes(), (self.lokal / "video.bin").read_bytes())
        self.assertEqual((self.fern / "ordner" / "tief" / "b.txt").read_text(), "bb")
        self.assertTrue(all(a.status == "fertig" for a in self.werk.schlange), [a.als_dict() for a in self.werk.schlange])

        # Herunterladen, auch ein Verzeichnis
        self.werk.einreihen("runter", ["groß.bin", "öffentlich"], True)
        self.fertig()
        self.assertEqual((self.lokal / "groß.bin").read_bytes(), (self.fern / "groß.bin").read_bytes())
        self.assertEqual((self.lokal / "öffentlich" / "lies mich.txt").read_text(encoding="utf-8"), "Hallo vom Server")
        warte(lambda: any(e.name == "groß.bin" for e in self.werk.lokal), was="lokale Liste aufgefrischt")

        # Überspringen
        self.werk.einstellung("vorhanden", "ueberspringen")
        self.werk.einreihen("hoch", ["video.bin"], True)
        self.fertig()
        self.assertEqual(self.werk.schlange[-1].status, "uebersprungen")

        # Fortsetzen in beide Richtungen
        self.werk.einstellung("vorhanden", "fortsetzen")
        ganz = (self.lokal / "video.bin").read_bytes()
        (self.fern / "video.bin").write_bytes(ganz[:123_456])
        self.werk.einreihen("hoch", ["video.bin"], True)
        self.fertig()
        self.assertEqual((self.fern / "video.bin").read_bytes(), ganz)
        (self.lokal / "groß.bin").write_bytes((self.fern / "groß.bin").read_bytes()[:1000])
        self.werk.fern_aktualisieren()
        self.werk.einreihen("runter", ["groß.bin"], True)
        self.fertig()
        self.assertEqual((self.lokal / "groß.bin").read_bytes(), (self.fern / "groß.bin").read_bytes())
        self.assertEqual(self.fehler(), [])

        # Verzeichnis erstellen, umbenennen, löschen auf dem Server
        self.werk.fern_ordner("neu")
        warte(lambda: (self.fern / "neu").is_dir(), was="Verzeichnis erstellt")
        warte(lambda: any(e.name == "neu" for e in self.werk.fern), was="Liste mit neuem Verzeichnis")
        self.werk.fern_umbenennen("neu", "anders")
        warte(lambda: (self.fern / "anders").is_dir() and any(e.name == "anders" for e in self.werk.fern), was="umbenannt")
        self.werk.fern_loeschen(["anders", "ordner"])
        warte(lambda: not (self.fern / "ordner").exists() and not (self.fern / "anders").exists(), was="gelöscht")
        self.assertEqual(self.fehler(), [])

        # In ein Verzeichnis wechseln und zurück
        warte(lambda: self.werk.laufend == 0)
        self.werk.fern_kind("öffentlich")
        warte(lambda: self.werk.fern_pfad == "/öffentlich", was="Verzeichnis geöffnet")
        self.assertEqual([e.name for e in self.werk.fern], ["lies mich.txt"])
        self.werk.fern_eltern()
        warte(lambda: self.werk.fern_pfad == "/", was="zurück")

        # Schnellverbindung hat die Zugangsdaten gespeichert, Passwort nicht im Klartext
        self.assertEqual(len(self.werk.profile), 1)
        self.assertEqual(self.werk.profile[0].protokoll, "FTP")
        self.assertNotIn("geheim", (self.daten / "profile.json").read_text(encoding="utf-8"))
        neu = Werk(self.daten)
        self.assertEqual(neu.profile[0].passwort, "geheim")
        z = neu.zustand({})
        self.assertNotIn("passwort", z["profile"][0])
        self.assertTrue(z["profile"][0]["hatPasswort"])

        # Gespeicherter Server: Passwortfeld leer lassen genügt
        self.werk.trennen()
        warte(lambda: not self.werk.verbunden)
        self.werk.verbinden_schnell(f"ftp://127.0.0.1:{self.server.port}", "tester", "", "")
        warte(lambda: self.werk.verbunden, was="wieder verbunden")
        self.assertEqual(len(self.werk.profile), 1)

    def test_liste_ohne_mlsd_und_ohne_size(self):
        self.verbinde("ftp", mlsd=False, kennt_size=False)
        warte(lambda: self.werk.verbunden and self.werk.fern, was="verbunden")
        namen = {e.name: e for e in self.werk.fern}
        self.assertEqual(set(namen), {"öffentlich", "groß.bin"})
        self.assertEqual(namen["groß.bin"].groesse, 300_000)
        self.werk.einstellung("vorhanden", "ueberspringen")
        self.werk.einreihen("runter", ["groß.bin"], True)
        self.fertig()
        warte(lambda: any(e.name == "groß.bin" for e in self.werk.lokal), was="lokale Liste aufgefrischt")
        self.werk.einreihen("hoch", ["groß.bin"], True)   # Größe kommt hier aus der Verzeichnisliste
        self.fertig()
        self.assertEqual([a.status for a in self.werk.schlange], ["fertig", "uebersprungen"])
        self.assertEqual(self.fehler(), [])

    def test_falsches_passwort(self):
        self.server = FtpTestserver(self.fern)
        self.werk.verbinden_schnell(f"ftp://127.0.0.1:{self.server.port}", "tester", "Pw-9x7-daneben", "")
        warte(lambda: any("Anmeldung fehlgeschlagen" in t for t in self.fehler()), was="Fehlermeldung")
        self.assertFalse(self.werk.verbunden)
        self.assertEqual(self.werk.profile, [])
        self.assertFalse(any("Pw-9x7-daneben" in t for _, _, t in self.werk._log), "Passwort steht im Protokoll")

    def _tls(self, schema, art):
        self.verbinde(schema, tls=art)
        warte(lambda: self.werk.frage is not None, was="Rückfrage zum Zertifikat")
        self.assertEqual(self.werk.frage["art"], "schluessel")
        self.assertIn("SHA256:", self.werk.frage["text"])
        self.assertEqual(self.server.anmeldungen, 0, "Zugangsdaten gingen vor der Bestätigung an den Server")
        self.werk.frage_antwort(True)
        warte(lambda: self.werk.verbunden and self.werk.fern, was="verbunden nach Bestätigung")
        self.werk.einreihen("hoch", ["video.bin"], True)
        self.werk.einreihen("runter", ["groß.bin"], True)
        self.fertig()
        self.assertEqual(self.fehler(), [])
        self.assertEqual((self.fern / "video.bin").read_bytes(), (self.lokal / "video.bin").read_bytes())
        self.assertEqual((self.lokal / "groß.bin").read_bytes(), (self.fern / "groß.bin").read_bytes())
        # zweite Verbindung: Zertifikat ist gemerkt, keine Rückfrage
        self.werk.trennen()
        warte(lambda: not self.werk.verbunden)
        self.werk.verbinden_profil(self.werk.profile[0].id)
        warte(lambda: self.werk.verbunden, was="wieder verbunden ohne Rückfrage")
        self.assertIsNone(self.werk.frage)

    def test_tls_explizit(self):
        self._tls("ftpes", "explizit")
        self.assertEqual(self.werk.profile[0].protokoll, "FTPS")

    def test_tls_implizit(self):
        self._tls("ftps", "implizit")

    def test_zertifikat_abgelehnt(self):
        self.verbinde("ftpes", tls="explizit")
        warte(lambda: self.werk.frage is not None, was="Rückfrage")
        self.werk.frage_antwort(False)
        time.sleep(0.3)
        self.assertFalse(self.werk.verbunden)
        self.assertEqual(self.server.anmeldungen, 0)

    def test_server_ohne_tls_fragt_nach(self):
        self.server = FtpTestserver(self.fern)
        self.werk.verbinden_schnell(f"127.0.0.1:{self.server.port}", "tester", "geheim", "")   # ohne Angabe: FTP über TLS
        warte(lambda: self.werk.frage is not None, was="Rückfrage zur unverschlüsselten Verbindung")
        self.assertEqual(self.werk.frage["art"], "klartext")
        self.assertEqual(self.server.anmeldungen, 0)
        self.werk.frage_antwort(True)
        warte(lambda: self.werk.verbunden, was="unverschlüsselt verbunden")
        self.assertEqual(self.werk.aktiv.protokoll, "FTP")

    def test_lokale_ansicht(self):
        self.assertEqual({e.name for e in self.werk.lokal}, {"video.bin", "ordner"})
        self.werk.lokal_ordner("neu")
        warte(lambda: any(e.name == "neu" for e in self.werk.lokal), was="lokales Verzeichnis")
        self.werk.lokal_umbenennen("neu", "anders")
        warte(lambda: any(e.name == "anders" for e in self.werk.lokal), was="lokal umbenannt")
        self.werk.lokal_loeschen(["anders", "video.bin"])
        warte(lambda: {e.name for e in self.werk.lokal} == {"ordner"}, was="lokal gelöscht")
        self.werk.lokal_kind("ordner")
        self.assertEqual({e.name for e in self.werk.lokal}, {"a.txt", "tief"})
        self.werk.lokal_eltern()
        self.assertEqual(os.path.normcase(self.werk.lokal_pfad), os.path.normcase(os.path.normpath(str(self.lokal))))
        self.werk.lokal_ordner("un:gültig")
        warte(lambda: any("kein gültiger Name" in t for t in self.fehler()), was="ungültiger Name abgelehnt")

    def test_servermanager_speichern(self):
        self.werk.profile_speichern([{"id": "a", "name": "Eins", "protokoll": "SFTP", "host": "example.org", "port": 22,
                                      "benutzer": "u", "passwort": "p1"}])
        self.werk.profile_speichern([{"id": "a", "name": "Umbenannt", "protokoll": "SFTP", "host": "example.org", "port": 22,
                                      "benutzer": "u", "passwort": None},
                                     {"id": "", "name": "Kaputt", "protokoll": "GOPHER", "host": "x"}])
        self.assertEqual([(p.name, p.passwort) for p in self.werk.profile], [("Umbenannt", "p1")])


if __name__ == "__main__":
    unittest.main()
