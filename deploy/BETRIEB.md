# Betrieb von Zeitkante Studio auf Dorfspy

Stand der Zielprüfung (19.12.2026): Caddy 2.6.2, PostgreSQL 16, Python 3.12. Zielname
studio.dorfspy.de löst bereits zur öffentlichen IPv4 des bestehenden Dorfspy
auf. Vor jeder Freischaltung Server und DNS erneut abgleichen; kein IPv6
hinzufügen und keine weiteren Maschinen anlegen. Port 3277 ausschließlich
auf 127.0.0.1. Die Templates sind keine Nachweise einer Bereitstellung.

## Staging und Freischaltung

1. Einen geprüften Commit aus diesem Repository nach
   /opt/zeitkante-studio/releases/<commit> kopieren. Kein .git, keine lokalen
   Zugangsdaten, keine Messdaten im Paket. Installierte Dateien root-owned,
   Python-Venv aus der geprüften Versionsliste aufbauen. Python-Start über
   den Dienstbenutzer zeitkante_studio ohne interaktive Shell.
2. Getrennte Datenbank zeitkante_studio und gleichnamige normale Rolle ohne
   Superuser-/CreateDB-/CreateRole-Rechte; lokaler Socket mit Peer-Auth.
   DSN: postgresql:///zeitkante_studio?host=/var/run/postgresql. Keine
   Anpassungen des globalen PostgreSQL-Zugangs. Zugriff auf die neue
   Datenbank für PUBLIC entziehen. Migration aus genau diesem Release.
3. Root-only /etc/zeitkante-studio/studio.env (0600) mit DATABASE_URL,
   STUDIO_MODE=live, STUDIO_ADMIN_USER, STUDIO_ADMIN_PASSWORD und getrennt
   generierten STUDIO_READ_TOKEN sowie STUDIO_WRITE_TOKEN. Mindestens 32
   Zufallsbytes pro Geheimnis. Admin-Zugang geschützt einrichten, keine
   offene Registrierung. Symbollink current erst nach erfolgreicher
   Staging-Prüfung atomar umstellen.
4. App intern starten und 401 für unangemeldete Aufrufe, getrennte Token,
   private Dokumentation, Import und Ausfallszenarien prüfen. Service
   nicht auf 0.0.0.0 binden. Mit echtem Datensatz dieselben IDs und
   Einzelmetriken über API und Dashboard abgleichen. Nur synthetische
   Datensätze in einer als test markierten separaten Datenbank.
5. Vor Proxy-Wechsel vorhandene Konfiguration sichern und Hash und
   Erreichbarkeit betroffener Dienste erfassen. Nur einen dedizierten
   Caddy-Import für studio.dorfspy.de ergänzen. Die Kandidatenkonfiguration
   erst validieren, dann atomar ersetzen und Caddy reload (kein Neustart).
   Prüfen: HTTP nach HTTPS, gültiges Zertifikat, externe 401 für API und
   Dokumentation, autorisierter Produktionsclient sowie unveränderte
   Erreichbarkeit vorhandener Dorfspy-Dienste. Keine Browsercookies auf
   den Server kopieren. Das System sendet keine Posts, Antworten oder Likes.
6. Erst nach Replay, Snapshot-Zuordnung, Exportprüfung und isoliertem
   Restore den Release melden. Fehlende Plattformfelder bleiben null.
   Ein gemessener Datenstand ist nicht gleich Abrufzeit; keine historischen
   Messungen rekonstruieren.

## Sicherung, Wiederherstellung und Rückweg

Die Backup-Unit schreibt als Dienstbenutzer in ein nur ihm zugängliches
Verzeichnis. Das Backup-Skript validiert das PostgreSQL-Archiv und legt
eine SHA-256-Prüfsumme bei. Die Wiederherstellungsprobe läuft als
unprivilegierter Benutzer in einem separaten Wegwerf-Cluster ohne
TCP-Listener. Sie übernimmt niemals den Live-Datenbanknamen. Nur ein
autorisiertes Backup mit passender Prüfsumme verwenden. Der tägliche Timer
ist erst nach nachgewiesener erster erfolgreicher Sicherung und Probe
betriebsbereit. Geschützte externe Kopie und automatische Aufbewahrung
müssen getrennt eingerichtet und geprüft werden; nur lokale Sicherung
ist kein Nachweis einer externen Kopie.

### Generalprobe vor dem Releasewechsel

