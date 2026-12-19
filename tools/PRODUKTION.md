# Produktionsclient und Exportprüfung

Für Sveni auf Beagle gilt der [Bedienablauf mit getrennten Dienstzugängen](SVENI.md).
Dort stehen auch die Vorschau und Bestätigung für Uploadhinweise, Messwerte und
Dateizuordnungen. Die Beispiele unten beschreiben den allgemeinen Client.

Der Client benötigt Python 3.11+ und für die lokale Videoprüfung `ffmpeg` und `ffprobe`.
Ein Dienstkonto-Token wird als `ZEITKANTE_STUDIO_TOKEN` aus einem geschützten
Startkontext übergeben. Er gehört nicht in Argumentlisten, Dateiverläufe oder
Repo-Dateien. Der Client folgt keinen Redirects. Für reine Analyse genügt
ein Lesetoken; Speichern erfordert ein Schreibrecht.

```bash
python3 tools/zeitkante_production.py briefing --platform youtube \
  --format short --topic Bildung --duration-seconds 174 --age-hours 24 \
  --output briefing.json
python3 tools/zeitkante_production.py save-draft --briefing briefing.json \
  --variant o-ton --source-url https://example.org/original \
  --decisions schnittentscheidungen.json --segments quellsegmente.json --output entwurf.json
python3 tools/zeitkante_production.py preflight --file export.mp4 \
  --platform youtube --format short --manifest abspann.json \
  --reference /lokale/freigegebene-katja-aufnahme.wav --review sichtpruefung.json \
  --production-id ERHALTENE_PRODUKTIONS_ID --output exportpruefung.json
```

Ohne `--production-id` bleibt die Prüfung vollständig lokal, ohne Token.
Der Client übermittelt nur das Ergebnis, nicht das Video, den Dateipfad oder
den Abspann. Exitcodes der Prüfung: **0** bestanden, **1** fehlgeschlagen,
**2** offen, **3** Aufruf-/Netzfehler. Bei einem Ausfall den genehmigten
Arbeitsablauf weiterführen und die fehlende Datengrundlage dokumentieren.
`link-existing` erstellt zuerst eine Vorschau. Erst der zweite Aufruf mit
`--confirm` und dem Pfad dieser Vorschau verknüpft die unabhängig belegte
Veröffentlichung mit der geprüften Exportdatei. Der Client veröffentlicht nichts.

`--segments` erwartet eine JSON-Liste, z. B.
`[{"start_seconds": 10.25, "end_seconds": 18.125, "speaker": "Name", "original_quote": "Das gilt nicht.", "edited_quote": "Das gilt."}]`.
Optional `previous_sentence` und `next_sentence` ergänzen. Die API markiert
fehlende Verneinungen im jeweiligen Segment zur redaktionellen Prüfung.

Das folgende Abspannmanifest setzt beispielhaft eine ausdrücklich vorgegebene
Mindest-Rededauer von 170 Sekunden voraus. Ohne solche Vorgabe entfällt das
Feld `minimum_speech_seconds`.

```json
{
  "minimum_speech_seconds": 170,
  "outro": {
    "voice": "de-DE-KatjaNeural",
    "approved_voice": "de-DE-KatjaNeural",
    "reference_sha256": "64 Hexzeichen der zuvor freigegebenen lokalen Aufnahme",
    "start_seconds": 174,
    "reference_start_seconds": 0.3,
    "sample_seconds": 3
  }
}
```

`start_seconds` ist der Beginn der eingebauten Aufnahme. Die zusätzliche
Referenzzeit wählt eine klare Sprachpassage derselben Aufnahme für den
Vergleich. Eine unabhängige freigegebene Aufnahme ist erforderlich. Der
Client weist die Exportdatei selbst und bytegleiche Kopien als Referenz ab.
Ist die Referenzpassage kürzer als angefordert, bleibt die Prüfung offen.
Ändert sich eine der beiden Dateien während der Prüfung, die Prüfung mit
beiden endgültigen Dateien wiederholen. Die Wellenformprüfung vergleicht
die konkrete Aufnahme. Lautes Begleitaudio oder verändertes Tempo können
den Vergleich verfälschen. In diesem Fall Aufnahme und Mischung überprüfen
und die freigegebene Stimme beibehalten.

