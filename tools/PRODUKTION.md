# Produktionsclient und Exportprüfung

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
`link-existing --metadata …` verknüpft eine unabhängig verifizierte,
bereits veröffentlichte Plattform-ID samt `file_sha256` der geprüften Exportdatei; es veröffentlicht nichts.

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