1. Schreibende Clients und Importe während des Wechsels anhalten. Aktuelles
   Symlink-Ziel und Commit sichern. Die vorherige App einschließlich Venv
   sowie das neue Release mit eigener Venv müssen getrennt vorliegen.
2. Mit `systemctl start zeitkante-studio-backup.service` eine frische
   Sicherung auslösen, Erfolg und Zeit prüfen. Genau diesen Dump mit seiner
   Prüfsummendatei für Probe und Rückweg aufbewahren. Die folgenden Variablen
   bezeichnen ausschließlich Pfade. `NEU` und `DUMP` auf das vorbereitete
   Release und die soeben erzeugte Sicherungsdatei setzen.

   ```bash
   ALT="$(readlink -e /opt/zeitkante-studio/current)"
   runuser -u zeitkante_studio -- "$NEU/deploy/rehearse-upgrade.sh" \
     "$ALT" "$NEU" "$DUMP"
   ```

3. Die Probe prüft den Dateinamen und die SHA-256-Summe. In einem temporären
   PostgreSQL-Cluster ohne TCP arbeitet die App als regulärer Datenbankbesitzer
   ohne Sonderrechte. Der erste Restore wird mit dem alten Release gelesen,
   mit dem Kandidaten migriert und nach Neustart erneut geprüft. Die Probe
   vergleicht Datensätze einschließlich IDs, Zeitstempeln und Messwerten,
   prüft die Berliner Kalendertage aus Migration 003 sowie anonymen Zugriff,
   Health, Archiv und gegebenenfalls Beitragseinzelansicht. Ein zweiter
   Restore aus demselben Dump muss wieder mit dem vorigen Release laufen.
   Beide Anwendungen verwenden nur private Unix-Sockets und flüchtige
   Testzugänge. Der im Dump gespeicherte Betriebsmodus bleibt unverändert.
   Bei einem Fehler den Wechsel abbrechen. Die Probe schaltet nichts frei.
4. Damit der geprüfte Stand bis zur Migration erhalten bleibt, vor dem
   Wechsel auch neue Briefing-Abrufe ausschließen. Sie können einen
   Briefing-Datensatz anlegen. Bei zwischenzeitlichen Änderungen erneut
   sichern und prüfen. Für den Wechsel ausschließlich `zeitkante-studio`
   stoppen, `current` über einen temporären Symlink und `mv -T` atomar
   ersetzen und den Dienst starten. Für ein reines App-Upgrade bleibt Caddy
   unverändert. Zugriffe und Datenbestand vor Freigabe prüfen.

### Gekoppelter Rückweg bei fehlgeschlagener Freischaltung

Die App 0.1.0 kann Veröffentlichungen mit reiner Tagespräzision nicht
verarbeiten. Nach Migration 003 daher App und Datenbank zusammen zurücksetzen.
Auch Migration 004 benötigt diese Probe. Zwei leere Kalenderfelder alter
Messwerte bleiben beim Inhaltsvergleich neutral. Für bereits vorhandene
Kalenderintervalle werden beide Tage mitgeprüft. Ein älteres Release kann
diese Intervalle nicht korrekt auswerten. Die erfolgreiche Probe erteilt
keine Freigabe zum Verwerfen neuer Daten.

1. Nur `zeitkante-studio` stoppen und die Schreibpause beibehalten. Den
   fehlgeschlagenen Stand separat sichern. Sind seit dem geprüften Dump
   neue Daten entstanden, vor dem Umschalten deren Erhalt klären und
   verifizieren. Den migrierten Datenbestand unangetastet lassen.
2. Die geprüfte alte Sicherung nochmals mit der Prüfsumme abgleichen.
   Unter einem freien Namen eine separate Datenbank mit Eigentümer
   `zeitkante_studio` anlegen und PUBLIC den Zugriff entziehen. Als
   Dienstbenutzer über den lokalen Socket mit
   `pg_restore --exit-on-error --no-owner --no-acl --dbname="$ZIEL" "$DUMP"`
   einspielen. Niemals `--clean` gegen die bisherige Datenbank verwenden.
   Migrationsstand, Identitäten, Zeiten und Zählwerte mit dem geprüften
   Restore abgleichen.
3. Bei gestopptem Dienst als Datenbankadministrator die bisherige
   Studio-Datenbank unter einem freien Quarantänenamen erhalten und die
   geprüfte Wiederherstellung auf `zeitkante_studio` umbenennen. Bei
   offenen Verbindungen abbrechen und deren Herkunft prüfen. Scheitert
   die zweite Umbenennung, zuerst die erste zurücknehmen und den Dienst
   gestoppt lassen. Die DSN und die Zuordnung des Backup-Timers bleiben
   dadurch erhalten. `current` atomar auf das protokollierte alte Release
   zurücksetzen, dann ausschließlich den Studio-Dienst starten.
