# Zeitkante Studio: Roadmap zur Betriebsreife

Stand: 19. Dezember 2026. Die private Dashboard-Abnahme erfolgte mit **0.2.0**. Die Abläufe für Sveni sind ab **0.3.1** im [Bedienhandbuch](tools/SVENI.md) dokumentiert. Den aktuellen Dienststand zeigt die authentifizierte Health-API. Diese Roadmap unterscheidet zwischen implementiert, lokal geprüft und im echten Produktionsablauf abgenommen. Ein Häkchen gibt es erst, wenn der konkrete Nachweis verlinkt ist. Wachstum ist das Ziel, nicht das versprochene Ergebnis.

## Zielbild und Erfolgsmessung

Für jeden neuen Beitrag lässt sich nachvollziehen: **Was wollten wir erzählen? Was haben wir im Schnitt geändert? Was hat sich danach messbar verändert?** Das Studio verbindet Recherche, Schnitt und spätere Auswertung, veröffentlicht aber selbst nichts.

**Kanalprofil:** Zeitkante arbeitet mit AfD-Schwerpunkt. Bei neuen politischen Kandidaten soll eine AfD-Person im Original tatsächlich zu sehen oder zu hören sein. Eine Erwähnung im Titel, Transkript oder in der Gegenrede reicht nicht. Zugehörigkeit und Auftritt an der Primärquelle dokumentieren. Gegenrede, vollständige Aussagen und Aussagekontext bleiben erhalten. Die redaktionelle Ausrichtung ändert weder Messwerte noch deren Definitionen und behauptet keine offizielle Trägerschaft durch die Partei.

- **Primär:** direkt einem Video zugerechnete Follower oder Abos je 1.000 Aufrufe. Zähler und Nenner müssen aus demselben definierten Datenstand und denselben Videos stammen. Immer auch absolute Zahlen, Median und Abdeckung anzeigen.
- **Sekundär:** getrennt je Plattform Shares je 1.000 Aufrufe, Weitersehen im Shorts-Feed, Wiedergabedauer, Zuschauerbindung und wiederkehrende Zuschauer auf Kanalebene. Fehlende Werte sind nicht null, und eine Interaktion ist kein Zustimmungsnachweis.
- **Vergleiche:** gleiches Messalter, ähnliche Dauer, Format und Thema, bezahlte und organische Reichweite getrennt, soweit belegbar. Unter fünf passenden Fällen nur eine Hypothese, keine Rangfolge. Ausreißer auf Nachrichtenlage, Quelle und Sprecher prüfen. Keine kausale Behauptung ohne geeigneten Test.

## P0: Verlässliche Daten und sichere Abläufe

| Status | Arbeitspaket | Abnahme |
|---|---|---|
| Belegt | 0.1.0: privates Dashboard und API, PostgreSQL, Archivimport, Exportprüfung, gesicherter Betrieb | Anonyme Zugriffe werden abgewiesen; Lesezugang kann nicht schreiben. Echter Archivimport und Wiederholung ohne Duplikate geprüft; reales Schnittbriefing, interner Export und isolierte Wiederherstellung verifiziert. |
| Erster Import belegt, weitere Prüfung laufend | YouTube-Shorts ins Archiv holen | Zunächst die jüngsten sichtbaren öffentlichen Shorts, danach schrittweise komplettes unterstütztes Archiv. Video-ID, Titel, Laufzeit und Sichtbarkeit gegen Studio prüfen. Tagesgenaue Veröffentlichungen ohne erfundene Uhrzeit importieren; exakte Zeit später ergänzbar. Doppelte URLs und wechselnde Parameter ergeben dieselbe ID. |
| Teilweise belegt | Datenquellen für den Alltag absichern | Für TikTok/YouTube/Metricool je Kennzahl Quelle, Berechtigung, Abdeckung, Einheit und Datenstand sichtbar. Echte Bindungs- und Followerwerte dort ergänzen, wo Studioberichte sie ausweisen. Widersprüche, gerundete Werte, verzögerte Stände und leere Abrufe mit automatisierten Tests prüfen. Keine Zuordnung von Kanalzuwachs zu Videos. |
| Synthetisch geprüft, echte Zuordnung offen | Messaufträge Ende-zu-Ende abnehmen | Ein regulär veröffentlichter Beitrag wird aus geprüftem Export genau einmal verknüpft. Slots nach 1, 6, 24 und 72 Stunden sowie 7 und 28 Tagen entstehen dauerhaft. Mindestens je ein realer Abruf für TikTok und YouTube kommt mit belegtem Datenstand an; verspätete Daten werden nicht als frühere Messung ausgegeben. Neustart, Wiederholungen und fehlende Rechte getestet. |
| Rückweg geprüft, Betrieb teilweise belegt | Betrieb, Rechte und Datenschutz | Getrennte Konten und rotierbare Diensttoken; keine offenen Daten oder Zugangsdaten in Git. Regelmäßige externe, geschützte Sicherung zusätzlich zum täglichen lokalen Backup und Rückkehrprobe inklusive Anwendungsversion und Migration. Quellenfreigaben, Löschfristen, Widerruf und Aufbewahrung nach Anbieter dokumentieren, umsetzen und testen. Keine Erweiterung von Plattformrechten ohne Freigabe. |

