"""The work migrations live outside the corpus ledger, so corpus health never requires them."""
from __future__ import annotations

from fa import db, operations
from fa.user_work import schema


class Ledger:
    """A corpus database whose ledger holds exactly the top-level sql/*.sql files."""

    def __init__(self):
        self.names = sorted(path.name for path in db.SQL_DIR.glob("*.sql"))

    def execute(self, sql, params=None):
        names = self.names

        class Result:
            def fetchall(self):
                return [(name,) for name in names]

            def fetchone(self):
                return (1, 1, 0, 1, 1, 0, 0, None, 1, 0, 0)
        return Result()

    def close(self):
        pass


def test_the_corpus_ledger_excludes_the_work_migrations():
    names = {path.name for path in db.SQL_DIR.glob("*.sql")}
    assert names & {"017_user_work.sql", "018_alerts.sql"} == set()


def test_the_work_ledger_holds_017_and_018_in_order():
    assert schema.work_migrations()[:2] == ["017_user_work.sql", "018_alerts.sql"]


def test_corpus_health_without_the_work_migrations_reports_none_missing():
    snapshot = operations.health_snapshot(Ledger)
    assert (snapshot.status, snapshot.migrations, snapshot.reasons) == ("ready", "current", ())