4. Alte Version, Anmeldung, anonymen 401, Lese- und Schreibtrennung, Archiv,
   Messungen und Sicherung erneut prüfen. Erst danach die Schreibpause
   aufheben. Zeitpunkt, Release-Paar, Sicherungskennung, Prüfergebnis und
   Rückwegentscheidung ohne Geheimnisse protokollieren.

## Status und Geheimnisse

Live- und Testumgebung verwenden getrennte Datenbanken und Zugangsdaten.
HTTPS-Diensttoken bleiben außerhalb des Git-Verzeichnisses. Nie rohe
Zugangsdaten als Prozessargument, URL oder Protokoll ausgeben. Admin- oder
Diensttoken rotieren durch atomaren Austausch der geschützten Konfiguration
und kontrollierten Neustart nur dieses Dienstes. Caddy zeichnet
keine HTTP-Zugriffsdaten für diesen Host auf; systemd begrenzt lokale
Fehlerausgaben. Keine Benutzer- oder Sitzungsdaten von Fremdplattformen
als Export sichern.

## Private Bildvorschauen

Die Anwendung ruft keine fremden Bilder ab. Das separate Werkzeug
`tools/prepare_previews.py` verarbeitet außerhalb des Webdienstes eine
autorisierte Archivliste (`videos` oder `items`) und optional einen privaten
Metricool-Bericht mit TKPO03, TKPO04 und TKPO22. Berichte, signierte Adressen
und Medien ausschließlich in geschützten Verzeichnissen außerhalb des
Repositories halten. Das Werkzeug benötigt lokal FFmpeg und Python 3.12.

```bash
umask 077
python3 tools/prepare_previews.py --archive "$ARCHIV" --metricool "$COVERBERICHT" --output "$PRIVAT/previews"
```

Für abgelaufene TikTok-Video-Cover kann `--refresh-tiktok` die öffentliche
Originalseite lesen. Erst nach Übereinstimmung von Autor und ID kommt ein
Abruf von einem der zwei erlaubten TikTok-Bildhosts infrage. Fotos verwenden
das geprüfte Cover des Berichts. YouTube nutzt die feste Bildadresse der
Archiv-ID. Keine Cookies, Weiterleitungen oder Anmeldung bei Bildabrufen.
Ein fehlgeschlagener Abruf liefert Exitcode 1, erfolgreiche Einzelbilder
liegen weiterhin im Ziel. Vor der Übernahme die Zuordnung und Nutzbarkeit
prüfen. Keine Bilder aus ähnlich benannten Exporten ergänzen.

JPEGs getrennt vom Release nach `/var/lib/zeitkante-studio/previews`
übertragen, Dienstbenutzer als Eigentümer, Verzeichnis 0700 und Dateien
0600. Dateiname `<plattform>-<plattform-id>.jpg`. In Testumgebungen
`STUDIO_PREVIEW_DIR` auf einen getrennten absoluten Pfad setzen. Der Dienst
folgt keinen Symlinks. Bei Widerruf das betreffende Bild entfernen und
erneuten Import ausschließen. Der Datenbankdump enthält keine Bilder.

## Browserabnahme

`tests/browser-dashboard.cjs` benötigt Node, Playwright und Chromium.
`STUDIO_BROWSER_URL` bezeichnet entweder den isolierten Server auf
127.0.0.1 oder den privaten HTTPS-Host. `STUDIO_BROWSER_AUTH_FILE` ist der
Pfad zu einer privaten Datei (0600) mit URL, Benutzer und Passwort auf
drei Zeilen. Die Anmeldedaten bleiben auf den angegebenen Ursprung
beschränkt. Optional gibt `PW` den installierten Playwright-Modulpfad an.

Der Test erwartet einen Archivbestand mit TikTok-Video, Foto, lokaler
Vorschau, verlinkter Themenquelle und offener Followerquote nach 24 Stunden.
Er prüft die Originalziele einschließlich ID im Browser ohne externe
Navigation ins Netz. Die tatsächliche Erreichbarkeit separat ohne
Studio-Zugangsdaten prüfen. Bildfehler und der HTTP-Fehler werden nur im
Testbrowser simuliert. Synthetische Inhalte gehören in eine eigene
Testdatenbank. Keine echten Medien oder HTML-Antworten in Testprotokollen.

