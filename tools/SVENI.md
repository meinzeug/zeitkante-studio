# Sveni auf Beagle

Sveni darf im genehmigten Umfang Berichte lesen, Entwürfe vorbereiten und
bereits bestätigte Vorgänge im privaten Studio dokumentieren. Der Client
lädt keine Beiträge hoch, schreibt keine Kommentare und startet keine
Automationen. Die Plattformanalyse bleibt lesend. Bei unklarer Zuordnung
den offenen Punkt festhalten und die Verknüpfung auslassen.

## Geschützter Arbeitsbereich

Für jeden Vorgang auf Beagle ein neues privates Verzeichnis anlegen.
Die Beispiele verwenden dieselbe Shell. Die Eingabedateien stammen aus
dem jeweils freigegebenen Ablauf. Alle Beispieldaten sind künstlich.

```bash
umask 077
arbeit="$(mktemp -d "$HOME/zeitkante-auftrag.XXXXXXXX")"
studio_client() {
  python3 -B "$HOME/zeitkante-studio/tools/zeitkante_production.py" --beagle "$@"
}
studio_client status --platform youtube --output "$arbeit/status.json"
```

Der Modus `--beagle` ist auf `https://studio.dorfspy.de/api/v1` festgelegt.
Der Client liest `read.token` oder `write.token` direkt im Prozess aus
`~/.config/zeitkante-studio/`. Die Dateien müssen dem ausführenden Konto
gehören, Modus 0600 haben und in einem eigenen Verzeichnis mit 0700 liegen.
Keine Token in Variablen, Argumenten oder Ausgaben ablegen. Keine
Browserdaten verwenden. JSON-Eingaben und Ausgaben ebenfalls mit 0600 im
privaten Arbeitsbereich halten. Keine Links, keine echten Daten ins Git.
Jeder Aufruf benötigt ein neues Ausgabeziel. Ergebnisse nur lokal prüfen.

`status` verwendet ausschließlich GET. Es liefert Zustand, Live-/Testmodus,
Abdeckung und bis zu 100 Aufträge beider Plattformen, nach Fälligkeit absteigend.
`jobs_limit_reached` kennzeichnet eine möglicherweise unvollständige Liste.
Der Plattformfilter wirkt auf Abdeckung und Auftragsliste. Der allgemeine
Dienstzustand bleibt plattformübergreifend. Keine Messaufträge werden
beansprucht. Vor Schreibzugriffen Live-Stand, Quellensperre und Auftrag prüfen.

## Briefing, Entwurf und Datei

Die Variable `idee` bezeichnet die bestätigte Themenkarten-ID. Für einen
Archivrechercheauftrag stattdessen `--archive-id` mit der internen Zahl
verwenden. Der Lesezugang ruft das Briefing ab. Der Server bewahrt dessen
Stand für die spätere Zuordnung auf.

```bash
studio_client briefing --platform youtube --format long --age-hours 24 \
  --idea-id "$idee" --output "$arbeit/briefing.json"
```

Die drei Einstiege, Wortlaut, Originalzeit und Auswahl gemäß
[Produktionsanleitung](PRODUKTION.md) in `varianten.json` zu genau dieser
`briefing_id` vorbereiten. Erst nach fachlicher Prüfung als internen Entwurf
speichern. `save-variants` ist ein Schreibbefehl. Der ältere Befehl
`save-draft` nutzt den bisherigen einfachen Entwurf.

```bash
studio_client save-variants --input "$arbeit/varianten.json" --output "$arbeit/entwurf.json"
studio_client preflight --file "$exportdatei" --platform youtube --format long \
  --manifest "$arbeit/abspann.json" --reference "$referenz" --review "$arbeit/sichtpruefung.json" \
  --output "$arbeit/lokal.json"
```

Ohne `--production-id` bleibt die Dateiprüfung vollständig lokal. Zum
Speichern der tatsächlichen Prüfung denselben Aufruf mit
`--production-id "$produktion"` und neuem Ausgabeziel wiederholen. Sveni
verwendet die ID des passenden Entwurfs. Die App erhält nur den Prüfbefund.
Bei Exitcode 1 ist die Prüfung fehlgeschlagen, bei 2 ist sie offen. Nur
Exitcode 0 bedeutet bei der Dateiprüfung bestanden.

