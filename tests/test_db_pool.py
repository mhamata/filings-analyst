"""Connections are pooled per process; call sites keep connect()/close()."""
from fa import db


class _FakeInfo:
    def __init__(self, status):
        self.transaction_status = status


class _FakeConn:
    def __init__(self, in_transaction=False):
        self.committed = self.rolled_back = self.closed = False
        from psycopg.pq import TransactionStatus
        self.info = _FakeInfo(TransactionStatus.INTRANS if in_transaction else TransactionStatus.IDLE)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True

    def execute(self, sql):
        return sql


class _FakePool:
    def __init__(self):
        self.returned = []

    def putconn(self, conn):
        self.returned.append(conn)


def test_close_returns_the_connection_to_the_pool_once():
    pool, conn = _FakePool(), _FakeConn()
    pooled = db.PooledConnection(pool, conn)
    assert pooled.execute("select 1") == "select 1"      # attribute delegation
    pooled.close()
    pooled.close()
    assert pool.returned == [conn] and conn.closed is False


def test_with_block_commits_on_success_and_rolls_back_on_error():
    pool, conn = _FakePool(), _FakeConn()
    with db.PooledConnection(pool, conn):
        pass
    assert conn.committed and pool.returned == [conn]

    pool, conn = _FakePool(), _FakeConn()
    try:
        with db.PooledConnection(pool, conn):
            raise ValueError("boom")
    except ValueError:
        pass
    assert conn.rolled_back and pool.returned == [conn]


def test_connect_hands_out_pooled_connections(monkeypatch):
    class Pool:
        def __init__(self):
            self.handed = 0

        def getconn(self):
            self.handed += 1
            return _FakeConn()

        def putconn(self, conn):
            pass

    from types import SimpleNamespace
    pool = Pool()
    monkeypatch.setattr(db, "_get_pool", lambda: pool)
    monkeypatch.setattr(db, "settings", SimpleNamespace(database_url="postgresql://x"))
    monkeypatch.delenv("DB_POOL", raising=False)
    first = db.connect(); first.close()
    second = db.connect(); second.close()
    assert pool.handed == 2 and isinstance(first, db.PooledConnection)


def test_a_read_left_in_a_transaction_is_rolled_back_before_return():
    pool, conn = _FakePool(), _FakeConn(in_transaction=True)
    db.PooledConnection(pool, conn).close()
    assert conn.rolled_back and pool.returned == [conn]
