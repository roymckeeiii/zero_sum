"""Settings read from the environment once, at start: whose rules are copied (MASTER_EMAIL), whose mailboxes this
app may use (ACCOUNT_OWNERS), and env_number for every number setting. The settings kept in the database
(unified.settings) are read with database.setting."""
import os
from typing import overload

MASTER = os.environ.get("MASTER_EMAIL", "").strip().lower()  # whose rules are copied to the others; empty = no rule sync
# Optional tenant scope: Inbox Zero user ids and/or login e-mails whose linked mailboxes this app may use. Empty (the
# default) = every Google mailbox in the database, as before: fine when the Inbox Zero instance has one user.
OWNERS = [x.strip() for x in os.environ.get("ACCOUNT_OWNERS", "").split(",") if x.strip()]


@overload
def env_number(name: str, default: int, low: int, high: int) -> int: ...
@overload
def env_number(name: str, default: float, low: float, high: float, kind: type[float]) -> float: ...
def env_number(name: str, default: float, low: float, high: float, kind: type[float] = int) -> float:
    """A number setting from the environment (unset or empty: `default`), from `low` to `high`. Anything else (not a
    number, NaN, infinity, out of range) stops the app at start with a sentence naming the setting: a zero or negative
    interval ran a job in a tight loop, a zero Gmail rate divided by zero on every call, and a SENDER_WAIT of -1 made
    a busy sender's action wait forever. Every number setting is read through here."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value: float | None = kind(raw)
    except (ValueError, OverflowError):
        value = None
    if value is None or value != value or not low <= value <= high:   # value != value: NaN
        what = "a whole number" if kind is int else "a number"
        raise SystemExit(f"zero-sum: {name} must be {what} from {low} to {high}, not {raw[:40]!r}")
    return value