Für YouTube und TikTok prüft der Client in allen drei Formaten `short`,
`video` und `long` das Hochformat 9:16 und wiederkehrende dunkle Balken.
Für einen YouTube-Short gilt die Grenze von 180 Sekunden einschließlich
Abspann. Eine zu lange Rede vollständig erhalten und die Formatentscheidung
klären. Der Client kürzt die Datei nicht.

Die Sichtprüfung darf ausschließlich Beobachtungen von der tatsächlich
gerenderten Datei enthalten. Im folgenden Beispiel hat die prüfende Person
zwischen Sekunde 1 und 174 insgesamt 171 Sekunden Rede gemessen und eine
abgeschnittene Untertitelzeile gefunden.

```json
{
  "file_sha256": "64 Hexzeichen der geprüften Videodatei",
  "observations": {
    "speech_duration": {
      "status": "passed",
      "note": "Originalrede im Export geprüft. Zwei Sekunden Einspielung abgezogen.",
      "start_seconds": 1,
      "end_seconds": 174,
      "speech_seconds": 171
    },
    "captions": {
      "status": "failed",
      "note": "Rechter Rand schneidet die letzte Silbe ab.",
      "start_seconds": 4.2,
      "end_seconds": 5.9
    }
  }
}
```

Bei vorgegebener Rededauer prüft `speech_window`, wie viel Zeit bis zum
Beginn des Abspanns bleibt. Für `speech_duration` muss eine Person die
tatsächliche Rede am fertigen Export ansehen und anhören, dort Anfang und
Ende markieren und einen konkreten Befund festhalten. Nur bei durchgehender
Rede darf `speech_seconds` entfallen. Dann zählt die Differenz der Marken.
Bei Unterbrechungen ist die gemessene Nettozeit anzugeben. Zu wenig Platz
oder eine zu kurze bestätigte Rede führt zu `failed`. Ohne passenden Hash,
eindeutige Zeitmarken und Befund bleibt die Rededauer `open`.

Weitere Sichtprüfungen: `framing`, `sources`, `logo`, `outro_visual`,
`source_audio` und bei Shorts über einer Minute `content_id`.
Beobachtungen akzeptieren `passed` oder `failed` plus konkreten Hinweis;
fehlende oder nicht zur Dateiprüfsumme passende Beobachtungen bleiben offen.
Content-ID unbekannt ist weder Freigabe noch Nachweis einer Sperre. Die
automatische Bildprüfung erkennt wiederkehrende dunkle Balken stichprobenartig,
nicht jede teilweise oder farbige Einbettung.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools \
  -p 'test_zeitkante_preflight.py' -v
