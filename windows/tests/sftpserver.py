"""Kleiner SFTP-Server nur für die Tests (paramiko)."""
from __future__ import annotations

import os
import posixpath
import socket
import threading
from pathlib import Path

import paramiko
from paramiko import SFTP_OK, SFTPAttributes, SFTPHandle, SFTPServer, SFTPServerInterface


class _Anmeldung(paramiko.ServerInterface):
    def __init__(self, benutzer, passwort):
        self.benutzer, self.passwort = benutzer, passwort

    def check_auth_password(self, username, password):
        ok = username == self.benutzer and password == self.passwort
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def get_allowed_auths(self, username):
        return "password"


class _Griff(SFTPHandle):
    def stat(self):
        try:
            return SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except OSError as e:
            return SFTPServer.convert_errno(e.errno)

    def chattr(self, attr):
        return SFTP_OK


def _dateien(wurzel: Path):
    class Dateien(SFTPServerInterface):
        def canonicalize(self, path):
            return "/" + posixpath.normpath("/" + path).lstrip("/")

        def _echt(self, path) -> str:
            return str(wurzel.joinpath(*[t for t in self.canonicalize(path).split("/") if t]))

        def list_folder(self, path):
            echt = self._echt(path)
            try:
                ergebnis = []
                for name in os.listdir(echt):
                    a = SFTPAttributes.from_stat(os.stat(os.path.join(echt, name)))
                    a.filename = name
                    ergebnis.append(a)
                return ergebnis
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)

        def stat(self, path):
            try:
                return SFTPAttributes.from_stat(os.stat(self._echt(path)))
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)

        lstat = stat

        def open(self, path, flags, attr):
            echt = self._echt(path)
            try:
                fd = os.open(echt, flags | getattr(os, "O_BINARY", 0), 0o666)
                if flags & os.O_WRONLY:
                    modus = "ab" if flags & os.O_APPEND else "wb"
                elif flags & os.O_RDWR:
                    modus = "a+b" if flags & os.O_APPEND else "r+b"
                else:
                    modus = "rb"
                f = os.fdopen(fd, modus)
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)
            griff = _Griff(flags)
            griff.filename, griff.readfile, griff.writefile = echt, f, f
            return griff

        def remove(self, path):
            try:
                os.remove(self._echt(path))
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)
            return SFTP_OK

        def rename(self, oldpath, newpath):
            try:
                os.rename(self._echt(oldpath), self._echt(newpath))
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)
            return SFTP_OK

        def mkdir(self, path, attr):
            try:
                os.mkdir(self._echt(path))
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)
            return SFTP_OK

        def rmdir(self, path):
            try:
                os.rmdir(self._echt(path))
            except OSError as e:
                return SFTPServer.convert_errno(e.errno)
            return SFTP_OK

        def chattr(self, path, attr):
            return SFTP_OK

    return Dateien


class SftpTestserver:
    def __init__(self, wurzel: Path, benutzer="tester", passwort="geheim"):
        self.wurzel, self.benutzer, self.passwort = Path(wurzel), benutzer, passwort
        self.schluessel = paramiko.RSAKey.generate(2048)
        self.horcher = socket.socket()
        self.horcher.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.horcher.bind(("127.0.0.1", 0))
        self.horcher.listen(8)
        self.port = self.horcher.getsockname()[1]
        self.leitungen = []
        threading.Thread(target=self._annehmen, daemon=True).start()

    def neuer_schluessel(self):
        self.schluessel = paramiko.RSAKey.generate(2048)

    def stoppen(self):
        try:
            self.horcher.close()
        except OSError:
            pass
        for t in self.leitungen:
            try:
                t.close()
            except Exception:  # noqa: BLE001
                pass

    def _annehmen(self):
        while True:
            try:
                sock, _ = self.horcher.accept()
            except OSError:
                return
            try:
                t = paramiko.Transport(sock)
                t.add_server_key(self.schluessel)
                t.set_subsystem_handler("sftp", SFTPServer, _dateien(self.wurzel))
                t.start_server(server=_Anmeldung(self.benutzer, self.passwort))
                # Den Kanal nicht mit accept() abholen: die Leitung hält ihn sonst nur schwach fest und er schließt sich sofort
                self.leitungen.append(t)
            except Exception:  # noqa: BLE001
                pass