## P1: Redaktion und Produktion im Alltag

**Konkurrenzanalyse vor jedem neuen Schnittkonzept:** Erst passende fremde
Kurzvideos mit sichtbarer Reichweite auswählen, dann deren tatsächliche
Gestaltung prüfen. Entscheidend sind der erste verständliche Moment,
Schriftgröße auf dem Handy, Platzierung, Schnitt- und Sprecherwechsel sowie
der Umgang mit Zwischenrufen. Ergebnisse und offene Punkte gehören in die
[Arbeitsregel Konkurrenzanalyse](tools/KONKURRENZANALYSE.md). Vergleich von
Gestaltung und eigener Wirkung strikt trennen.


| Status | Arbeitspaket | Abnahme |
|---|---|---|
| Teilweise belegt | Tagesübersicht mit begründeten Themenkarten | Auf Desktop und Smartphone beantworten: Was lohnt sich heute? Was ändern wir am Schnitt? Woran messen wir es? Jede Karte enthält Zuschauerfrage, Primärquelle, Verfahrensstand, Rechte, Gegenargument oder Unsicherheit und den nächsten Schritt. |
| Teilweise belegt | Produktionsbriefing und echte Schnittvarianten | Pro Beitrag drei Einstiege aus demselben Inhalt mit erstem Bild, Wortlaut, Quelle und Auflösung vergleichen. Gewählte Variante, Originalzeit und Kontext im Entwurf festhalten. Doppelte Ausschnitte erkennen; entfernte Verneinungen, Bedingungen und unklare Chronologie markieren. |
| Teilweise belegt | Verbindliche Exportabnahme | Für beide Plattformen tatsächliche gerenderte Datei prüfen: bildfüllendes 9:16, Untertitel, Originalton, Quellen, Logo und weibliche Katja-Referenz im Abspann. Prüfbefund gehört zur konkreten Dateiprüfsumme. YouTube-Laufzeit inklusive Abspann; kein stilles Kürzen einer ausdrücklich vorgegebenen Rededauer. Rechte und ggf. Content-ID separat, fehlender Nachweis bleibt offen. |
| Technisch geprüft, reale Kette teilweise offen | Zuschauerfragen, Serien und Kalender | Fragen ohne personenbezogene Profile bündeln, Wiederholungen und eigene Antworten herausfiltern. Der Wortlaut, Was wurde daraus? und Ihr fragt, Zeitkante prüft als editierbare Reihen. Eine echte Zuschauerfrage bis zur Themenkarte, Quelle, Wiedervorlage und geprüftem unveröffentlichten Entwurf verfolgen. |
| Desktop und Mobilbrowser geprüft, Produktionsabnahme offen | Nutzungsabnahme und Bedienung | Übersicht, Archiv, Vergleich, Redaktion, Produktion und Diagnosen auf schmalem Smartphone und Desktop durchklicken. Suche, Tastatur, Fehler, leere Datenquellen, Quelllinks und Leserechte testen. Originalsprecher, Bild und Schnittmarken in der Vorschau verständlich. |

