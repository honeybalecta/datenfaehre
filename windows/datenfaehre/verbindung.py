"""FTP und FTP über TLS (ftplib) sowie SFTP (paramiko) hinter einer gemeinsamen Schnittstelle."""
from __future__ import annotations

import base64
import calendar
import ftplib
import hashlib
import re
import socket
import ssl
import stat
import time
from typing import BinaryIO, Callable, Optional

from .modell import Eintrag, Pfad, Serverprofil

Log = Callable[[str, str], None]   # (art, text) mit art: status, befehl, antwort, fehler
ZEIT = 30


class Verbindungsfehler(Exception):
    pass


class UnbekannterSchluessel(Verbindungsfehler):
    """Zertifikat oder Serverschlüssel ist noch nicht bestätigt (oder hat sich geändert)."""

    def __init__(self, art: str, fingerabdruck: str, details: str, geaendert: bool):
        super().__init__(f"{art} des Servers ist unbekannt")
        self.art, self.fingerabdruck, self.details, self.geaendert = art, fingerabdruck, details, geaendert


class KeinTls(Verbindungsfehler):
    def __init__(self):
        super().__init__("Der Server unterstützt kein FTP über TLS")


# --------------------------------------------------------------------------- Verzeichnislisten lesen

_MONATE = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_UNIX = re.compile(r"^([\-dlbcps])[rwxsStT\-]{9}\S*\s+\d+\s+(?:\S+\s+){1,3}?(\d+)\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\d{4}|\d{1,2}:\d{2})\s(.+)$")
_DOS = re.compile(r"^(\d{2})-(\d{2})-(\d{2,4})\s+(\d{1,2}):(\d{2})\s*(AM|PM)?\s+(<DIR>|\d+)\s+(.+)$", re.IGNORECASE)


def lies_zeile(zeile: str, jetzt: Optional[float] = None) -> Optional[Eintrag]:
    """Eine Zeile aus LIST (Unix- oder Windows-Format)."""
    zeile = zeile.rstrip("\r\n")
    m = _UNIX.match(zeile)
    if m:
        art, groesse, monat, tag, jahr_zeit, name = m.groups()
        if art == "l":
            name = name.split(" -> ")[0]
        if name in (".", "..") or not name:
            return None
        zeit = 0
        mon = _MONATE.get(monat.lower())
        if mon:
            jetzt = time.time() if jetzt is None else jetzt
            try:
                if ":" in jahr_zeit:
                    std, minute = (int(x) for x in jahr_zeit.split(":"))
                    jahr = time.gmtime(jetzt).tm_year
                    zeit = calendar.timegm((jahr, mon, int(tag), std, minute, 0))
                    if zeit > jetzt + 86400:   # Angabe ohne Jahr meint die letzten zwölf Monate
                        zeit = calendar.timegm((jahr - 1, mon, int(tag), std, minute, 0))
                else:
                    zeit = calendar.timegm((int(jahr_zeit), mon, int(tag), 0, 0, 0))
            except ValueError:
                zeit = 0
        ordner = art in "dl"   # Verknüpfungen wie Verzeichnisse behandeln: Öffnen klappt, wenn das Ziel eines ist
        return Eintrag(name, ordner, 0 if ordner else int(groesse), zeit * 1000)
    m = _DOS.match(zeile)
    if m:
        mon, tag, jahr, std, minute, ampm, groesse, name = m.groups()
        jahr, std = int(jahr), int(std)
        if jahr < 100:
            jahr += 2000 if jahr < 70 else 1900
        if ampm:
            std = std % 12 + (12 if ampm.upper() == "PM" else 0)
        try:
            zeit = calendar.timegm((jahr, int(mon), int(tag), std, int(minute), 0))
        except ValueError:
            zeit = 0
        ordner = groesse.upper() == "<DIR>"
        return Eintrag(name, ordner, 0 if ordner else int(groesse), zeit * 1000)
    return None


def _mlsd_zeit(wert: str) -> int:
    try:
        return calendar.timegm(time.strptime(wert[:14], "%Y%m%d%H%M%S")) * 1000
    except (ValueError, TypeError):
        return 0