## Einen Hinweis zum Upload festhalten

Ein im Studio sichtbarer Originaldateiname oder ein verifizierter
Veröffentlichungszeitpunkt darf als Hinweis zu einem vorhandenen Video
erfasst werden. Der Hinweis löst keine Messaufträge aus und beweist
keine Dateizuordnung. Beispiel für `hinweis.json`

```json
{
  "platform": "youtube",
  "channel_id": "UCsynthetic",
  "video_id": "TestClip001",
  "source": "youtube_studio",
  "original_filename": "Synthetic.mp4",
  "checked_at": "2024-01-04T10:00:00Z",
  "published_at": "2024-01-03T11:00:00+01:00",
  "time_source": "youtube_feed",
  "note": "Künstliches Beispiel. Dateiname im Studio abgelesen."
}
```

Immer die echte interne Archiv-ID einsetzen. Für TikTok die Quelle
`tiktok_studio` verwenden. Nur Dateinamen ohne Verzeichnisse übernehmen.
Fehlt der Dateiname, das Feld weglassen oder `null` setzen.
`published_at` und `time_source` nur zusammen für einen exakt belegten
YouTube-Feed-Zeitpunkt eintragen, sonst beide weglassen. Keine geschätzten
Uhrzeiten ergänzen.

```bash
studio_client note-upload --archive-id "$archiv_id" --input "$arbeit/hinweis.json" \
  --output "$arbeit/hinweis-vorschau.json"
```

Erst nach Prüfung und im freigegebenen Umfang speichern.

```bash
studio_client note-upload --archive-id "$archiv_id" --input "$arbeit/hinweis.json" \
  --confirm "$arbeit/hinweis-vorschau.json" --output "$arbeit/hinweis-ergebnis.json"
```

## Bei der nächsten regulären Veröffentlichung

1. Vor dem Schnitt genau eine Änderung und die Zielkennzahl festhalten. Bei einem
   Versuch die Fassung vor der Veröffentlichung der vorgesehenen Gruppe zuordnen.
2. Nach dem Rendern die geprüfte Datei unverändert aufbewahren. Den erfolgreichen
   Befund zusammen mit Produktions-ID, Dateiname, Länge und SHA-256 sichern.
   Ein neuer Ton oder ein neu gerenderter Abspann erfordert eine neue Prüfung.
3. Der zuständige, separat autorisierte Veröffentlichungsablauf dokumentiert
   **bei der Dateiauswahl** die verwendete Datei und ihre Prüfsumme. Nach der
   tatsächlichen Veröffentlichung dieselbe Vorgangskennung mit Kanal, Beitrags-ID,
   Original-URL und bestätigter Zeit samt Zeitzone ergänzen. Das Studio lädt nichts hoch.
4. Eine Studio-Vorschau kann die Schnittfassung durch Bild- und Tonvergleich
   eingrenzen. Sie wurde oft neu kodiert. Ihre Prüfsumme und ein passender
   Dateiname allein belegen die ursprüngliche Upload-Datei nicht. Ohne
   unabhängigen Beleg nur den Hinweis speichern und Messwerte getrennt erfassen.

## Verifizierte Veröffentlichung verknüpfen

Nur verwenden, wenn unabhängig vom internen Entwurf belegt ist, welche
Datei tatsächlich an die Plattform ging. `veroeffentlichung.json` enthält
`production_id`, `file_sha256`, `platform`, `channel_id`, `video_id`, direkte
`url`, exaktes `published_at` mit Zeitzone, `format`, `duration_seconds` und
`title`. Den direkten Link ohne Trackingparameter verwenden. Das Format muss in Archiv, Briefing, Exportprüfung und Beleg übereinstimmen.
Für ein als Langvideo archiviertes Hochkantvideo gilt `long`. Für ein als
`video` gespeichertes Video bleibt `video` erhalten. Nur bestätigte Shorts
als `short` führen. Das Seitenverhältnis allein entscheidet das Format nicht.

