# Zeitkante Studio

Privates Redaktionsdashboard, Archiv, Messplanung und versionierte API. Die Anwendung registriert bereits erfolgte Veröffentlichungen, **sie veröffentlicht keine Beiträge**.

## Produktionsablauf für Sveni

Die [Anleitung auf Beagle](tools/SVENI.md) führt vom lesenden Status über
Briefing und Dateiprüfung zur bereits bestätigten Veröffentlichung.
Ein Uploadhinweis über `POST /api/v1/videos/{id}/publication-evidence` steht
getrennt von der Exportabnahme in den Videodetails. Er legt keine Messaufträge
an. Mit einem unabhängig kontrollierten YouTube-Kanalfeed darf der Schreibdienst
ein Tagesdatum oder einen explizit minutengenauen Import innerhalb derselben
Minute präzisieren. Die bisherige Zeit und ihre Herkunft bleiben nachvollziehbar.
Eine bestehende Verknüpfung oder zeitgebundene Messwerte sperren die Korrektur.
Angaben zur Erstellung ohne Zeitzone bleiben Hinweise. Niemals aus einer Video-ID
oder aus der Abrufzeit ein Veröffentlichungsdatum ableiten.

## Start und Konfiguration

Python 3.12 und PostgreSQL 16 sind die geprüfte Laufumgebung. Die Datenbank soll ausschließlich für diese Anwendung eingerichtet sein. Einen getrennten Benutzer mit Passwort oder Unix-Peer-Zugriff verwenden. Keine Secrets aus einem bestehenden Projekt übernehmen.

| Variable | Bedeutung |
| --- | --- |
| `DATABASE_URL` | PostgreSQL-Verbindungsparameter (nur Server/Worker) |
| `STUDIO_MODE` | `test` oder `live`; anfangs an die DB gebunden. Niemals beide Modi mit derselben DB starten. |
| `STUDIO_ADMIN_USER` | Benutzername für den privaten Dashboard-Zugang per Browser-Login |
| `STUDIO_ADMIN_PASSWORD` | Eigenständiges Browserpasswort, mindestens 24 Zeichen |
| `STUDIO_READ_TOKEN` | Eigenständiger, nur lesender Diensttoken, mindestens 24 Zeichen |
| `STUDIO_WRITE_TOKEN` | Eigenständiger schreibender Diensttoken, mindestens 24 Zeichen |