# --------------------------------------------------------------------------- FTP und FTP über TLS

class _Mitschrift:
    mitschrift: Optional[Log] = None

    def putcmd(self, line):
        if self.mitschrift:
            self.mitschrift("befehl", "PASS ********" if line.upper().startswith("PASS ") else line)
        super().putcmd(line)

    def getmultiline(self):
        text = super().getmultiline()
        if self.mitschrift:
            for zeile in text.splitlines():
                if zeile.strip():
                    self.mitschrift("antwort", zeile)
        return text


class _Ftp(_Mitschrift, ftplib.FTP):
    pass


def _tls_beenden(conn) -> None:
    """TLS der Datenverbindung sauber abschließen; Server, die einfach auflegen, sind kein Fehler."""
    if isinstance(conn, ssl.SSLSocket):
        try:
            conn.unwrap()
        except (OSError, ValueError):
            pass


class _Tls(_Mitschrift, ftplib.FTP_TLS):
    def ntransfercmd(self, cmd, rest=None):
        # Viele Server verlangen, dass die Datenverbindung die TLS-Sitzung der Steuerverbindung weiterverwendet
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=getattr(self.sock, "session", None))
        return conn, size

    # Wie in ftplib, aber nachsichtig beim Abschluss der TLS-Datenverbindung
    def retrbinary(self, cmd, callback, blocksize=8192, rest=None):
        self.voidcmd("TYPE I")
        with self.transfercmd(cmd, rest) as conn:
            while True:
                block = conn.recv(blocksize)
                if not block:
                    break
                callback(block)
            _tls_beenden(conn)
        return self.voidresp()

    def storbinary(self, cmd, fp, blocksize=8192, callback=None, rest=None):
        self.voidcmd("TYPE I")
        with self.transfercmd(cmd, rest) as conn:
            while True:
                block = fp.read(blocksize)
                if not block:
                    break
                conn.sendall(block)
                if callback:
                    callback(block)
            _tls_beenden(conn)
        return self.voidresp()

    def retrlines(self, cmd, callback=None):
        self.sendcmd("TYPE A")
        with self.transfercmd(cmd) as conn, conn.makefile("r", encoding=self.encoding) as zeilen:
            while True:
                zeile = zeilen.readline(self.maxline + 1)
                if len(zeile) > self.maxline:
                    raise ftplib.Error(f"Zeile länger als {self.maxline} Zeichen")
                if not zeile:
                    break
                if callback:
                    callback(zeile.rstrip("\r\n"))
            _tls_beenden(conn)
        return self.voidresp()


class _TlsImplizit(_Tls):
    def connect(self, host="", port=0, timeout=-999, source_address=None):
        if host:
            self.host = host
        if port > 0:
            self.port = port
        if timeout != -999:
            self.timeout = timeout
        roh = socket.create_connection((self.host, self.port), self.timeout)
        self.af = roh.family
        try:
            self.sock = self.context.wrap_socket(roh, server_hostname=self.host)
        except BaseException:
            roh.close()
            raise
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome


def _ungeprueft() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def zert_abdruck(der: bytes) -> str:
    return "SHA256:" + ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())


def _zert_details(der: bytes) -> str:
    try:
        from cryptography import x509
        z = x509.load_der_x509_certificate(der)
        bis = getattr(z, "not_valid_after_utc", None) or z.not_valid_after
        return (f"Ausgestellt für: {z.subject.rfc4514_string()}\nAusgestellt von: {z.issuer.rfc4514_string()}\n"
                f"Gültig bis: {bis.strftime('%d.%m.%Y %H:%M')}")
    except Exception:  # noqa: BLE001
        return "Einzelheiten des Zertifikats lassen sich nicht lesen."


def _zu(ftp) -> None:
    try:
        ftp.close()
    except Exception:  # noqa: BLE001
        pass