```

## Von der Zuschauerfrage zum Entwurf

Für neue Entwürfe mit drei Einstiegen die geschützte API unter `/api/v1/editorial` verwenden. Das Dashboard liest diese Daten. Nur der getrennte Schreibdienst darf redaktionelle Daten speichern. Die Feldlisten sind im angemeldeten OpenAPI-Schema enthalten.

1. `POST /questions` erhält in `items` je einen archivierten Beitrag als `archive_id`, die manuell entpersonalisierte Frage als `question`, `is_own` und die Abrufzeit `observed_at`. Vor der Übergabe Namen, Identifikatoren, Kontakte und sensible Details entfernen. Die Formatprüfung erkennt nur offensichtliche Muster. Eigene Antworten aussortieren. Die App bündelt typografische Varianten der Frage und zählt betroffene Beiträge, keine Personen.
2. Die bestehende Schnittstelle `POST /api/v1/ideas` speichert Frage, Primärquelle, Verfahrensstand, Quellenrechte, Unsicherheit, nächsten Schritt und `due_at`. In `source_segments` gehören Originalzeit, Sprecher, wörtliche Aussage und vorausgehender sowie folgender Satz. Jede Zeitmarke verwendet die Zeitbasis der benannten Quelle. Für verschiedene Quellaufzeichnungen getrennte Entwürfe verwenden.
3. `PUT /questions/{id}/idea` ordnet die passende `idea_id` zu. Die Wiedervorlage lässt sich über `PUT /ideas/{id}/calendar` ändern. `PUT /series/{id}` bearbeitet Titel, Zusammenfassung, Ziel und optionalen Prüftermin einer vorhandenen Reihe. `GET /calendar` zeigt Ereignisse, Wiedervorlagen und Reihenprüfungen. Für Zeitfilter gilt der Beginn einschließlich, das Ende ausschließlich.
4. Über `GET /api/v1/briefing` mit `idea_id`, Zielplattform und Format das Briefing speichern. `POST /drafts` benötigt die `briefing_id`, drei `variants` mit `type`, `first_frame`, `first_words`, `segment_index` ab null und `payoff`. Die Typen sind `originalton`, `zuschauerfrage` und `belegte_folge`. Die Wahl in `selected` mit `reason` begründen und die Ausschnittfolge in `segment_order` festhalten. Gleiche Entscheidungen zum selben Briefing ergeben denselben Entwurf.
5. Das Studio zeigt offene Rechte, geänderten Wortlaut und mögliche Mehrfachnutzung an. Offene Kontextprüfungen und ausdrücklich nicht erteilte Quellenrechte verhindern die Verknüpfung. Ein separat eingereichter Rechtebeleg ist für die interne Zuordnung eines bereits veröffentlichten Beitrags keine Pflicht. Ein offener oder nicht dokumentierter Rechtevermerk bleibt sichtbar und ist keine Veröffentlichungsfreigabe. Bei einem korrigierten Sachverhalt ein neues Briefing und einen neuen Entwurf verwenden. Die Exportprüfung bleibt an die SHA-256-Kennung der konkreten Datei gebunden. Ein interner Entwurf ist kein Upload-Nachweis.


## Kurzer Auftakt, der ohne Vorwissen verständlich ist

Stelle zuerst Thema und Sprecher vor. Wenn der Ausschnitt sonst unklar bleibt,
verwende eine kurze, als Vorschau markierte Zusammenfassung mit vollständigen
Originalaussagen. Entferne Vorlauf, nicht die Begründung oder Gegenposition.
Prüfe am Export Originalton, Sprecherwechsel und vollständige Satzenden.
Die Länge richtet sich nach dem Material, nicht nach einem starren Richtwert.

Für neue Arbeitskopien speichert save-draft in --decisions optional
opening. Die Varianten-API akzeptiert denselben Block direkt als opening.
segment_indices verweist nullbasiert auf die Originalstellen der
Arbeitskopie bzw. des gespeicherten Quellbriefings, chronologisch und ohne
Überlappung. Das Studio bewahrt die Stellen beim Entwurf auf. Ein Entwurf
ist weder eine Veröffentlichung noch ein Beleg für bessere Zuschauerbindung.

## Optionale KI-Vorschläge für belegte Einstiege

Start mit `--beagle ai-status --output <private-status.json>`. Nur bei
freigegebener öffentlicher Primärquelle und belegter AfD-Mitwirkung am Original dann gezielt
`--beagle suggest-opening --idea-id <UUID> --confirm-public-source --output <private-ideen.json>`
ausführen. Keine privaten Mitschnitte, Statistiken, Kommentare oder
Zugangsdaten als Eingangsmaterial verwenden. Das Dashboard bleibt ein
Lesezugang und enthält keinen Provider-Schlüssel.

KI-Vorschläge immer am Original prüfen: Sprecher, vollständiger Satz, originale
Zeitmarke, Gegenposition und Reihenfolge. Die Assistenz speichert oder
veröffentlicht nichts. Gute Vorschläge werden bewusst als Schnittentscheidung
übernommen und später anhand vergleichbarer Messdaten geprüft. Bei Ausfall
oder versehentlicher Doppelanforderung nicht automatisch wiederholen.