### P1a: Optionale KI-Redaktionshilfe

| Status | Arbeitspaket | Abnahme |
|---|---|---|
| Echter isolierter Modellaufruf belegt | OpenRouter für quellengestützte Vorschläge | Nur auf ausdrücklichen Aufruf und mit bestätigter öffentlicher Primärquelle. Die KI wählt aus bereits belegten Originalstellen. Jede Empfehlung verweist auf Wortlaut, Sprecher und Zeitmarke. Unbekannte Stellen, unvollständige Aussagen und sinnentstellende Vorschläge nicht übernehmen. |
| Geplant | Auswahl und Vergleich im Schnittbriefing | Klare Trennung zwischen KI-Idee, redaktioneller Entscheidung und gemessener Wirkung. Ein echter, belegter Wortwechsel ist ein redaktionelles Auswahlsignal, kein Nachweis künftiger Reichweite. Ein kurzer Auftakt muss ohne Vorwissen verständlich bleiben; Titel und erster Satz dürfen nur versprechen, was der Clip einlöst. |
| Geplant | Sicherer Betrieb und Live-Abnahme | Separat aktivierbar, serverseitig geschützter Schlüssel, festes Modell mit geeigneter Anbieterauswahl ohne Regionszwang, Anfrage- und Kostenlimit, klarer Fehlerzustand. Keine privaten Kommentare, Analysedaten oder Zugangsdaten übertragen. Lokal Erfolgsfall, Fehler, fehlende Freigabe und ungültige Verweise testen; dann ein realer Abruf für eine freigegebene öffentliche Quelle. Ohne KI bleibt der gesamte Arbeitsablauf nutzbar. |

Die KI veröffentlicht und ändert nichts selbst. Für Wachstum zählt, ob ein überprüfter Schnittversuch je Plattform mehr direkt zurechenbare Follower oder Abos pro 1.000 Aufrufe bringt. Bis vergleichbare Daten vorliegen, bleiben KI-Vorschläge und Schnittideen ausdrücklich Hypothesen.

## P2: Resultate messen und daraus lernen

| Status | Arbeitspaket | Abnahme |
|---|---|---|
| Teilweise belegt | Video-Diagnose und übersichtlicher Vergleich | Reichweite, Einstieg, Bindung und Zuwachs getrennt einordnen. Vergleichsvideos, Fallzahl, Datenstand und alternative Erklärung nennen. Bindung nur dann sekundengenau auf Schnittmarken beziehen, wenn die Quelle die entsprechende Auflösung liefert. |
| Synthetisch geprüft, reale Versuche offen | Auswertbare Schnittversuche | Vor dem Test Änderung, Zielkennzahl, Vergleichsgruppe, Zeitfenster und Abbruchkriterium speichern. Möglichst ein Merkmal auf einmal ändern. Mindestens je ein vollständiger Versuch für eine TikTok- und eine YouTube-Reihe; auch negative oder unklare Ergebnisse behalten. Keine Doppeluploads zum Test. |
| Synthetisch geprüft, Lernzyklus offen | Wöchentlicher Lernbericht | Pro Plattform ein Ergebnis zum Beibehalten, ein konkreter nächster Versuch und eine offene Frage. Vergleiche mit zulässigen Daten und Abdeckung. Redaktionelle Regeln erst nach Freigabe übernehmen, versionieren, mit Nachprüfung und Rücknahme. Keine automatische Änderung der Veröffentlichungsfrequenz. |

## Reproduzierbare Prüfungen