Zugänge ausschließlich über getrennte, nicht ins Repository aufgenommene Zugangsdaten bereitstellen. Für den Produktivbetrieb den Prozess nur auf einer internen Schnittstelle (beispielsweise Loopback) binden und den Reverse-Proxy ausschließlich per HTTPS veröffentlichen. Die Standarddateien, die Dokumentation und die Gesundheitsprüfung sind nicht anonym abrufbar. Die geschützte Browseransicht ist lesend; Schreibzugriffe laufen über den Dienst-Client. Migrationen werden transaktional und mit PostgreSQL-Lock beim Start eingespielt.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# Sichere Umgebungsvariablen im eigenen Prozess setzen und PostgreSQL bereitstellen.
.venv/bin/uvicorn studio.app:app --host 127.0.0.1 --port 8117
```

Private Desktop- und Smartphone-Ansicht: `/`. Die Ansichten Übersicht, Videoarchiv, Redaktion, Produktion, Experimente und Datenquellen nutzen die API. Dokumentation: `/docs`, maschinenlesbares Schema: `/openapi.json`.

Diensttoken nur im vorgesehenen Client aus geschützten Dateien oder dessen Prozessumgebung lesen. Keine Header mit Token als Shell-Argument übergeben.

## Dashboard 0.2.0

Die Übersicht öffnet die wichtigsten Aufgaben direkt. Falls keine freigegebene Themenkarte vorliegt, kann ein belegter Archivbeitrag als Recherchevorschlag erscheinen. Eine redaktionelle Prüffrage ist keine überlieferte Zuschauerfrage. Die Detailseite trennt Originalbeitrag und Primärquelle. Fotos bleiben außerhalb der Videoquoten.

- Archivfilter, Seite, Sortierung, Ansicht und Messalter stehen im URL-Fragment. Bei der Rückkehr zur Trefferliste werden Position und Fokus wiederhergestellt. Auf schmalen Geräten sind zusätzliche Filter aufklappbar.
- `GET /api/v1/videos` ergänzt `kind`, `has_source` und `coverage`. Die Optionen `measured`, `unmeasured`, `dated`, `undated` und `missing_growth` beziehen sich nur auf Videos. Ein belegter Datenstand bedeutet mindestens einen Wert mit `as_of`. Ein belegter Zählwert von **0** gilt als vorhanden. Eine Rate setzt ein passendes Wertepaar mit positivem Nenner voraus.
- `GET /api/v1/briefing` akzeptiert alternativ zu `topic` eine konkrete `idea_id` oder `archive_id`. Das schützt bei gleichen Titeln vor einer Verwechslung der Aussagen. `GET /api/v1/productions` listet gespeicherte Entwürfe. Der Browser öffnet vorhandene Entwürfe oder lädt eine Arbeitskopie als JSON herunter. Nur der gesonderte Schreibclient kann sie speichern.
- `GET /api/v1/videos/{id}/preview` liefert ausschließlich lokal hinterlegte JPEGs nach Anmeldung. Fehlende oder beschädigte Bilder behalten einen gleich großen Platzhalter. Bereitstellung und Rückweg stehen in der [Betriebsanleitung](deploy/BETRIEB.md).

## Studio-Berichte ab 0.2.1

Die [Shorts-Liste](connectors/youtube_studio_shorts.py), der [YouTube-Zeitraumbericht](connectors/youtube_studio_period.py) und der [TikTok-Einzelbericht](connectors/tiktok_studio.py) verarbeiten bereits autorisierte Daten lokal. Die Eingabefelder stehen jeweils am Dateianfang. Die Programme melden sich bei keinem Anbieter an. Berichte, Ausgaben, Prüfsummen von privaten Exporten und Vorschaubilder gehören außerhalb des Repositories in einen geschützten Arbeitsbereich.

- Vor dem Import Kanal bestätigen und jede ID mit Titel, Sichtbarkeit, Laufzeit und Tag abgleichen. Nur die öffentliche Archivliste verwenden. Ein im Studio zweimal bestätigter historischer Short mit Anzeige 3:01 bleibt eine gekennzeichnete Ausnahme im Archiv. Die Grenze für neue Exporte bleibt bei 180 Sekunden.
- Kalenderberichte verwenden `kind=interval`, `period_from_on` und `period_through_on` als inklusive Kalendertage. Kein Mitternachtszeitpunkt und kein Messalter werden daraus abgeleitet. Engaged Views, Aufrufe, Weitersehen im Feed, Wiedergabeanteil, Bindung und Zuwachs sind verschiedene Größen. Nettoänderungen ersetzen keine direkt gewonnenen Abos. Abgekürzte TikTok-Anzeigen bleiben Schätzungen.
- `GET /api/v1/reports/observed?platform=youtube` und die TikTok-Variante liefern je Bericht, Kanal und Format die Summe direkt gewonnener Abos oder Follower, Aufrufe, Rate je 1.000, Median und Abdeckung. Paare benötigen dieselbe Quelle, denselben Abruf und Stand sowie positive Aufrufe. Die Abdeckung bezieht sich auf Videos im jeweiligen Zählbericht. Mehrere Definitionsgruppen desselben Berichts teilen sich diesen Nenner. Die Werte erlauben keine Rangfolge über verschiedene Messalter.
- Die Messaufträge erfordern einen eindeutigen kumulierten Aufrufstand zum exakten Termin. Ein spät abgerufener belegter historischer Stand ist zulässig. Eine spätere Momentaufnahme bleibt separat. Unvollständige Prüfbefunde, unpassende Links und abweichende Dateikennungen sperren die Verknüpfung. Ein bereits zugeordneter Befund bleibt unverändert. Ein passender Link allein beweist die verwendete Datei nicht. Dazu muss ein unabhängiger Upload-Nachweis vorliegen.

## Produktionsablauf

1. Archiv aus autorisiertem Bericht über `POST /api/v1/videos` oder per CSV-Vorschau und Spaltenzuordnung über `POST /api/v1/videos/import` ergänzen. Unbekannte Videodaten nicht ergänzen, Foto und Video strikt trennen. Gibt es nur den belegten Berliner Veröffentlichungstag, übergib `published_at: null`, `published_on: "2026-12-19"` und `published_at_precision: "date"`. Ein exakter, zeitzonenbehafteter `published_at` bleibt rückwärtskompatibel. Uhrzeiten werden nicht geraten. Das Archiv sortiert tageweise; innerhalb eines Tages werden Beiträge ohne bekannte Uhrzeit separat am Ende angezeigt. Ein enger Stundenfilter nimmt einen solchen Beitrag nur dann auf, wenn sein ganzer Berliner Tag in den Filter passt. Beim späteren Import der belegten Uhrzeit am selben Tag bleibt die Archiv-ID erhalten. Ein späterer Tagesimport stuft einen exakten Wert nicht zurück. Stundenvergleiche und Messaufträge setzen eine exakte Uhrzeit voraus; frühere Beobachtungen eines Datumseintrags werden nicht nachträglich als Stundenmessungen umgedeutet.
2. Messwerte als `{"measurements":[...]}` an `POST /api/v1/measurements` übergeben. Abrufzeit (`fetched_at`) und belegter Datenstand (`as_of`) sind getrennt. Ist nur der Abruf bekannt, bleibt `as_of` **null**. Eine später sichtbare Gesamtsumme ersetzt keine historische Stunde. Mit einem bestätigten Datenstand leitet der Server das Messalter aus der Plattform-Veröffentlichungszeit ab. Quellenwerte, manuelle Werte, Zähldefinitionen und Intervalle werden getrennt gespeichert. Für einen belegten Kurvenpunkt `metric=retention_curve` und `position_seconds` angeben. Nicht verfügbare Werte bleiben unbekannt; echte Nullen bleiben erhalten.
3. `GET /api/v1/coverage?platform=tiktok&include_missing=true` für Abdeckung und fehlende IDs je Quelle/Kennzahl. Kanalwerte stehen separat. Die gleiche Lieferung kann wiederholt eingespielt werden, ohne doppelte Beobachtungen anzulegen.
4. Vor dem Schnitt `GET /api/v1/briefing`; `POST /api/v1/productions` speichert das verwendete Briefing unveränderlich, inklusive Auswahl und Zitat-Kontext. Zitate mit entfernter Verneinung/Bedingung oder ohne belegten Kontext verlangen Prüfung.
5. Export mit der tatsächlich gerenderten Dateikennung über `POST /api/v1/productions/{id}/checks` protokollieren. `open` ist nicht `passed`. Eine geänderte Datei bekommt eine neue SHA-256-Kennung und braucht eine eigene Prüfung. YouTube-Shorts über 180 Sekunden samt Abspann werden bei der Verknüpfung zurückgewiesen.
6. Erst **nach** der tatsächlichen Veröffentlichung Plattform-ID und geprüften Dateihash über `POST /api/v1/publications` verknüpfen. Das registriert sechs einmalige Messaufträge (1, 6, 24, 72 Stunden, 7 und 28 Tage), veröffentlicht aber nichts.
7. Ein autorisierter Worker beansprucht fällige Aufträge über `POST /api/v1/measurement-jobs/claim` (Datenbank-Lease und atomare Auswahl). Nach tatsächlichem Import meldet er `POST /api/v1/measurement-jobs/{id}/finish?lease_id=…`. Ohne passenden belegten Messwert verbleibt der Auftrag mit Wartefrist in der Warteschlange. Schon verpasste Datenstände sind nicht nachträglich rekonstruierbar.

Die Startseite beurteilt bevorzugt direkt zugeordnete Follower/Abos je 1.000 Aufrufe; fehlende Werte führen zu „nicht messbar“, nicht zu Null. Aufrufe und Zuwachs stammen aus kohärenten Plattform-, Quell- und Messzeitpaaren. Ergänzend zeigt sie beschreibende Teilziele. Im Verlauf bleiben echte kurvenbasierte Beobachtungen von fehlenden Daten getrennt. Maßgebliche Quellberichte altern abhängig vom Anbieter; eine im Dashboard fehlende Kennzahl ist kein Nachweis eines Providerfehlers.

## Tests und Grenzen

`requirements-dev.txt` installiert den Testclient. Für die automatisierten Anwendungstests eine **wegwerfbare** PostgreSQL-Datenbank namens `zeitkante_core_test` einsetzen (Tests leeren ihre Tabellen):

```bash
STUDIO_TEST_DATABASE_URL='host=/tmp/isolated-postgres port=57182 dbname=zeitkante_core_test' \
  .venv/bin/python -m pytest -q
