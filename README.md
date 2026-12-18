# Datenfähre

Dateien zwischen Android-Gerät und Server übertragen – per FTP, FTP über TLS (explizit und implizit) und SFTP.
Aufbau wie ein klassischer Desktop-Client: Werkzeugleiste, Schnellverbindung, Nachrichtenprotokoll,
lokale Ansicht und Server-Ansicht, darunter die Warteschlange.

## Bedienung

- **Antippen** wählt Einträge aus (mehrere möglich), **Doppeltippen** öffnet ein Verzeichnis oder überträgt die Datei,
  **langes Drücken** öffnet das Kontextmenü (Hochladen/Herunterladen, Zur Warteschlange hinzufügen, Verzeichnis erstellen,
  Umbenennen, Löschen, Aktualisieren).
- **Schnellverbindung**: `sftp://host`, `ftp://host` (unverschlüsselt), `ftps://host` (implizites TLS), `ftpes://host` (explizites TLS).
  Ohne Angabe: Port 22 bedeutet SFTP, sonst FTP über TLS.
- **Gespeicherte Server**: Die Schnellverbindung legt Zugangsdaten nach erfolgreicher Anmeldung im Servermanager ab
  (abschaltbar über den Pfeil neben „Verbinden“); derselbe Pfeil listet die gespeicherten Server zum direkten Verbinden.
  Passwörter liegen verschlüsselt im Android-Schlüsselspeicher.
- **Warteschlange**: Reiter für offene, fehlgeschlagene und erfolgreiche Übertragungen; langes Drücken für Abarbeiten,
  Anhalten, Erneut versuchen und Leeren. Übertragungen laufen im Hintergrund weiter.
- Unbekannte Zertifikate und Serverschlüssel werden mit Fingerabdruck zur Bestätigung vorgelegt und danach gemerkt.

## Windows

Dasselbe Programm für Windows 10 und 11 liegt unter `windows/`: Menüleiste, Werkzeugleiste, Schnellverbindung,
Nachrichtenprotokoll, lokale Ansicht und Server-Ansicht nebeneinander, Warteschlange. Bedienung mit Maus und Tastatur:
Doppelklick öffnet oder überträgt, Rechtsklick öffnet das Kontextmenü, Strg/Umschalt wählt mehrere Einträge,
Ziehen von einem Fenster ins andere überträgt, Entf löscht (lokal in den Papierkorb), F2 benennt um, F5 aktualisiert.
Passwörter liegen mit dem Windows-Datenschutz (DPAPI) verschlüsselt unter `%APPDATA%\Datenfaehre`.

```
windows/datenfaehre/
  modell.py       Datentypen, Pfad- und Formatierungshilfen, Schnellverbindung
  verbindung.py   FTP/FTPS (ftplib) und SFTP (paramiko), Zertifikats- und Schlüsselprüfung
  werk.py         Zustand und Abläufe: Verbindung, beide Dateiansichten, Warteschlange, Profile
  server.py       lokaler Server (nur 127.0.0.1) zwischen Programm und Oberfläche
  system.py       Windows-Eigenes: DPAPI, Papierkorb, Laufwerke, bekannte Ordner
  app.py          Programmfenster (pywebview / Edge WebView2), Selbsttest
windows/ui/       Oberfläche (HTML, CSS, JavaScript)
windows/tests/    Tests gegen eingebaute FTP-, FTPS- und SFTP-Testserver; ui_vorschau.py bedient die Oberfläche im Browser
```

Tests lokal: `python -m unittest discover -s windows/tests` (SFTP-Tests laufen nur mit installiertem paramiko).
Oberfläche ansehen: `python windows/tests/ui_vorschau.py <ordner>` (braucht playwright).

## Aufbau (Android)

```
android/app/src/main/java/de/honeybalecta/datenfaehre/
  Modell.kt       Datentypen, Pfad- und Formatierungshilfen, Schnellverbindung
  Verbindung.kt   FTP/FTPS (Apache Commons Net) und SFTP (JSch), Zertifikats- und Schlüsselprüfung
  Tresor.kt       Serverprofile, Passwörter verschlüsselt
  Werk.kt         Zustand und Abläufe: Verbindung, beide Dateiansichten, Warteschlange
  Dienst.kt       Vordergrunddienst für laufende Übertragungen
  ui/             Oberfläche (Compose)
```

## Bauen

Alles läuft über GitHub Actions; jede Änderung unter `android/` auf `main` baut neu und legt die APK im Release
`v<version.txt>` ab. Signiert wird mit dem festen Schlüssel `android/keystore/release.p12`; das Passwort steht im
Secret `ANDROID_KEYSTORE_PASSWORD`. Log jedes Laufs: Zweig `ci-log-android`.

Windows: jede Änderung unter `windows/` baut den Installer `Datenfaehre-Setup-<windows/version.txt>.exe` (PyInstaller,
Inno Setup, Installation pro Benutzer:in ohne Adminrechte) und legt ihn im Release `windows-v<version>` ab. Der Lauf
führt vorher die Tests und einen Selbsttest des gebauten Programms aus, installiert es und fotografiert das Fenster;
Bericht und Foto: Zweig `ci-log-windows`.
