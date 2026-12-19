# Externe Studio-Sicherung auf Beagle

Die bestehende tägliche PostgreSQL-Sicherung bleibt auf Dorfspy. Beagle zieht
um 04:25 Uhr Berliner Zeit mit bis zu fünf Minuten Streuung die jüngste
abgeschlossene Sicherung. Der Timer holt einen verpassten Termin nach.
Bei Fehlern versucht der Dienst es bis zu dreimal nach jeweils 30 Minuten
erneut. Ein älterer Stand wird bei einer fehlgeschlagenen Übertragung
weder ersetzt noch als frische Sicherung gemeldet.

## Grenzen und Voraussetzungen

- Ausschließlich der bestehende SSH-Alias `dorfspy`, mit fest geprüftem
  Hostschlüssel, ohne Passwortdialog oder Weiterleitung von Agenten oder
  Ports. Der Alias muss aus der Beagle-Benutzersitzung ohne interaktive
  Anmeldung funktionieren. Der vorhandene SSH-Zugang muss den geprüften
  Lesehelfer als `zeitkante_studio` ausführen dürfen. Keine Erweiterung der
  Rechte. Kein zusätzlicher Dienst auf Dorfspy.
- Auf Beagle werden PostgreSQL-16-Client, System-Python 3, das bereits
  vorhandene Python-Modul `cryptography` und ein dauerhaft laufender
  systemd-Benutzermanager benötigt. Für die isolierte Probe wird zusätzlich
  der lokale PostgreSQL-Server benötigt. Die App-Venv bleibt unverändert.
- Gesichert wird die Datenbank mit Release-Kennung, App-Version,
  Migrationsnamen und SHA-256 der SQL-Dateien. Der Abruf erfasst weder
  Zugangsdaten noch Vorschaudateien oder private Mediendateien. Das genaue
  Release und seine Abhängigkeiten separat verfügbar halten.
- Der Datenstrom wird per SSH geschützt. Die lokale Kopie nutzt AES-256-GCM
  mit einem eigenen zufälligen Schlüssel unter
  `~/.config/zeitkante-studio/offsite.key` (0600). Die Kopien liegen unter
  `~/.local/state/zeitkante-studio/offsite/` (0700, Dateien 0600). Bei Verlust
  des Schlüssels sind die Kopien nicht wiederherstellbar. Einen gesonderten
  geschützten Schlüsselverwahrort nur nach Freigabe verwenden. Ein Zugriff
  auf das gesamte Beagle-Benutzerkonto umfasst auch den lokalen Schlüssel.
- Höchstens 64 MiB pro Dump. Der Transfer verarbeitet Klartext im
  Arbeitsspeicher, die Empfängerseite schreibt im Regelbetrieb ausschließlich
  verschlüsselte Kopien. Keine automatische Löschung, Rotation oder
  Speicherung bei Dritten. Speicherplatz und Aufbewahrung separat prüfen.

## Einrichtung auf Beagle

Aus dem geprüften Verzeichnis mit diesen Dateien als Benutzer ausführen.
Bei vorhandener Installation zuerst deren Stand und Dienstzustand prüfen.
Die Schlüsselanlage ist ausschließlich für die Ersteinrichtung vorgesehen.

```bash
umask 077
app="$HOME/.local/lib/zeitkante-studio"
units="$HOME/.config/systemd/user"
install -d -m 0700 "$app"
mkdir -p "$units"
install -m 0600 offsite.py offsite_source.py "$app/"
install -m 0600 zeitkante-studio-offsite.service zeitkante-studio-offsite.timer "$units/"
systemd-analyze --user verify "$units/zeitkante-studio-offsite."{service,timer}
systemctl --user daemon-reload
/usr/bin/python3 -I -B "$app/offsite.py" init-key
systemctl --user start zeitkante-studio-offsite.service
systemctl --user show zeitkante-studio-offsite.service -p Result -p ExecMainStatus
```

Der Schlüssel wird nie überschrieben. Fehlt er bei vorhandenen Kopien,
bricht die Einrichtung ab. Vor dem Aktivieren die erste Kopie entschlüsselt
prüfen und isoliert wiederherstellen. Erst nach bestandener Probe den Timer
aktivieren und seinen nächsten Termin kontrollieren.

```bash
systemctl --user enable --now zeitkante-studio-offsite.timer
systemctl --user list-timers --all zeitkante-studio-offsite.timer
```

## Betriebsprüfung und Rückweg

Die Quelle hält während des Lesens eine geteilte Sperre auf der vorhandenen
Backup-Lockdatei. Pro Lauf wird nur der neueste Dump akzeptiert. Ist er
älter als 23 Stunden, stammt er von vor dem Dienststart, stimmen Prüfsumme,
Prozessverzeichnis oder Migrationsstand nicht überein oder läuft ein
Releasewechsel, bricht der Abruf ab. Nach einem Upgrade zuerst eine frische
lokale Studio-Sicherung erzeugen. Danach den Beagle-Dienst erneut starten.
Auf einen älteren Dump wird bei einem Fehler nicht still ausgewichen.

Der Empfänger liest die Archivabschnitte mit `pg_restore` ohne Datenbankzugriff,
vergleicht die Migrationen im Dump mit dem Release und prüft nach dem
Schreiben die gespeicherten verschlüsselten Bytes. Bei einem zweiten Abruf
derselben Sicherung muss die vorhandene Datei vollständig übereinstimmen.
Kontrolle über `systemctl --user show zeitkante-studio-offsite.service -p Result -p ExecMainStatus`
und `journalctl --user -u zeitkante-studio-offsite.service -n 10`. Den
Zeitstempel der letzten erfolgreichen Kopie mit dem erwarteten lokalen
Sicherungstermin abgleichen. Ein aktiver Timer allein ist kein Restore-Nachweis.

Für die Wiederherstellung `DATEI` auf den Dateinamen der geprüften Kopie
setzen, ohne Verzeichnis. Ausschließlich der folgende bewusste Entpackschritt
erzeugt eine Klartextkopie in einem neuen privaten Unterverzeichnis.

```bash
app="$HOME/.local/lib/zeitkante-studio"
/usr/bin/python3 -I -B "$app/offsite.py" verify "$DATEI"
/usr/bin/python3 -I -B "$app/offsite.py" unpack "$DATEI"
```

Das ausgegebene Verzeichnis enthält `release.json`, den Dump und die zugehörige
Prüfsummendatei. Im angegebenen Release die SHA-256-Werte der Migrationen
mit `release.json` vergleichen. Aus dem geprüften Release zuerst
`deploy/restore-check.sh "$DUMP"` mit absolutem Dumppfad ausführen.
Für die gekoppelte Rückkehrprobe `deploy/rehearse-upgrade.sh "$ALT" "$NEU" "$DUMP"`
gemäß Betriebsanleitung einsetzen. Eine Probe ersetzt keine Erlaubnis zur
Umschaltung. Die entpackte Arbeitskopie nach der Prüfung kontrolliert
entfernen. Zum Pausieren nur `systemctl --user disable --now zeitkante-studio-offsite.timer`
verwenden. Vorhandene Kopien und Schlüssel erhalten.

## Isolierte Tests

Im Verzeichnis dieser Dateien `/usr/bin/python3 -B -m unittest -v check_offsite.py`
als normaler Benutzer ausführen. Die Tests ersetzen den SSH-Abruf durch einen
künstlichen Datenstrom, starten einen temporären PostgreSQL-Cluster ohne
TCP und stellen den entschlüsselten Dump in einer getrennten Datenbank
wieder her. Die Testschlüssel und Daten liegen ausschließlich in privaten
Wegwerfverzeichnissen.
