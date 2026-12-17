"""The database: a pool of Postgres connections shared carefully with Inbox Zero (db), this app's own tables
(SCHEMA, init_schema), its log (log) and the settings kept in the database (setting, set_setting)."""
import os, threading, time
from types import TracebackType
from typing import Any, Literal

import psycopg

from settings import env_number


class _Pool:
    """Postgres connections for this app, reused instead of opened per call: the database (and its max_connections)
    is shared with Inbox Zero, whose own pool must never be starved. `with db() as c:` keeps psycopg's contract: the
    block is one transaction, committed when it ends, rolled back on an exception; the connection then goes back to
    the pool instead of being closed.

    - At most DB_POOL_SIZE (default 10) idle connections are kept; one coming back to a full pool is closed.
    - A `with db()` in a thread that holds no connection yet waits (up to WAIT seconds) while DB_POOL_SIZE are in use.
      A nested one (a log line written inside a transaction) never waits, so nesting cannot deadlock, and it gets its
      own connection: the inner block never commits the outer one. After WAIT the caller is served anyway.
    - A broken connection is never handed out or kept: one psycopg reports closed or broken is dropped, and one idle
      for more than PING_AFTER seconds is checked with SELECT 1 first (Postgres restarted, an idle timeout) and
      replaced by a fresh one if that fails. One that breaks mid-block raises there, as before, and is dropped."""
    PING_AFTER, WAIT = 30.0, 10.0

    def __init__(self, size: int | None = None) -> None:
        self.size = env_number("DB_POOL_SIZE", 10, 1, 1000) if size is None else max(1, int(size))
        self.lock, self.busy = threading.Lock(), 0
        self.idle: list[tuple[Any, float]] = []   # (connection, when it came back)
        self.free = threading.Condition(self.lock)
        self.local = threading.local()   # .depth: connections this thread holds right now

    def _open(self) -> Any:
        return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10, autocommit=False)

    @staticmethod
    def _bad(conn: Any) -> bool:
        return bool(conn.closed or conn.broken)

    def _drop(self, conn: Any) -> None:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - it is going away anyway
            pass

    def get(self) -> Any:
        depth = getattr(self.local, "depth", 0)
        with self.lock:
            if depth == 0:   # a thread's first connection waits its turn; a nested one never does
                end = time.monotonic() + self.WAIT
                while self.busy >= self.size and time.monotonic() < end:
                    self.free.wait(max(0.0, end - time.monotonic()))
            self.busy += 1
            conn, at = self.idle.pop() if self.idle else (None, 0.0)
        self.local.depth = depth + 1
        try:
            if conn is not None and not self._bad(conn) and time.monotonic() - at > self.PING_AFTER:
                try:
                    conn.execute("SELECT 1")
                    conn.rollback()
                except psycopg.Error:
                    self._drop(conn)
                    conn = None
            if conn is None or self._bad(conn):
                if conn is not None:
                    self._drop(conn)
                conn = self._open()
            return conn
        except BaseException:
            self._release()
            raise

    def _release(self) -> None:
        self.local.depth = max(0, getattr(self.local, "depth", 1) - 1)
        with self.lock:
            self.busy = max(0, self.busy - 1)
            self.free.notify()

    def put(self, conn: Any) -> None:
        keep = False
        try:
            keep = not self._bad(conn) and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        except Exception:  # noqa: BLE001
            keep = False
        with self.lock:
            if keep and len(self.idle) < self.size:
                self.idle.append((conn, time.monotonic()))
                conn = None
        if conn is not None:
            self._drop(conn)
        self._release()

    def close_all(self) -> None:
        with self.lock:
            idle, self.idle = self.idle, []
        for conn, _ in idle:
            self._drop(conn)


class _Checkout:
    """What db() returns: `with db() as c` gives a pooled psycopg connection, one transaction per block."""
    __slots__ = ("conn",)

    def __enter__(self) -> Any:
        self.conn = POOL_DB.get()
        return self.conn

    def __exit__(self, kind: type[BaseException] | None, value: BaseException | None,
                 tb: TracebackType | None) -> Literal[False]:
        conn, self.conn = self.conn, None
        try:
            if kind is None:
                conn.commit()
            elif not POOL_DB._bad(conn):
                conn.rollback()
        except BaseException:
            POOL_DB._drop(conn)   # a failed commit or rollback: this connection is not reused
            POOL_DB._release()
            if kind is None:
                raise
            return False
        POOL_DB.put(conn)
        return False


POOL_DB = _Pool()


def db() -> _Checkout:
    return _Checkout()