```

Lokal/synthetisch und echt/live werden getrennt geprüft. Anbindung und Datenqualität einzelner Plattformen, direkte Studio-Vergleiche, Provider-Berechtigungen sowie laufende automatische Erfassung sind je Quelle separat abzunehmen; ein manueller Import behauptet keinen dauerhaft eingerichteten Zugang. Eine nachträgliche DSGVO- bzw. plattformspezifische Aufbewahrungsregel darf nicht angenommen werden, ohne die konkrete Quelle und gewährten Rechte geprüft zu haben.

[Roadmap und Abnahmekriterien](ROADMAP.md)

## Redaktion und Lernen ab 0.3.0

Die [Produktionsanleitung](tools/PRODUKTION.md) beschreibt Zuschauerfragen, Reihen, Termine und drei Einstiege aus einem gespeicherten Quellstand. Die Kalenderansicht ist rein redaktionell. Sie plant keine Veröffentlichung.

Der geschützte Wochenbericht unter `GET /api/v1/reports/weekly?age_hours=24` wertet die in den vergangenen sieben Tagen fälligen Messzeitpunkte aus. Der Vergleich zur Vorwoche verlangt je mindestens fünf belegte Wertepaare aus derselben Plattform, demselben Kanal und Thema, mit gleichem Format, ähnlicher Laufzeit und gleicher Reichweitenart. Unbekannte Herkunft bleibt getrennt. Veröffentlichungen ohne Uhrzeit, fehlende Werte und Widersprüche sind ausgewiesen. Ein offener Bericht enthält einen Prüfvorschlag, keine neue redaktionelle Regel.

Für einen vorab geplanten Schnittversuch stehen unter `/api/v1` folgende Schritte bereit.

1. `POST /trials` vor dem Start mit Reihe, Kanal, Plattform, Thema, Format, Laufzeit, Reichweitenart, Quelle, Hypothese, einer Änderung, Kontroll- und Testvariante, Ziel, Vergleichsgruppe, Messalter, Gruppengröße, Zeitraum, Prüftermin und Abbruchkriterium. Keine doppelten Veröffentlichungen für den Versuch.
2. `POST /trials/{id}/assignments` verbindet Test oder Kontrolle vor der jeweiligen Veröffentlichung mit Produktion und geprüfter Datei. Ein späterer Archivtreffer ersetzt die separate bestätigte Veröffentlichung nicht.
3. `GET /trials/{id}/assessment` zeigt die Messbelege und Ausschlussgründe. `POST /trials/{id}/close` hält Ergebnis, mögliche andere Erklärung und Abbruch fest. Ohne vollständige Belege bleibt nur der unklare Abschluss möglich. Negative Ergebnisse bleiben erhalten. Die bisherigen einfachen Versuchsnotizen haben keine nachträglich zugewiesene Kontrollgruppe.

[Importsperren und Aufbewahrung](deploy/QUELLENRECHTE.md) · [Externe Sicherung](deploy/offsite/EXTERNE-SICHERUNG.md)