class FtpVerbindung:
    def __init__(self, profil: Serverprofil, laut: bool, log: Log):
        self.p, self.laut, self.log = profil, laut, log
        self.ftp: Optional[ftplib.FTP] = None
        self.mlsd = False

    def _f(self) -> ftplib.FTP:
        if self.ftp is None:
            raise Verbindungsfehler("Nicht verbunden")
        return self.ftp

    def _aufbauen(self, ctx: Optional[ssl.SSLContext]):
        p = self.p
        if ctx is None:
            ftp = _Ftp(timeout=ZEIT)
        else:
            ftp = (_TlsImplizit if p.protokoll == "FTPS_IMPLIZIT" else _Tls)(context=ctx, timeout=ZEIT)
        ftp.mitschrift = self.log if self.laut else None
        try:
            ftp.connect(p.host, p.port_oder_standard)
            if ctx is not None and p.protokoll == "FTPS":
                try:
                    ftp.auth()
                except ftplib.error_perm:
                    raise KeinTls() from None
        except BaseException:
            _zu(ftp)
            raise
        return ftp

    def _tls_aufbauen(self):
        """Zertifikat gilt, wenn Windows ihm für diesen Server vertraut oder die Person es bestätigt hat."""
        p = self.p
        if p.fingerabdruck:
            ftp = self._aufbauen(_ungeprueft())
            if zert_abdruck(ftp.sock.getpeercert(True)) == p.fingerabdruck:
                return ftp
            _zu(ftp)
        try:
            return self._aufbauen(ssl.create_default_context())
        except ssl.SSLCertVerificationError:
            pass
        ftp = self._aufbauen(_ungeprueft())   # nur das Zertifikat lesen, nichts senden
        der = ftp.sock.getpeercert(True)
        _zu(ftp)
        raise UnbekannterSchluessel("Zertifikat", zert_abdruck(der), _zert_details(der), bool(p.fingerabdruck))

    def verbinden(self) -> str:
        p = self.p
        tls = p.protokoll in ("FTPS", "FTPS_IMPLIZIT")
        ftp = self._tls_aufbauen() if tls else self._aufbauen(None)
        self.ftp = ftp
        try:
            anonym = not p.benutzer
            try:
                ftp.login("anonymous" if anonym else p.benutzer, "anonymous@example.com" if anonym else p.passwort)
            except ftplib.error_perm as e:
                raise Verbindungsfehler(f"Anmeldung fehlgeschlagen: {e}") from None
            if tls:
                ftp.prot_p()
                self.log("status", "TLS-Verbindung hergestellt.")
            else:
                self.log("status", "Unverschlüsselter Server – Zugangsdaten und Dateien werden im Klartext übertragen.")
            ftp.voidcmd("TYPE I")
            ftp.set_pasv(p.passiv)
            try:
                merkmale = ftp.sendcmd("FEAT").upper()
            except ftplib.Error:
                merkmale = ""
            self.mlsd = "MLSD" in merkmale
            if "UTF8" in merkmale:
                try:
                    ftp.sendcmd("OPTS UTF8 ON")
                except ftplib.Error:
                    pass
            return ftp.pwd() or "/"
        except BaseException:
            self.hart_trennen()
            raise

    def trennen(self) -> None:
        ftp, self.ftp = self.ftp, None
        if ftp is None:
            return
        try:
            ftp.quit()
        except Exception:  # noqa: BLE001
            _zu(ftp)

    def hart_trennen(self) -> None:
        """Schließt die Leitung sofort, auch aus einem anderen Thread."""
        ftp, self.ftp = self.ftp, None
        if ftp is None:
            return
        try:
            if ftp.sock is not None:
                ftp.sock.shutdown(socket.SHUT_RDWR)
        except Exception:  # noqa: BLE001
            pass
        _zu(ftp)

    def lebt(self) -> bool:
        try:
            self._f().voidcmd("NOOP")
            return True
        except Exception:  # noqa: BLE001
            return False

    def liste(self, pfad: str) -> list[Eintrag]:
        ftp = self._f()
        ergebnis: list[Eintrag] = []
        if self.mlsd:
            for name, fakten in ftp.mlsd(pfad):
                art = (fakten.get("type") or "").lower()
                if not name or name in (".", "..") or "/" in name or art in ("cdir", "pdir"):
                    continue
                ordner = art == "dir" or "link" in art
                ergebnis.append(Eintrag(name, ordner, 0 if ordner else int(fakten.get("size") or 0),
                                        _mlsd_zeit(fakten.get("modify") or "")))
            return ergebnis
        ftp.cwd(pfad)
        zeilen: list[str] = []
        try:
            ftp.retrlines("LIST -a", zeilen.append)
        except ftplib.error_perm:
            zeilen.clear()
            ftp.retrlines("LIST", zeilen.append)
        for zeile in zeilen:
            e = lies_zeile(zeile)
            if e is not None:
                ergebnis.append(e)
        return ergebnis

    def groesse(self, pfad: str) -> int:
        """Größe der Datei oder -1, wenn es sie nicht gibt."""
        ftp = self._f()
        try:
            ftp.voidcmd("TYPE I")   # nach einer Verzeichnisliste steht die Leitung auf Text
            g = ftp.size(pfad)
            if g is not None:
                return g
        except ftplib.error_perm as e:
            if str(e).startswith("550"):
                return -1
        except ftplib.error_reply:
            pass
        # Server kennt SIZE nicht: im Verzeichnis nachsehen
        name = Pfad.name(pfad)
        try:
            for e in self.liste(Pfad.eltern(pfad)):
                if e.name == name and not e.ordner:
                    return e.groesse
        except ftplib.Error:
            pass
        return -1

    def ordner_anlegen(self, pfad: str) -> None:
        ftp = self._f()
        try:
            ftp.mkd(pfad)
        except ftplib.error_perm as e:
            try:
                ftp.cwd(pfad)   # gibt es schon
            except ftplib.error_perm:
                raise e from None

    def loeschen(self, pfad: str, ordner: bool) -> None:
        ftp = self._f()
        if not ordner:
            ftp.delete(pfad)
            return
        try:
            kinder = self.liste(pfad)
        except ftplib.error_perm:
            ftp.delete(pfad)   # Verknüpfung auf eine Datei
            return
        for kind in kinder:
            self.loeschen(Pfad.verbinde(pfad, kind.name), kind.ordner)
        try:
            ftp.cwd(Pfad.eltern(pfad))
        except ftplib.Error:
            pass
        try:
            ftp.rmd(pfad)
        except ftplib.error_perm:
            ftp.delete(pfad)

    def umbenennen(self, von: str, nach: str) -> None:
        self._f().rename(von, nach)

    def herunterladen(self, fern: str, ab: int, schreiben: Callable[[bytes], None]) -> None:
        self._f().retrbinary("RETR " + fern, schreiben, 65536, rest=ab or None)

    def hochladen(self, datei: BinaryIO, fern: str, ab: int, gemeldet: Callable[[int], None]) -> None:
        """datei steht bereits an der Stelle ab; ab > 0 hängt an die vorhandene Datei an."""
        self._f().storbinary(("APPE " if ab else "STOR ") + fern, datei, 65536, callback=lambda block: gemeldet(len(block)))


