"""Kleiner FTP-Server nur für die Tests: genug Befehle für Listen, Übertragungen, TLS (explizit und implizit)."""
from __future__ import annotations

import os
import posixpath
import socket
import ssl
import threading
import time
from pathlib import Path


def zertifikat(ordner: Path) -> tuple[str, str]:
    """Selbst ausgestelltes Zertifikat für 127.0.0.1 (nicht beglaubigt – die App muss nachfragen)."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    schluessel = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Testserver")])
    jetzt = datetime.datetime.now(datetime.timezone.utc)
    zert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(jetzt - datetime.timedelta(days=1))
            .not_valid_after(jetzt + datetime.timedelta(days=30)).sign(schluessel, hashes.SHA256()))
    z, k = ordner / "zert.pem", ordner / "schluessel.pem"
    z.write_bytes(zert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                           serialization.NoEncryption()))
    return str(z), str(k)


class FtpTestserver:
    def __init__(self, wurzel: Path, benutzer="tester", passwort="geheim", mlsd=True, tls=None, zert=None, kennt_size=True):
        self.wurzel, self.benutzer, self.passwort = Path(wurzel), benutzer, passwort
        self.mlsd, self.tls, self.kennt_size = mlsd, tls, kennt_size   # tls: None, "explizit" oder "implizit"
        self.ctx = None
        if tls:
            self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ctx.load_cert_chain(*zert)
        self.horcher = socket.socket()
        self.horcher.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.horcher.bind(("127.0.0.1", 0))
        self.horcher.listen(8)
        self.port = self.horcher.getsockname()[1]
        self.laeuft = True
        self.anmeldungen = 0
        threading.Thread(target=self._annehmen, daemon=True).start()

    def stoppen(self):
        self.laeuft = False
        try:
            self.horcher.close()
        except OSError:
            pass

    def _annehmen(self):
        while self.laeuft:
            try:
                sock, _ = self.horcher.accept()
            except OSError:
                return
            threading.Thread(target=self._sitzung, args=(sock,), daemon=True).start()

    def _echt(self, cwd: str, pfad: str) -> tuple[str, Path]:
        v = posixpath.normpath(posixpath.join(cwd, pfad or "."))
        v = "/" + v.lstrip("/")
        return v, self.wurzel.joinpath(*[t for t in v.split("/") if t])

    def _sitzung(self, sock: socket.socket):
        try:
            sock.settimeout(60)
            if self.tls == "implizit":
                sock = self.ctx.wrap_socket(sock, server_side=True)
            lesen = sock.makefile("rb")
            st = {"cwd": "/", "user": None, "ok": False, "passiv": None, "rest": 0, "prot": False, "von": None}

            def antwort(text: str):
                sock.sendall((text + "\r\n").encode("utf-8"))

            def daten():
                horcher = st["passiv"]
                st["passiv"] = None
                horcher.settimeout(10)
                conn, _ = horcher.accept()
                horcher.close()
                conn.settimeout(30)
                if st["prot"]:
                    conn = self.ctx.wrap_socket(conn, server_side=True)
                return conn

            def zu(conn):
                if isinstance(conn, ssl.SSLSocket):
                    try:
                        conn.unwrap()
                    except (OSError, ValueError):
                        pass
                conn.close()

            antwort("220 Testserver bereit")
            while True:
                roh = lesen.readline()
                if not roh:
                    return
                zeile = roh.decode("utf-8").rstrip("\r\n")
                cmd, _, arg = zeile.partition(" ")
                cmd = cmd.upper()
                if cmd == "AUTH":
                    if self.tls != "explizit":
                        antwort("500 AUTH wird nicht unterstuetzt")
                        continue
                    antwort("234 TLS folgt")
                    sock = self.ctx.wrap_socket(sock, server_side=True)
                    lesen = sock.makefile("rb")
                elif cmd == "USER":
                    st["user"] = arg
                    antwort("331 Passwort bitte")
                elif cmd == "PASS":
                    st["ok"] = st["user"] == self.benutzer and arg == self.passwort
                    self.anmeldungen += st["ok"]
                    antwort("230 Angemeldet" if st["ok"] else "530 Anmeldung falsch")
                elif cmd == "QUIT":
                    antwort("221 Tschuess")
                    return
                elif cmd in ("PBSZ", "OPTS", "TYPE", "NOOP"):
                    antwort("200 In Ordnung")
                elif cmd == "PROT":
                    st["prot"] = arg.upper() == "P"
                    antwort("200 In Ordnung")
                elif cmd == "SYST":
                    antwort("215 UNIX Type: L8")
                elif cmd == "FEAT":
                    merkmale = ["UTF8", "REST STREAM"] + (["MLSD"] if self.mlsd else []) + (["SIZE"] if self.kennt_size else [])
                    antwort("211-Merkmale:\r\n" + "\r\n".join(" " + m for m in merkmale) + "\r\n211 Ende")
                elif not st["ok"]:
                    antwort("530 Bitte anmelden")
                elif cmd == "PWD":
                    antwort(f'257 "{st["cwd"]}" ist das aktuelle Verzeichnis')
                elif cmd in ("CWD", "CDUP"):
                    v, echt = self._echt(st["cwd"], ".." if cmd == "CDUP" else arg)
                    if echt.is_dir():
                        st["cwd"] = v
                        antwort("250 In Ordnung")
                    else:
                        antwort("550 Kein solches Verzeichnis")
                elif cmd == "PASV":
                    horcher = socket.socket()
                    horcher.bind(("127.0.0.1", 0))
                    horcher.listen(1)
                    st["passiv"] = horcher
                    p = horcher.getsockname()[1]
                    antwort(f"227 Passiv (127,0,0,1,{p >> 8},{p & 255})")
                elif cmd == "REST":
                    st["rest"] = int(arg)
                    antwort("350 Ab dieser Stelle")
                elif cmd in ("LIST", "MLSD"):
                    if cmd == "MLSD" and not self.mlsd:
                        antwort("500 Unbekannter Befehl")
                        continue
                    ziel = "" if arg.startswith("-") else arg
                    _, echt = self._echt(st["cwd"], ziel)
                    if not echt.is_dir():
                        antwort("550 Kein solches Verzeichnis")
                        continue
                    zeilen = []
                    for e in sorted(echt.iterdir()):
                        s = e.stat()
                        if cmd == "MLSD":
                            zeilen.append(f"type={'dir' if e.is_dir() else 'file'};modify={time.strftime('%Y%m%d%H%M%S', time.gmtime(s.st_mtime))};"
                                          f"size={0 if e.is_dir() else s.st_size}; {e.name}")
                        else:
                            zeilen.append(f"{'d' if e.is_dir() else '-'}rw-r--r--   1 ftp      ftp      {s.st_size:>10} "
                                          f"{time.strftime('%b %d %H:%M', time.gmtime(s.st_mtime))} {e.name}")
                    antwort("150 Liste folgt")
                    conn = daten()
                    conn.sendall(("\r\n".join(zeilen) + "\r\n").encode("utf-8") if zeilen else b"")
                    zu(conn)
                    antwort("226 Fertig")
                elif cmd == "SIZE":
                    _, echt = self._echt(st["cwd"], arg)
                    if not self.kennt_size:
                        antwort("500 Unbekannter Befehl")
                    elif echt.is_file():
                        antwort(f"213 {echt.stat().st_size}")
                    else:
                        antwort("550 Keine solche Datei")
                elif cmd == "RETR":
                    _, echt = self._echt(st["cwd"], arg)
                    if not echt.is_file():
                        antwort("550 Keine solche Datei")
                        continue
                    antwort("150 Datei folgt")
                    conn = daten()
                    with open(echt, "rb") as f:
                        f.seek(st["rest"])
                        st["rest"] = 0
                        while True:
                            block = f.read(65536)
                            if not block:
                                break
                            conn.sendall(block)
                    zu(conn)
                    antwort("226 Fertig")
                elif cmd in ("STOR", "APPE"):
                    _, echt = self._echt(st["cwd"], arg)
                    if not echt.parent.is_dir():
                        antwort("550 Kein solches Verzeichnis")
                        continue
                    antwort("150 Bereit")
                    conn = daten()
                    with open(echt, "ab" if cmd == "APPE" else "wb") as f:
                        while True:
                            block = conn.recv(65536)
                            if not block:
                                break
                            f.write(block)
                    zu(conn)
                    antwort("226 Fertig")
                elif cmd == "MKD":
                    _, echt = self._echt(st["cwd"], arg)
                    if echt.exists():
                        antwort("550 Gibt es schon")
                    else:
                        echt.mkdir()
                        antwort("257 Angelegt")
                elif cmd in ("RMD", "DELE"):
                    _, echt = self._echt(st["cwd"], arg)
                    try:
                        echt.rmdir() if cmd == "RMD" else echt.unlink()
                        antwort("250 Entfernt")
                    except OSError:
                        antwort("550 Geht nicht")
                elif cmd == "RNFR":
                    _, st["von"] = self._echt(st["cwd"], arg)
                    antwort("350 Wohin?" if st["von"].exists() else "550 Gibt es nicht")
                elif cmd == "RNTO":
                    _, echt = self._echt(st["cwd"], arg)
                    os.rename(st["von"], echt)
                    antwort("250 Umbenannt")
                else:
                    antwort("502 Nicht eingebaut")
        except (OSError, ValueError):
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
