# Hinweise für Claude

- Oberfläche bewusst im klassischen Desktop-Aufbau (Werkzeugleiste, Schnellverbindung, Nachrichtenprotokoll, lokal/Server,
  Warteschlange mit drei Reitern), helle graue Flächen, blaue Auswahl – Raphaels Wunsch. Seine Standardfarben
  (Anthrazit, Creme, Rot) gelten hier nur für das App-Symbol.
- Sprache der Oberfläche: Deutsch, gegendert mit Doppelpunkt.
- Builds laufen nur über GitHub Actions (Log im Zweig `ci-log-android`). `versionCode = github.run_number`, fester
  Signaturschlüssel – sonst scheitern Updates.
- Änderungen sammeln und gebündelt pushen (Actions-Minuten).
- Aufnahme in „Honeys Werkstatt“ (`katalog.json` dort) nur nach Rückfrage. Paket: `de.honeybalecta.datenfaehre`,
  APK-Name `Datenfaehre-<version>.apk`.
- Windows-Fassung unter `windows/` (Python, pywebview, Installer per Inno Setup, AppId `{089C6663-5C54-4A34-B8D1-9A9C23AF9343}`,
  `Datenfaehre.exe`, Installer `Datenfaehre-Setup-<version>.exe`, Release `windows-v<windows/version.txt>`). Android und
  Windows haben getrennte Versionsdateien und getrennte Workflows; Änderungen an `tools/` oder `version.txt` lösen den
  Android-Build aus. Log: Zweig `ci-log-windows` (mit Bildschirmfoto des Fensters).
- Funktionen möglichst in beiden Fassungen gleich halten.
