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

Vor Upgrade zusätzlich eine frische geprüfte Sicherung und vorige App-Version
behalten. Falls die Bereitstellung scheitert, nur den neuen Caddy-Import
entfernen bzw. die vorigen Dateien wieder einsetzen und validiert reloaden.
Bei kompatiblem Datenstand das vorige Release über current reaktivieren.
Bei nicht kompatibler Migration vor einem Schnitt die Sicherung in eine
separate Datenbank wiederherstellen und prüfen; die laufende Datenbank
nicht überschreiben. Restore-Nachweis und Rollback-Freigabe getrennt halten.

## Status und Geheimnisse

Live- und Testumgebung verwenden getrennte Datenbanken und Zugangsdaten.
HTTPS-Diensttoken bleiben außerhalb des Git-Verzeichnisses. Nie rohe
Zugangsdaten als Prozessargument, URL oder Protokoll ausgeben. Admin- oder
Diensttoken rotieren durch atomaren Austausch der geschützten Konfiguration
und kontrollierten Neustart nur dieses Dienstes. Caddy zeichnet
keine HTTP-Zugriffsdaten für diesen Host auf; systemd begrenzt lokale
Fehlerausgaben. Keine Benutzer- oder Sitzungsdaten von Fremdplattformen
als Export sichern.