## Zusätzliche Betriebsprüfung ab 0.3.0

- [Externe Sicherung](offsite/EXTERNE-SICHERUNG.md) beschreibt den geschützten täglichen Abruf auf einer getrennten Maschine, die Wiederherstellung und das Abschalten. Der Timer gehört ausschließlich zum Studio. Keine Plattformanmeldung oder Diensttoken werden benötigt.
- [Quellenrechte](QUELLENRECHTE.md) beschreibt die Importsperren, den Widerruf beim Anbieter sowie die getrennte Prüfung der Aufbewahrung. Die Sperrdatei muss unabhängig von Release und Datenbank geschützt bleiben. Nach dem Wechsel den erwarteten Zustand je Quelle über die authentifizierte Coverage-API prüfen.
- Migration 005 fügt zwei Tabellen für anonymisierte Zuschauerfragen und deren Beitragsbezug hinzu. Die Rückwegprobe vergleicht auch die dort gespeicherten Zeilen. Beim Übergang von 004 müssen die neuen Tabellen leer sein. Die ausgelieferte Version und der Zeitpunkt der ersten Aufnahme einer Frage sind getrennt zu dokumentieren.
- Nach jedem Wechsel eine frische Sicherung mit dem laufenden Release erzeugen, die externe Kopie mit den Migrationsdateien abgleichen und die Wiederherstellung ausschließlich isoliert testen. Erst danach redaktionelle Daten einspielen. Bei neu entstandenen Daten ist der frühere Dump allein kein verlustfreier Rückweg.

## Optionale OpenRouter-Redaktionshilfe

Standard ist aus. Der zentrale Studio-Dienst kann die Funktion unabhängig von
allen Mess-, Import- und Produktionsabläufen aktivieren. Verwende nur
einen für dieses Projekt vorgesehenen, auf Anbieterseite möglichst niedrig
limitierten Schlüssel. Den Schlüssel als eigene reguläre Datei mit 0400 oder
0600 außerhalb des Repositories und außerhalb des Webroots hinterlegen. Der
Dienstbenutzer muss sie lesen können. Niemals Schlüssel in die Unit, das
Repository, Befehlsargumente, Build-Artefakte, Diagnose oder Logs übernehmen.

In der geschützten Dienstkonfiguration werden nur Schalter und Pfad gesetzt:

```ini
STUDIO_OPENROUTER_ENABLED=1
STUDIO_OPENROUTER_MODEL=<ein explizit geprüftes Modell>
STUDIO_OPENROUTER_PROVIDER=auto
# alternativ: ein explizit geprüfter Anbieter-Slug
STUDIO_OPENROUTER_API_KEY_FILE=<absoluter Pfad zur geschützten Schlüsseldatei>
```

Der Browser bleibt schreibgeschützt. Produktionsclient mit Schreibdienstkonto
und für jeden Aufruf die öffentliche Primärquelle ausdrücklich bestätigen.
Bei `auto` wählt OpenRouter eine geeignete Route für das feste Modell ohne
regionale Vorgabe. Preise und Datenschutzfilter bleiben gleich. Kein
automatischer Start, kein Fallback nach einem Fehler, keine Wiederholung bei
Provider-Fehler. Die serverseitige Grenze von sechs versuchten Requests in
24 Stunden zählt auch fehlgeschlagene Provider-Aufrufe. Provider-Preisfilter
ersetzen keine Abrechnungsgarantie. Keine privaten Zuschauer- oder Messdaten.

Prüfreihenfolge: Rollen und Off-Zustand gegen isolierte Datenbank, passendes
Release-Upgrade samt Rückweg, Status der konfigurierten Instanz, erst dann
ein einzelner realer Aufruf. Der sichtbare Status „konfiguriert“ bestätigt
keine Anbieter-Erreichbarkeit oder Gültigkeit des Schlüssels. Bei Fehler
die Aktivierung zurücknehmen, vorhandene Produktion und Messungen weiterlaufen
lassen und keine zweite Rechnung durch eine automatische Wiederholung erzeugen.

Eine fest ausgewählte Flex-Route benötigt gemäß [OpenRouter-Routing](https://openrouter.ai/blog/insights/model-routing/) gegebenenfalls den Modellzusatz `:floor`. Bei einem festen Anbieter hebt der Zusatz dessen Bindung nicht auf. Zero Data Retention und Preisfilter bleiben in beiden Betriebsarten aktiv.
