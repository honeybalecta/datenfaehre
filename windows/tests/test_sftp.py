"""SFTP gegen den eingebauten Testserver (läuft nur, wenn paramiko installiert ist)."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import logging  # noqa: E402

from datenfaehre.werk import Werk  # noqa: E402
from test_ablauf import warte as _warte  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(name)s %(levelname)s %(message)s")
logging.getLogger("paramiko").setLevel(logging.WARNING)
AKTUELL = {"werk": None}


def warte(bedingung, sekunden=20.0, was=""):
    """Wie in test_ablauf, zeigt beim Scheitern aber das Nachrichtenprotokoll des Programms."""
    try:
        _warte(bedingung, sekunden, was)
    except AssertionError as e:
        werk = AKTUELL["werk"]
        zeilen = [f"  {art}: {text}" for _, art, text in (werk._log[-40:] if werk else [])]
        raise AssertionError(f"{e}\nProtokoll:\n" + "\n".join(zeilen)) from None

try:
    from sftpserver import SftpTestserver
except ImportError:
    SftpTestserver = None


@unittest.skipIf(SftpTestserver is None, "paramiko fehlt")
class Sftp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        basis = Path(self.tmp.name)
        self.fern, self.lokal, self.daten = basis / "server", basis / "lokal", basis / "daten"
        for p in (self.fern, self.lokal, self.daten):
            p.mkdir()
        (self.fern / "öffentlich").mkdir()
        (self.fern / "öffentlich" / "lies mich.txt").write_text("Hallo vom Server", encoding="utf-8")
        (self.fern / "groß.bin").write_bytes(os.urandom(700_000))
        (self.lokal / "video.bin").write_bytes(os.urandom(900_000))
        (self.lokal / "ordner" / "tief").mkdir(parents=True)
        (self.lokal / "ordner" / "tief" / "b.txt").write_text("bb", encoding="utf-8")
        self.server = SftpTestserver(self.fern)
        self.werk = Werk(self.daten)
        self.werk.lokal_oeffnen(str(self.lokal))
        AKTUELL["werk"] = self.werk

    def tearDown(self):
        self.werk.abbrechen()
        self.werk.trennen()
        time.sleep(0.3)
        self.server.stoppen()
        self.tmp.cleanup()

    def fehler(self):
        return [t for _, art, t in self.werk._log if art == "fehler"]

    def fertig(self):
        warte(lambda: not self.werk.arbeitet and all(a.status != "wartet" for a in self.werk.schlange), 60, "Warteschlange")

    def test_sftp_alles(self):
        self.werk.verbinden_schnell(f"sftp://127.0.0.1:{self.server.port}", "tester", "geheim", "")
        warte(lambda: self.werk.frage is not None, was="Rückfrage zum Serverschlüssel")
        self.assertEqual(self.werk.frage["art"], "schluessel")
        self.werk.frage_antwort(True)
        warte(lambda: self.werk.verbunden and self.werk.fern, was="verbunden")
        namen = {e.name: e for e in self.werk.fern}
        self.assertEqual(set(namen), {"öffentlich", "groß.bin"})
        self.assertTrue(namen["öffentlich"].ordner)
        self.assertEqual(namen["groß.bin"].groesse, 700_000)

        self.werk.einreihen("hoch", ["video.bin", "ordner"], True)
        self.werk.einreihen("runter", ["groß.bin", "öffentlich"], True)
        self.fertig()
        self.assertEqual(self.fehler(), [])
        self.assertEqual((self.fern / "video.bin").read_bytes(), (self.lokal / "video.bin").read_bytes())
        self.assertEqual((self.fern / "ordner" / "tief" / "b.txt").read_text(), "bb")
        self.assertEqual((self.lokal / "groß.bin").read_bytes(), (self.fern / "groß.bin").read_bytes())
        self.assertEqual((self.lokal / "öffentlich" / "lies mich.txt").read_text(encoding="utf-8"), "Hallo vom Server")

        # Fortsetzen in beide Richtungen
        self.werk.einstellung("vorhanden", "fortsetzen")
        ganz = (self.lokal / "video.bin").read_bytes()
        (self.fern / "video.bin").write_bytes(ganz[:123_456])
        (self.lokal / "groß.bin").write_bytes((self.fern / "groß.bin").read_bytes()[:1000])
        self.werk.einreihen("hoch", ["video.bin"], True)
        self.werk.einreihen("runter", ["groß.bin"], True)
        self.fertig()
        self.assertEqual(self.fehler(), [])
        self.assertEqual((self.fern / "video.bin").read_bytes(), ganz)
        self.assertEqual((self.lokal / "groß.bin").read_bytes(), (self.fern / "groß.bin").read_bytes())

        self.werk.fern_ordner("neu")
        warte(lambda: (self.fern / "neu").is_dir() and any(e.name == "neu" for e in self.werk.fern), was="Verzeichnis erstellt")
        self.werk.fern_umbenennen("neu", "anders")
        warte(lambda: (self.fern / "anders").is_dir() and any(e.name == "anders" for e in self.werk.fern), was="umbenannt")
        self.werk.fern_loeschen(["anders", "ordner"])
        warte(lambda: not (self.fern / "ordner").exists() and not (self.fern / "anders").exists(), was="gelöscht")
        self.assertEqual(self.fehler(), [])

        # zweite Verbindung ohne Rückfrage; geänderter Schlüssel wird gemeldet
        self.assertEqual(self.werk.profile[0].protokoll, "SFTP")
        self.werk.trennen()
        warte(lambda: not self.werk.verbunden)
        self.werk.verbinden_profil(self.werk.profile[0].id)
        warte(lambda: self.werk.verbunden, was="wieder verbunden ohne Rückfrage")
        self.assertIsNone(self.werk.frage)
        self.werk.trennen()
        warte(lambda: not self.werk.verbunden)
        self.server.neuer_schluessel()
        self.werk.verbinden_profil(self.werk.profile[0].id)
        warte(lambda: self.werk.frage is not None, was="Rückfrage nach Schlüsselwechsel")
        self.assertIn("ACHTUNG", self.werk.frage["text"])
        self.werk.frage_antwort(False)

    def test_falsches_passwort(self):
        self.werk.einst["fingerabdruecke"] = {}
        self.werk.verbinden_schnell(f"sftp://127.0.0.1:{self.server.port}", "tester", "Pw-9x7-daneben", "")
        warte(lambda: self.werk.frage is not None, was="Rückfrage")
        self.werk.frage_antwort(True)
        warte(lambda: any("Anmeldung fehlgeschlagen" in t for t in self.fehler()), was="Fehlermeldung")
        self.assertFalse(self.werk.verbunden)


if __name__ == "__main__":
    unittest.main()
