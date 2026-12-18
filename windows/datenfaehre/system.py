"""Alles, was nur unter Windows geht: Verschlüsselung der Passwörter, Papierkorb, Laufwerke, bekannte Ordner.
Unter anderen Systemen gibt es einfache Entsprechungen (für Tests und Vorschau)."""
from __future__ import annotations

import base64
import ctypes
import os
import shutil
import string
import sys
import uuid
from pathlib import Path

WIN = sys.platform == "win32"
APP_NAME = "Datenfaehre"
AUMID = "honeybalecta.Datenfaehre"

if WIN:
    from ctypes import wintypes as wt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)


def daten_ordner() -> Path:
    eigen = os.environ.get("DATENFAEHRE_DATEN")
    if eigen:
        p = Path(eigen)
    elif WIN and os.environ.get("APPDATA"):
        p = Path(os.environ["APPDATA"]) / APP_NAME
    else:
        p = Path.home() / ".datenfaehre"
    p.mkdir(parents=True, exist_ok=True)
    return p


def meldung(text: str, titel: str = "Datenfähre") -> None:
    if WIN:
        user32.MessageBoxW(None, text, titel, 0x40)
    else:
        print(f"{titel}: {text}", file=sys.stderr)


def setze_app_id() -> None:
    if WIN:
        try:
            shell32.SetCurrentProcessExplicitAppUserModelID(AUMID)
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------- Passwörter (Windows-Datenschutz, DPAPI)

if WIN:
    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _dpapi(daten: bytes, entschluesseln: bool) -> bytes:
        puffer = ctypes.create_string_buffer(daten, len(daten))
        ein = _Blob(len(daten), ctypes.cast(puffer, ctypes.POINTER(ctypes.c_char)))
        aus = _Blob()
        fn = crypt32.CryptUnprotectData if entschluesseln else crypt32.CryptProtectData
        if not fn(ctypes.byref(ein), None, None, None, None, 0, ctypes.byref(aus)):
            raise OSError(ctypes.get_last_error(), "Windows-Datenschutz (DPAPI) fehlgeschlagen")
        try:
            return ctypes.string_at(aus.pbData, aus.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(aus.pbData, ctypes.c_void_p))

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p


def verschluesseln(klar: str) -> str:
    """Nur das angemeldete Windows-Konto kann den Wert wieder lesen."""
    if not klar:
        return ""
    roh = klar.encode("utf-8")
    if WIN:
        return "dpapi:" + base64.b64encode(_dpapi(roh, False)).decode("ascii")
    return "offen:" + base64.b64encode(roh).decode("ascii")   # nur Tests und Vorschau außerhalb von Windows


def entschluesseln(geheim: str) -> str:
    try:
        if geheim.startswith("dpapi:") and WIN:
            return _dpapi(base64.b64decode(geheim[6:]), True).decode("utf-8")
        if geheim.startswith("offen:"):
            return base64.b64decode(geheim[6:]).decode("utf-8")
    except Exception:  # noqa: BLE001
        pass
    return ""


# --------------------------------------------------------------------------- Dateien

if WIN:
    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND), ("wFunc", wt.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                    ("fFlags", wt.WORD), ("fAnyOperationsAborted", wt.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", ctypes.c_void_p)]


def papierkorb(pfad: str) -> None:
    """Verschiebt Datei oder Ordner in den Papierkorb (außerhalb von Windows: löscht)."""
    if WIN:
        puffer = ctypes.create_unicode_buffer(os.path.abspath(pfad) + "\0")   # Liste endet mit doppelter Null
        op = _SHFILEOPSTRUCTW()
        op.wFunc = 3                                   # FO_DELETE
        op.pFrom = ctypes.addressof(puffer)
        op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # ALLOWUNDO, NOCONFIRMATION, SILENT, NOERRORUI
        code = shell32.SHFileOperationW(ctypes.byref(op))
        if code != 0 or op.fAnyOperationsAborted:
            raise OSError(f"„{os.path.basename(pfad)}“ lässt sich nicht in den Papierkorb verschieben (Code {code})")
        return
    if os.path.isdir(pfad) and not os.path.islink(pfad):
        shutil.rmtree(pfad)
    else:
        os.remove(pfad)


def wach(an: bool) -> None:
    """Hält den Rechner wach, solange Übertragungen laufen (gilt für den aufrufenden Faden)."""
    if WIN:
        try:
            kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000000 | (0x00000001 if an else 0)))
        except Exception:  # noqa: BLE001
            pass


def versteckt(eintrag: os.DirEntry) -> bool:
    if eintrag.name.startswith("."):
        return True
    if WIN:
        try:
            return bool(eintrag.stat(follow_symlinks=False).st_file_attributes & 0x2)
        except OSError:
            return False
    return False


def laufwerke() -> list[str]:
    if not WIN:
        return ["/"]
    try:
        return list(os.listdrives())
    except Exception:  # noqa: BLE001
        return [f"{b}:\\" for b in string.ascii_uppercase if os.path.exists(f"{b}:\\")]


_ORDNER = [
    ("Desktop", "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Desktop"),
    ("Dokumente", "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Documents"),
    ("Downloads", "{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    ("Bilder", "{33E28130-4E1E-4676-835A-98395C3BC3BB}", "Pictures"),
    ("Videos", "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "Videos"),
    ("Musik", "{4BD8D571-6D19-48D3-BE97-422220080E43}", "Music"),
]


def _bekannt(guid: str, ersatz: str) -> Path:
    if WIN:
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_ubyte * 16)]
            g = GUID.from_buffer_copy(uuid.UUID(guid).bytes_le)
            p = ctypes.c_wchar_p()
            if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                try:
                    return Path(p.value)
                finally:
                    ole32.CoTaskMemFree(p)
        except Exception:  # noqa: BLE001
            pass
    return Path.home() / ersatz


def orte() -> list[tuple[str, str]]:
    """Schnellauswahl der lokalen Ansicht: eigene Ordner und Laufwerke."""
    liste = [("Eigener Ordner", str(Path.home()))]
    for titel, guid, ersatz in _ORDNER:
        p = _bekannt(guid, ersatz)
        if p.is_dir():
            liste.append((titel, str(p)))
    for lw in laufwerke():
        liste.append((lw, lw))
    return liste


def start_ordner() -> str:
    return str(Path.home())


def eltern(pfad: str) -> str:
    """Übergeordneter Ordner; über dem Laufwerk steht unter Windows die Laufwerksliste („“)."""
    if not pfad:
        return ""
    p = Path(pfad)
    if p.parent == p:
        return "" if WIN else pfad
    return str(p.parent)
