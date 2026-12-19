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

Das Abspannmanifest enthält z. B.:

```json
{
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
Vergleich. Nicht die zu prüfende Ausgabe als Referenz verwenden. Die
Wellenformprüfung weist den konkreten Audioclip nach; sie identifiziert
keine Stimmen aus Transkripten. Lautes Begleitaudio oder verändertes Tempo
kann einen Vergleich scheitern lassen: Aufnahme und Mix dann prüfen, nicht
still auf eine andere Stimme wechseln.

Die Sichtprüfung darf ausschließlich Beobachtungen von der tatsächlich
gerenderten Datei enthalten. Ohne Nachweis bleibt der jeweilige Punkt
offen, auch wenn Format und Audio passen. Beispiel:

```json
{
  "file_sha256": "64 Hexzeichen der geprüften Videodatei",
  "observations": {
    "captions": {
      "status": "failed",
      "note": "Rechter Rand schneidet die letzte Silbe ab.",
      "start_seconds": 4.2,
      "end_seconds": 5.9
    }
  }
}
```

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