# The "unified" schema itself is created (owned by this app's role) by the setup script: the role has no CREATE right on
# the database, and CREATE SCHEMA IF NOT EXISTS checks that right even when the schema exists.
SCHEMA = """
CREATE TABLE IF NOT EXISTS unified.rule_map (
  master_rule_id text NOT NULL, account_id text NOT NULL, target_rule_id text NOT NULL,
  hash text NOT NULL, synced_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (master_rule_id, account_id));
CREATE TABLE IF NOT EXISTS unified.rule_include (
  master_rule_id text NOT NULL, account_id text NOT NULL, PRIMARY KEY (master_rule_id, account_id));
ALTER TABLE unified.rule_map ADD COLUMN IF NOT EXISTS adopted boolean NOT NULL DEFAULT false;
ALTER TABLE unified.rule_include ADD COLUMN IF NOT EXISTS outbound boolean NOT NULL DEFAULT false;
ALTER TABLE unified.rule_include ADD COLUMN IF NOT EXISTS outbound_key text;
CREATE TABLE IF NOT EXISTS unified.log (
  id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), kind text NOT NULL, account text, msg text NOT NULL);
CREATE TABLE IF NOT EXISTS unified.settings (k text PRIMARY KEY, v text NOT NULL);
CREATE TABLE IF NOT EXISTS unified.msg (
  account_id text NOT NULL, id text NOT NULL, thread_id text NOT NULL, ts timestamptz NOT NULL,
  from_addr text NOT NULL, from_name text, domain text NOT NULL, unread boolean NOT NULL, inbox boolean NOT NULL,
  unsub text, unsub_post boolean NOT NULL DEFAULT false, PRIMARY KEY (account_id, id));
CREATE INDEX IF NOT EXISTS msg_from ON unified.msg (from_addr);
ALTER TABLE unified.msg ADD COLUMN IF NOT EXISTS subject text;
ALTER TABLE unified.msg ADD COLUMN IF NOT EXISTS snippet text;
CREATE INDEX IF NOT EXISTS msg_ts ON unified.msg (ts);
CREATE TABLE IF NOT EXISTS unified.ai_plan (
  addr text PRIMARY KEY, plan jsonb NOT NULL, status text NOT NULL DEFAULT 'new', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS unified.ai_sort (
  addr text PRIMARY KEY, rule text NOT NULL, action text NOT NULL, last_ts timestamptz, status text NOT NULL DEFAULT 'sorting',
  done int NOT NULL DEFAULT 0, total int NOT NULL DEFAULT 0, kept int NOT NULL DEFAULT 0, updated_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE unified.ai_sort ADD COLUMN IF NOT EXISTS retries int NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS unified.ai_sorted (
  addr text NOT NULL, rule_key text NOT NULL, account_id text NOT NULL, id text NOT NULL,
  at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (account_id, id, rule_key));
CREATE TABLE IF NOT EXISTS unified.protected (
  key text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS unified.action_log (
  id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), account_id text NOT NULL, note text NOT NULL DEFAULT '',
  add_labels text[] NOT NULL, remove_labels text[] NOT NULL, ids text[] NOT NULL, undone_at timestamptz);
ALTER TABLE unified.action_log ADD COLUMN IF NOT EXISTS undo_started_at timestamptz;
CREATE TABLE IF NOT EXISTS unified.rule_backup (
  id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), account_id text NOT NULL, rule_id text NOT NULL,
  reason text NOT NULL DEFAULT '', rule jsonb NOT NULL, actions jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS unified.filter (
  account_id text NOT NULL, filter_id text NOT NULL, addr text NOT NULL, kind text NOT NULL, source text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (account_id, filter_id));
CREATE INDEX IF NOT EXISTS filter_addr ON unified.filter (addr);
CREATE TABLE IF NOT EXISTS unified.sender_seen (
  account_id text NOT NULL, id text NOT NULL, from_addr text, seen_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (account_id, id));
CREATE INDEX IF NOT EXISTS sender_seen_from ON unified.sender_seen (from_addr);
CREATE TABLE IF NOT EXISTS unified.quarantine_archived (
  account_id text NOT NULL, id text NOT NULL, at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (account_id, id));
ALTER TABLE unified.quarantine_archived ADD COLUMN IF NOT EXISTS left_at timestamptz;
CREATE TABLE IF NOT EXISTS unified.protect_pending (
  key text NOT NULL, account_id text NOT NULL, error text, attempts int NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (key, account_id));
CREATE TABLE IF NOT EXISTS unified.collect_state (
  account_id text PRIMARY KEY, newest timestamptz, oldest timestamptz, backfill_done boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now(), error text);
"""


def init_schema() -> None:
    with db() as c:
        c.execute(SCHEMA)


def log(kind: str, msg: str, account: str | None = None) -> None:
    print(f"[{kind}] {account or '-'} {msg}", flush=True)
    try:
        with db() as c:
            c.execute("INSERT INTO unified.log (kind, account, msg) VALUES (%s, %s, %s)", (kind, account, msg[:2000]))
            c.execute("DELETE FROM unified.log WHERE at < now() - interval '30 days'")
    except Exception:  # noqa: BLE001 - logging must not break the caller
        pass


def setting(k: str, default: str | None = None) -> str | None:
    with db() as c:
        r = c.execute("SELECT v FROM unified.settings WHERE k = %s", (k,)).fetchone()
    value: str | None = r[0] if r else default
    return value


def set_setting(k: str, v: object) -> None:
    with db() as c:
        c.execute("INSERT INTO unified.settings (k, v) VALUES (%s, %s) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
                  (k, str(v)))
