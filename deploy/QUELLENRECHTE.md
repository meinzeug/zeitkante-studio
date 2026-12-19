# Quellen widerrufen und Aufbewahrung prüfen

Die lokale Sperrliste kann Importe einschränken. Browser- und
Dienstrollen gelten weiterhin. Die Liste verleiht keine Rechte bei
Anbietern. Bereits gespeicherte Daten bleiben lesbar. Ein Widerruf beim
Anbieter, ein Lesestopp für vorhandene Daten und eine Löschung sind
eigene Maßnahmen.

## Einrichtung und Prüfung

Die optionale Variable `STUDIO_SOURCE_ACCESS_FILE` enthält den absoluten
Pfad einer privaten JSON-Datei außerhalb des Releases. Für den Live-Dienst
eignet sich ein eigenes Verzeichnis `/etc/zeitkante-studio-sources` mit
Eigentümer `root:zeitkante_studio` und Modus 0710. Alternativ ein privates
Verzeichnis des Dienstkontos mit Modus 0700 verwenden. Die Datei selbst
muss dem ausführenden Dienstkonto gehören und Modus 0600 haben. Sie enthält
weder Schlüssel noch personenbezogene Angaben. Keine Links verwenden.
Eine Testinstanz benötigt eine getrennte Datei mit `mode` gleich `test`.

Beispiel für einen ausdrücklich angeordneten Widerruf von YouTube Studio
und Metricool im Live-Betrieb

```json
{"mode":"live","blocked":["youtube_studio","metricool"]}
```

- `youtube` oder `tiktok` sperrt alle Importe der jeweiligen Plattform.
  Für einzelne Messquellen gelten `youtube_studio`, `youtube_analytics`,
  `youtube_data_api`, `tiktok_studio`, `tiktok_api`, `metricool`, `manual`
  und `csv`. Die Quelle einer Messung wird vom autorisierten Importeur
  angegeben. Die App kann eine absichtliche Falschdeklaration nicht erkennen.
- Fehlt eine eindeutige Herkunft, reicht eine mögliche gesperrte Quelle
  für den Stopp. Das betrifft Video- und Fotoimporte einschließlich CSV,
  Publikationsverknüpfungen, manuell oder per CSV gemeldete Messungen sowie
  Übernahme und Abschluss von Messaufträgen. Bei einer Sperre von Metricool
  gilt dieser Vorbehalt auf beiden Plattformen. Eine gemischte, betroffene
  Lieferung wird insgesamt abgewiesen.
- Ohne gesetzte Variable gelten die bisherigen Zugangsregeln. Eine leere
  Sperrliste hebt lokale Sperren auf. Bei einer eingestellten, aber
  fehlenden, unsicheren, ungültigen oder zum Betriebsmodus unpassenden
  Datei stoppen Importe mit HTTP 503. Eine ausdrückliche Sperre ergibt
  HTTP 403. Gesperrte Plattformen werden bei der Auftragsvergabe übersprungen.
- In der geschützten API liefert `GET /api/v1/coverage` je Plattform
  `unattributed_import_policy` und je Messquelle `import_policy`. Werte
  sind `unconfigured`, `not_blocked`, `blocked` und `configuration_error`.
  Der bisherige Importstatus ist davon unabhängig. Die Ansicht
  **Datenquellen** zeigt diese Trennung.

## Ablauf bei Widerruf

1. Betroffene Importe, manuelle Abrufe und Worker anhalten. Laufende
   Anfragen können die vor dem Widerruf eingelesene Einstellung verwenden.
   Bereits ausgegebene Aufträge lassen sich über die App allein nicht
   zurückholen. Bei einem sofort erforderlichen Stopp auch den Zugang
   beim Anbieter entziehen und die Verarbeitung laufender Aufträge prüfen.
2. Bestehende Sperren erhalten. Neue Datei im selben privaten Verzeichnis
   vollständig schreiben, Modus und Eigentümer prüfen und atomar umbenennen.
   Beim erstmaligen Setzen oder Ändern der Umgebungsvariable nur den
   Studio-Dienst kontrolliert neu starten. Inhaltliche Änderungen werden
   bei der nächsten Anfrage eingelesen. Über Coverage und die geschützte
   Oberfläche kontrollieren. Für einen Negativtest ausschließlich die
   getrennte Testinstanz verwenden.
3. Durch die zuständige berechtigte Person Freigaben, API-Schlüssel,
   OAuth-Zugriffe und aktive Sitzungen beim betroffenen Anbieter prüfen
   und im genehmigten Umfang widerrufen. Den betroffenen Studio-Diensttoken
   bei Bedarf gemäß Betriebsanleitung austauschen. Keine Schlüsselwerte,
   Sitzungscookies oder privaten Berichtsinhalte protokollieren. Zeitpunkt,
   Umfang, Zuständigkeit und Kontrollbefund geschützt festhalten.
4. Eine Wiederfreigabe erfordert einen dokumentierten neuen Auftrag und
   geprüfte Rechte. Beim Zurückspielen einer Sicherung die aktuelle externe
   Sperrliste beibehalten. Vor der Wiederaufnahme auch den Umgang mit
   früher gesperrten Beständen klären.

## Aufbewahrung je Quelle

Für YouTube Studio, TikTok Studio, Metricool und jede weitere verwendete
Quelle getrennt dokumentieren, welche manuell exportierten Berichte,
Rohdateien, Vorschauen, Messwerte, abgeleiteten Berichte und Sicherungen
vorliegen. Je Bestand Zweck, zuständige Person, erlaubte Nutzung,
maßgebliche Vereinbarung, geprüfte Frist mit Fristbeginn, Speicherorte,
nächsten Prüftermin und Entscheidung festhalten. Bei offenen Bedingungen
die weitere Übernahme sperren und den Umgang mit vorhandenen Daten klären.

Lokale Dumps, verschlüsselte externe Kopien und entpackte Arbeitskopien
in die Prüfung einbeziehen. Wiederherstellung und gegebenenfalls erneute
Sperrung oder Aussonderung betroffener Daten gemeinsam planen. Weder eine
pauschale Frist noch eine Löschfreigabe wird aus einem manuellen Export,
einer Datenlücke oder einem Widerruf abgeleitet. Dieses Modul löscht nichts.

## Prüfung des privaten Verzeichnisses

`python3 deploy/retention_audit.py --template` gibt eine leere Vorlage aus.
Die Ausgabe pro Betrieb geschützt außerhalb des Repositories ablegen
(Modus 0600, privates Verzeichnis). Sie trennt Rohberichte, Archivdaten,
Messwerte, Vorschaubilder, Fragen und Sicherungen für alle drei Anbieter.
Die Prüfung mit `python3 deploy/retention_audit.py "$ABSOLUTER_PFAD"`
gibt nur Anbieter, Kategorie und Status aus. Termine sind Kalendertage
in der lokalen Betriebszeitzone. Ein erreichter Stichtag, eine fällige
Wiedervorlage, eine Sperre oder eine ausstehende Entscheidung führen zu
Exitcode 3. Fehlerhafte Eingaben führen zu Exitcode 1. Keine Inhalte
werden gelöscht oder automatisch zur weiteren Nutzung freigegeben.
Bei rollierenden Beständen jeweils die früheste noch offene Frist eintragen.
Eine dokumentierte Abwesenheit erfordert eine zuständige Person und einen
Beleg. Das Programm prüft die Angaben, es inventarisiert keine fremden Konten.
