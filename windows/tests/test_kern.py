"""Datenmodell, Verzeichnislisten, Windows-Hilfen und der lokale Server."""
import calendar
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datenfaehre import system  # noqa: E402
from datenfaehre.modell import Pfad, groesse_text, schnellprofil  # noqa: E402
from datenfaehre.server import Server  # noqa: E402
from datenfaehre.verbindung import lies_zeile  # noqa: E402
from datenfaehre.werk import Werk  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "ui"


class Kern(unittest.TestCase):
    def test_pfade_und_groessen(self):
        self.assertEqual(Pfad.verbinde("/a", "b"), "/a/b")
        self.assertEqual(Pfad.verbinde("/", "b"), "/b")
        self.assertEqual(Pfad.eltern("/a/b/"), "/a")
        self.assertEqual(Pfad.eltern("/"), "/")
        self.assertEqual(Pfad.name("/a/b.txt"), "b.txt")
        self.assertEqual(groesse_text(512), "512 B")
        self.assertEqual(groesse_text(1536), "1,5 KB")
        self.assertEqual(groesse_text(12 * 1024 * 1024), "12 MB")

    def test_schnellverbindung(self):
        p = schnellprofil("sftp://example.org", "u", "p", "")
        self.assertEqual((p.protokoll, p.port), ("SFTP", 22))
        p = schnellprofil("example.org:2222", "u", "p", "")
        self.assertEqual((p.host, p.port, p.protokoll), ("example.org", 2222, "FTPS"))
        self.assertEqual(schnellprofil("example.org", "u", "p", "22").protokoll, "SFTP")
        self.assertEqual(schnellprofil("ftp://example.org/", "u", "p", "").protokoll, "FTP")
        self.assertEqual(schnellprofil("ftps://example.org", "u", "p", "").port, 990)
        self.assertIsNone(schnellprofil("", "u", "p", ""))
        self.assertIsNone(schnellprofil("http://example.org", "u", "p", ""))

    def test_verzeichnislisten(self):
        jetzt = calendar.timegm((2026, 12, 18, 12, 0, 0))
        e = lies_zeile("drwxr-xr-x   2 ftp      ftp          4096 Nov 09 21:53 Mein Ordner", jetzt)
        self.assertEqual((e.name, e.ordner), ("Mein Ordner", True))
        e = lies_zeile("-rw-r--r--   1 1000     1000      1048576 Dec 30 08:15 a b.mp4", jetzt)
        self.assertEqual((e.name, e.groesse, e.geaendert), ("a b.mp4", 1048576, calendar.timegm((2025, 12, 30, 8, 15, 0)) * 1000))
        e = lies_zeile("lrwxrwxrwx   1 root     root           11 Jan  5  2024 www -> /var/www", jetzt)
        self.assertEqual((e.name, e.ordner), ("www", True))
        e = lies_zeile("12-18-26  03:04PM       <DIR>          Bilder", jetzt)
        self.assertEqual((e.name, e.ordner), ("Bilder", True))
        e = lies_zeile("01-02-2025  09:30AM              2048 x.txt", jetzt)
        self.assertEqual((e.name, e.groesse), ("x.txt", 2048))
        self.assertIsNone(lies_zeile("total 12"))
        self.assertIsNone(lies_zeile("drwxr-xr-x   2 ftp      ftp          4096 Nov 09 21:53 ..", jetzt))

    def test_passwort_und_papierkorb(self):
        geheim = system.verschluesseln("Prüfwort äöü")
        self.assertNotIn("Prüfwort", geheim)
        self.assertEqual(system.entschluesseln(geheim), "Prüfwort äöü")
        if system.WIN:
            self.assertTrue(geheim.startswith("dpapi:"))
        self.assertEqual(system.verschluesseln(""), "")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ordner:
            datei = Path(ordner) / "weg.txt"
            datei.write_text("x", encoding="utf-8")
            unter = Path(ordner) / "unter"
            (unter / "tief").mkdir(parents=True)
            system.papierkorb(str(datei))
            system.papierkorb(str(unter))
            self.assertFalse(datei.exists())
            self.assertFalse(unter.exists())
        self.assertTrue(system.orte())
        self.assertTrue(system.laufwerke())

    def test_server(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ordner:
            werk = Werk(Path(ordner))
            srv = Server(werk, UI, "9.9.9")
            srv.starten()
            try:
                seite = urllib.request.urlopen(f"{srv.basis}/", timeout=10).read().decode("utf-8")
                self.assertIn(srv.geheim, seite)
                self.assertEqual(urllib.request.urlopen(f"{srv.basis}/app.js", timeout=10).status, 200)
                with self.assertRaises(urllib.error.HTTPError) as ohne:
                    urllib.request.urlopen(f"{srv.basis}/api/zustand", timeout=10)
                self.assertEqual(ohne.exception.code, 403)
                with self.assertRaises(urllib.error.HTTPError) as fremd:
                    urllib.request.urlopen(f"{srv.basis}/../datenfaehre/werk.py", timeout=10)
                self.assertEqual(fremd.exception.code, 404)
                kopf = {"X-Datenfaehre": srv.geheim, "Content-Type": "application/json"}

                def befehl(d):
                    a = urllib.request.Request(f"{srv.basis}/api/befehl", data=json.dumps(d).encode("utf-8"), headers=kopf)
                    return json.loads(urllib.request.urlopen(a, timeout=10).read())

                self.assertTrue(befehl({"cmd": "einstellung", "name": "zeigeLog", "wert": False})["ok"])
                with self.assertRaises(urllib.error.HTTPError) as falsch:
                    befehl({"cmd": "gibt_es_nicht"})
                self.assertEqual(falsch.exception.code, 400)
                z = json.loads(urllib.request.urlopen(urllib.request.Request(f"{srv.basis}/api/zustand?lokal=0&log=0", headers=kopf), timeout=10).read())
                self.assertFalse(z["einst"]["zeigeLog"])
                self.assertIn("lokal", z)
                self.assertNotIn("fingerabdruecke", z["einst"])
                z2 = json.loads(urllib.request.urlopen(urllib.request.Request(
                    f"{srv.basis}/api/zustand?lokal={z['lokalRev']}&fern={z['fernRev']}&schlange={z['schlangeRev']}&profile={z['profileRev']}&log={z['logNr']}",
                    headers=kopf), timeout=10).read())
                self.assertNotIn("lokal", z2)
                self.assertNotIn("profile", z2)
            finally:
                srv.stoppen()


if __name__ == "__main__":
    unittest.main()