# --------------------------------------------------------------------------- SFTP

class SftpVerbindung:
    def __init__(self, profil: Serverprofil, log: Log):
        self.p, self.log = profil, log
        self.t = None
        self.sftp = None

    def _s(self):
        if self.sftp is None:
            raise Verbindungsfehler("Nicht verbunden")
        return self.sftp

    def verbinden(self) -> str:
        import paramiko
        p = self.p
        sock = socket.create_connection((p.host, p.port_oder_standard), timeout=15)
        t = paramiko.Transport(sock)
        try:
            t.start_client(timeout=15)
            schluessel = t.get_remote_server_key()
            abdruck = "SHA256:" + base64.b64encode(hashlib.sha256(schluessel.asbytes()).digest()).decode("ascii").rstrip("=")
            if abdruck != p.fingerabdruck:
                raise UnbekannterSchluessel(
                    "Serverschlüssel", abdruck,
                    f"Server: {p.host}:{p.port_oder_standard}\nSchlüsseltyp: {schluessel.get_name()}", bool(p.fingerabdruck))
            try:
                t.auth_password(p.benutzer, p.passwort)   # weicht selbst auf Tastatur-Abfrage aus, wenn der Server das verlangt
            except paramiko.BadAuthenticationType:
                raise Verbindungsfehler("Anmeldung fehlgeschlagen: Der Server erlaubt keine Anmeldung mit Passwort") from None
            except paramiko.AuthenticationException:
                raise Verbindungsfehler("Anmeldung fehlgeschlagen: Benutzername oder Passwort falsch") from None
            t.set_keepalive(20)
            sftp = paramiko.SFTPClient.from_transport(t)
            sftp.get_channel().settimeout(ZEIT)
            start = sftp.normalize(".") or "/"
        except BaseException:
            t.close()
            raise
        self.t, self.sftp = t, sftp
        self.log("status", f"SSH-Verbindung hergestellt ({t.remote_version}).")
        return start

    def trennen(self) -> None:
        t, self.t, self.sftp = self.t, None, None
        if t is not None:
            try:
                t.close()
            except Exception:  # noqa: BLE001
                pass

    hart_trennen = trennen

    def lebt(self) -> bool:
        return self.t is not None and self.t.is_active()

    def liste(self, pfad: str) -> list[Eintrag]:
        sftp = self._s()
        ergebnis = []
        for a in sftp.listdir_attr(pfad):
            name = a.filename
            if not name or name in (".", ".."):
                continue
            modus = a.st_mode or 0
            ordner = stat.S_ISDIR(modus)
            if stat.S_ISLNK(modus):
                try:
                    ordner = stat.S_ISDIR(sftp.stat(Pfad.verbinde(pfad, name)).st_mode or 0)
                except OSError:
                    ordner = False
            ergebnis.append(Eintrag(name, ordner, 0 if ordner else int(a.st_size or 0), int(a.st_mtime or 0) * 1000))
        return ergebnis

    def groesse(self, pfad: str) -> int:
        try:
            return int(self._s().stat(pfad).st_size or 0)
        except OSError:
            return -1

    def ordner_anlegen(self, pfad: str) -> None:
        sftp = self._s()
        try:
            if stat.S_ISDIR(sftp.stat(pfad).st_mode or 0):
                return
        except OSError:
            pass
        sftp.mkdir(pfad)

    def loeschen(self, pfad: str, ordner: bool) -> None:
        sftp = self._s()
        if ordner:
            try:
                ordner = stat.S_ISDIR(sftp.lstat(pfad).st_mode or 0)   # Verknüpfungen selbst löschen, nicht ihr Ziel
            except OSError:
                pass
        if not ordner:
            sftp.remove(pfad)
            return
        for kind in self.liste(pfad):
            self.loeschen(Pfad.verbinde(pfad, kind.name), kind.ordner)
        sftp.rmdir(pfad)

    def umbenennen(self, von: str, nach: str) -> None:
        self._s().rename(von, nach)

    def herunterladen(self, fern: str, ab: int, schreiben: Callable[[bytes], None]) -> None:
        with self._s().open(fern, "rb") as f:
            if ab:
                f.seek(ab)
            f.prefetch()
            while True:
                block = f.read(65536)
                if not block:
                    break
                schreiben(block)

    def hochladen(self, datei: BinaryIO, fern: str, ab: int, gemeldet: Callable[[int], None]) -> None:
        with self._s().open(fern, "r+b" if ab else "wb") as f:
            f.set_pipelined(True)
            if ab:
                f.seek(ab)
            while True:
                block = datei.read(32768)
                if not block:
                    break
                f.write(block)
                gemeldet(len(block))


def neue_verbindung(profil: Serverprofil, laut: bool, log: Log):
    return SftpVerbindung(profil, log) if profil.protokoll == "SFTP" else FtpVerbindung(profil, laut, log)