- Der [Produktionsclient für Sveni](tools/SVENI.md) trennt einen belegten Uploadhinweis von der Verknüpfung eines geprüften Exports. Die [Bedientests](tools/test_zeitkante_operations.py) prüfen getrennte Zugänge, Vorschau, Bestätigung und Abbruch. Die [API-Tests](tests/test_studio_core.py) prüfen auch den Abgleich von Kanal, ID und Zeitquelle. Ein geprüfter Dateiname oder die Tonspur einer Plattformkopie ersetzt keinen Uploadbeleg. Die beiden realen Messabläufe bleiben offen.

- Das [Dashboard](tests/browser-dashboard.cjs) wurde auf 1.440 und 375 Pixeln mit getrennten Archiv- und Testdaten geprüft. Die [Betriebsanleitung](deploy/BETRIEB.md) beschreibt den Lauf und die [gekoppelte Rückwegprobe](deploy/rehearse-upgrade.sh).
- [Import](connectors/test_youtube_studio_shorts.py), [Kalenderberichte](connectors/test_youtube_studio_period.py), [TikTok-Einzelwerte](connectors/test_tiktok_studio.py) und [Auswertung](tests/test_observed.py) haben getrennte Testfälle. Der erste Import öffentlicher Shorts ist erfolgt. Die laufende Vollständigkeit des Archivs bleibt zu prüfen.
- Der [synthetische Messablauf](tests/test_jobs_e2e.py) prüft beide Plattformen, alle sechs Termine, Neustarts, Wiederholungen, widersprüchliche Werte und Rechte. Die [Medientests](tools/test_zeitkante_preflight.py) prüfen generierte Dateien. Für die reale Abnahme sind Upload-Zuordnung und tatsächliche Quellstände weiterhin separat erforderlich. Private Nachweise bleiben außerhalb des öffentlichen Repositories.

- [Redaktionsablauf](tests/test_editorial.py), [Wochenbericht](tests/test_weekly.py), [Versuchsgruppen](tests/test_trials.py) und [Quellensperre](tests/test_source_access.py) haben getrennte synthetische Prüfungen. Die [externe Sicherung](deploy/offsite/EXTERNE-SICHERUNG.md) wird nach dem Entschlüsseln über den [isolierten Restore](deploy/restore-check.sh) abgenommen. Fristen je Anbieter und separate Schlüsselverwahrung bleiben eigene Betriebsentscheidungen.

## Definition „vollständig“

1. Der gesamte erlaubte Ablauf funktioniert auf beiden Plattformen: **Quelle → Briefing → Schnittentwurf → geprüfter Export → separat verifizierte Veröffentlichung → Messung → nächste konkrete Empfehlung**. Für fehlende Plattformfelder existiert ein getesteter, ehrlicher Ersatzpfad mit klarer Anzeige.
2. Die beiden realen Plattform-Durchläufe, Zugriffs-/Wiederherstellungstests, Desktop- und Mobilabnahme und mindestens ein vollständiger wöchentlicher Lernzyklus sind nachvollziehbar belegt. Tests mit künstlichen Daten bleiben von realen Ergebnissen getrennt.
3. Kein offener Fehler gefährdet Rechte, Datenintegrität, Wiederherstellung oder die Aussage eines Clips. Verbleibende Plattformgrenzen sind ausdrücklich dokumentiert, nicht als erledigt versteckt. Betriebs-, Sicherungs- und Abnahmebericht liegen vor.

**Arbeitsreihenfolge:** zuerst YouTube-Archiv mit Tagespräzision und echte Kennzahlen ergänzen, danach reale Messaufträge abnehmen. Parallel die optionale KI-Schnittassistenz getrennt von den Messdaten aufbauen und real abnehmen. Danach pro Plattform je einen nachvollziehbaren Schnittversuch auswerten, bevor die Wochen- und Versuchslogik erweitert wird. Kleine geprüfte Änderungen auf `main`, vor jeder Freischaltung Zulässigkeit, Fehlerpfad und Rückweg prüfen. [Betriebsanleitung](deploy/BETRIEB.md) · [Produktionsclient](tools/PRODUKTION.md)