Der getrennte lokale Beleg `uploadbeleg.json` muss aus dem tatsächlichen
Uploadvorgang stammen. Sein dokumentiertes Format umfasst ausschließlich

- `kind` mit dem Wert `upload_receipt`, eine eindeutige `receipt_id` und
  `verified_at` mit Zeitzone für die unabhängige Prüfung,
- `file_sha256` der beim Upload verwendeten Datei, `platform`, `channel_id`,
  `video_id`, `url`, `format` und `published_at`.

Die Belegdatei nur aus bereits nachgewiesenen Angaben übernehmen. Sveni
darf sie nicht aus dem Entwurf oder den Verknüpfungsdaten selbst ableiten.
Der Client prüft die Übereinstimmung. Die unabhängige Herkunft kann er
nicht allein aus JSON beweisen. Ein identischer Dateiname, Titel, eine
ähnliche Länge oder eine interne Testdatei reichen nicht aus.

```bash
studio_client link-existing --metadata "$arbeit/veroeffentlichung.json" \
  --file "$exportdatei" --evidence "$arbeit/uploadbeleg.json" \
  --output "$arbeit/link-vorschau.json"
```

Die Vorschau mit dem externen Vorgang vergleichen. Stimmen Datei, Kanal,
ID, Veröffentlichung und bestandener Befund nachweislich überein,
die bereits erfolgte Veröffentlichung im genehmigten Umfang verknüpfen.
Eine ausdrücklich fehlende Freigabe und offene Kontextprüfungen sperren.
Ein nicht dokumentierter Rechtebeleg allein sperrt die Zuordnung nicht;
das Studio erteilt damit keine Nutzungs- oder Veröffentlichungsrechte.

```bash
studio_client link-existing --metadata "$arbeit/veroeffentlichung.json" \
  --file "$exportdatei" --evidence "$arbeit/uploadbeleg.json" \
  --confirm "$arbeit/link-vorschau.json" --output "$arbeit/link-ergebnis.json"
```

Nur die Verknüpfungsmetadaten gehen an das Studio. Lokaler Beleg und Video
bleiben auf Beagle. Im Ergebnis `result.linked_new` und die sechs Aufträge
nach 1, 6, 24, 72, 168 und 672 Stunden prüfen. Ein früherer Termin berechtigt
nicht zur Rekonstruktion einer Messung.

## Messwerte übernehmen

Nur normalisierte, autorisierte Connector-Ausgaben mit `measurements`
verwenden. Bei kombinierten Metricool-Berichten zeigt
`ignored_archive_rows` an, wie viele Archivzeilen bei diesem Vorgang
ausgelassen werden. Es werden ausschließlich Messwerte geschickt.

```bash
studio_client import-measurements --input "$arbeit/messwerte.json" \
  --output "$arbeit/messwerte-vorschau.json"
```

Quelle, Kanal, Plattform, Einheit, Zeitraum, Messart und fehlende Werte
mit dem Bericht abgleichen. Ein bloßer Abruf belegt keinen Datenstand.
Die Vorschau ist eine lokale Vorprüfung. Die API validiert beim Speichern
auch Archivzuordnung und Messalter.

```bash
studio_client import-measurements --input "$arbeit/messwerte.json" \
  --confirm "$arbeit/messwerte-vorschau.json" --output "$arbeit/messwerte-ergebnis.json"
studio_client status --output "$arbeit/status-danach.json"
```

`result.inserted`, `result.duplicates` und `result.unknown` kontrollieren.
Der Import schließt keine Aufträge ab. Das erledigt der getrennte
autorisierte Worker nur mit einem passenden belegten Messwert.

## Fehler oder Änderungen

Die Vorschau ist keine Schreibfreigabe. Bei geänderten Eingaben,
gewechseltem Studio-Stand oder geändertem Prüfbefund erneut prüfen.
Bei Exitcode 3, fehlenden Rechten oder einem Verbindungsabbruch zuerst
den tatsächlich gespeicherten Stand im geschützten Studio abgleichen.
Kein automatisches Wiederholen und kein Ausweichen auf andere Konten.
