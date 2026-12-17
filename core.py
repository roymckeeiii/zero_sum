"""Shared plumbing for Zero Sum. The parts live in their own modules and are re-exported here, so `from core import
...` keeps working: settings.py (environment settings), database.py (Postgres pool, schema, log, stored settings) and
mailclient.py (linked accounts, Google tokens, Gmail calls and rate limit). What is left here are small helpers with no
other home and the shared worker pool."""
import re, secrets, string
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from database import POOL_DB, SCHEMA, _Checkout, _Pool, db, init_schema, log, set_setting, setting
from mailclient import (ACC, GMAIL, Accounts, Bucket, GmailError, _bucket_lock, _buckets, _cost, _idempotent, _labels,
                        accounts_query, decrypt, gmail, gmail_list, gmail_spare, key, label_id, labels)
from settings import MASTER, OWNERS, env_number

__all__ = ["ACC", "GMAIL", "MASTER", "OWNERS", "POOL", "POOL_DB", "SCHEMA", "Accounts", "Bucket", "GmailError",
           "_Checkout", "_Pool", "_bucket_lock", "_buckets", "_cost", "_idempotent", "_labels", "accounts_query",
           "best_effort", "db", "decrypt", "env_number", "gmail", "gmail_list", "gmail_spare", "header", "init_schema", "key",
           "label_id", "labels", "log", "new_id", "pg_text", "record_id", "set_setting", "setting"]

POOL = ThreadPoolExecutor(max_workers=24)
T = TypeVar("T")


def best_effort(fn: Callable[[], T], default: T, on_error: Callable[[Exception], object] | None = None) -> T:
    """fn(), or `default` when it raises any error (after on_error(e), when given). For reads where one account or
    message that cannot answer must not stop the rest: a badge, a preview, a list. The one place such a read drops
    an error, so each caller says why it may."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - see above: callers choose this on purpose
        if on_error:
            on_error(e)
        return default


def new_id() -> str:
    """cuid-like id (Inbox Zero uses cuid(); any unique text works for its text primary keys)."""
    return "c" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(24))


def record_id(value: object) -> int:
    """The id of one stored row (a journal entry, a rule backup) as a request sends it: a whole number, or its digits
    as text. Anything else (true, a list, null, 7.5) is a bad request, raised as ValueError (400), never a server error
    or a different row (int(true) is 1)."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}", value):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2 ** 63:
        raise ValueError("bad id")
    return value


def pg_text(value: object, limit: int | None = None) -> str:
    """Text from a message (a header, the preview) as Postgres can store it: NUL removed (a text column cannot hold
    one) and lone surrogates replaced (not encodable as UTF-8), cut to `limit` characters. Either failed the whole
    INSERT, and a batch that fails on every run stops the collector there for good."""
    s = re.sub(r"[\ud800-\udfff]", "\ufffd", str(value or "").replace("\x00", ""))
    return s[:limit] if limit is not None else s


def header(headers: list[dict[str, Any]], name: str) -> str:
    for h in headers:
        if h["name"].lower() == name:
            value: str = h["value"]
            return value
    return ""
