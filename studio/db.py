from contextlib import contextmanager
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@contextmanager
def connection():
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5,
                         options="-c timezone=UTC -c statement_timeout=12000") as db:
        yield db


def migrate():
    root = Path(__file__).with_name("migrations")
    mode = os.environ.get("STUDIO_MODE", "live")
    if mode not in {"live", "test"}:
        raise RuntimeError("STUDIO_MODE must be live or test")
    with connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(173921027)")
        db.execute("CREATE TABLE IF NOT EXISTS studio_migrations (name text PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS studio_deployment (singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton), mode text NOT NULL)")
        db.execute("INSERT INTO studio_deployment(mode) VALUES (%s) ON CONFLICT DO NOTHING", (mode,))
        if db.execute("SELECT mode FROM studio_deployment").fetchone()["mode"] != mode:
            raise RuntimeError("Test- und Live-Datenbank dürfen nicht geteilt werden")
        for file in sorted(root.glob("[0-9]*.sql")):
            if not db.execute("SELECT 1 FROM studio_migrations WHERE name=%s", (file.name,)).fetchone():
                db.execute(file.read_text())
                db.execute("INSERT INTO studio_migrations VALUES (%s)", (file.name,))
        series = [
            ("der-wortlaut", "Der Wortlaut", "Frühe Bindung und geteilte Inhalte", "Aktueller O-Ton mit Anlass und notwendigem Kontext"),
            ("was-wurde-daraus", "Was wurde daraus?", "Wiederkehr und direkt zugeordnete Abos", "Frühere Aussage und den nächsten belegten Schritt zeigen"),
            ("ihr-fragt", "Ihr fragt – Zeitkante prüft", "Suchzugriffe nach 28 Tagen und beantwortete Fragen", "Wiederkehrende Fragen anhand einer Primärquelle beantworten"),
        ]
        for slug, title, metric, summary in series:
            db.execute("INSERT INTO series VALUES (%s,%s) ON CONFLICT DO NOTHING",
                       (slug, Jsonb({"title": title, "metric": metric, "summary": summary, "episodes": [], "review_at": None})))
