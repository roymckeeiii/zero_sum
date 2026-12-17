"""The Gmail side: the linked accounts and their Google tokens (ACC), Inbox Zero's token encryption (decrypt), the
per-account Gmail rate limit (Bucket), and the Gmail API calls themselves (gmail, gmail_list, labels, label_id).

Tokens: Inbox Zero stores Account.access_token / refresh_token encrypted by apps/web/utils/encryption.ts (v2.25.8):
AES-256-GCM, key = scrypt(EMAIL_ENCRYPT_SECRET, EMAIL_ENCRYPT_SALT, 32) with Node's defaults (N=16384, r=8, p=1),
stored as hex IV(16) + tag(16) + ciphertext. Refreshed access tokens are kept in memory only: this app never writes
the Account table, so it cannot break Inbox Zero's own logins.
"""
import datetime, hashlib, json, os, random, re, threading, time, urllib.error, urllib.parse, urllib.request
from collections.abc import Callable
from typing import Any, Literal, overload

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from database import db
from settings import MASTER, OWNERS, env_number

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
_key: bytes | None = None


def key() -> bytes:
    global _key
    if _key is None:
        _key = hashlib.scrypt(os.environ["EMAIL_ENCRYPT_SECRET"].encode(), salt=os.environ["EMAIL_ENCRYPT_SALT"].encode(),
                              n=16384, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
    return _key


def decrypt(value: str | None) -> str | None:
    """Inbox Zero token: "v1:<hex>" (v2.30+, versioned keys; only v1 exists), legacy "<hex>", or plaintext."""
    if not value:
        return None
    m = re.fullmatch(r"v(\d+):([0-9a-fA-F]+)", value)
    if m:
        if m.group(1) != "1":
            raise ValueError(f"unknown Inbox Zero encryption version v{m.group(1)}: update Zero Sum")
        value = m.group(2)
    try:
        b = bytes.fromhex(value)
    except ValueError:
        return value if re.match(r"^(ya29\.|1//)", value) else None  # an unencrypted token
    try:
        return AESGCM(key()).decrypt(b[:16], b[32:] + b[16:32], None).decode()
    except Exception:  # noqa: BLE001 - wrong key / corrupted value
        return None


def accounts_query(owners: list[str] | None = None) -> tuple[str, tuple[list[str], ...]]:
    """(sql, params) for the one query that decides which mailboxes exist for this app."""
    owners = OWNERS if owners is None else owners
    sql = ('SELECT ea.id, ea.email, ea.name, a.access_token, a.refresh_token, a.expires_at '
           'FROM "EmailAccount" ea JOIN "Account" a ON a.id = ea."accountId" WHERE a.provider = \'google\'')
    params: tuple[list[str], ...] = ()
    if owners:
        sql += (' AND (ea."userId" = ANY(%s) OR ea."userId" IN '
                '(SELECT u.id FROM "User" u WHERE lower(u.email) = ANY(%s)))')
        params = ([o for o in owners if "@" not in o], [o.lower() for o in owners if "@" in o])
    return sql + " ORDER BY ea.email", params


class Accounts:
    """The linked Gmail accounts (EmailAccount + its Google Account row), cached for a minute."""

    def __init__(self) -> None:
        self.lock, self.at = threading.Lock(), 0.0
        self.rows: list[dict[str, Any]] = []
        self.tokens: dict[str, tuple[str, float]] = {}   # account id -> (access token, when it expires)
        self.refreshing: dict[str, threading.Lock] = {}   # account id -> its refresh lock
        self.refreshed: dict[str, float] = {}   # account id -> when its token was last refreshed

    def _load(self) -> None:
        with self.lock:
            if time.time() - self.at > 60:
                with db() as c:
                    self.rows = [dict(zip(("id", "email", "name", "access", "refresh", "expires"), r))
                                 for r in c.execute(*accounts_query()).fetchall()]
                self.at = time.time()

    def list(self) -> list[dict[str, Any]]:
        self._load()
        return [{"id": r["id"], "email": r["email"], "name": r["name"], "master": r["email"].lower() == MASTER}
                for r in self.rows]

    def master(self) -> dict[str, Any] | None:
        return next((a for a in self.list() if a["master"]), None)

    def row(self, account_id: str) -> dict[str, Any]:
        self._load()
        for r in self.rows:
            if r["id"] == account_id:
                return r
        raise KeyError("unknown account")

    def email(self, account_id: str) -> str:
        email: str = self.row(account_id)["email"]
        return email

    FORCE_MIN = 10   # seconds: a forced refresh right after another one hands out that one's fresh token

    def token(self, account_id: str, force: bool = False) -> str:
        """A Google access token for the account. One refresh per account at a time: requests that find it expired
        together (the collector reads 8 messages at once), or get a 401 together (`force`), wait for that one refresh
        and share its token, instead of each asking Google."""
        with self.lock:
            lock = self.refreshing.setdefault(account_id, threading.Lock())
        with lock:
            return self._token(account_id, force)

    def _token(self, account_id: str, force: bool) -> str:
        r = self.row(account_id)
        tok: str | None
        tok, exp = self.tokens.get(account_id, (None, 0.0))
        if force and tok and time.time() - self.refreshed.get(account_id, 0) < self.FORCE_MIN:
            return tok
        if tok and exp > time.time() + 60 and not force:
            return tok
        exp_at = r["expires"]
        if exp_at is not None and exp_at.tzinfo is None:   # Inbox Zero keeps expires_at as UTC with no time zone
            exp_at = exp_at.replace(tzinfo=datetime.timezone.utc)
        if not force and exp_at and exp_at.timestamp() > time.time() + 120:
            tok = decrypt(r["access"])
            if tok:
                self.tokens[account_id] = (tok, exp_at.timestamp())
                return tok
        refresh = decrypt(r["refresh"])
        if not refresh:
            raise PermissionError(f"no usable Google login for {r['email']}: re-link it in Inbox Zero")
        body = urllib.parse.urlencode({"client_id": os.environ["GOOGLE_CLIENT_ID"],
                                       "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                                       "refresh_token": refresh, "grant_type": "refresh_token"}).encode()
        try:
            with urllib.request.urlopen("https://oauth2.googleapis.com/token", body, timeout=20) as resp:
                d = json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:   # Google busy: nothing is wrong with the login, try again later
                raise RuntimeError(f"Google's sign-in service is busy ({e.code}) for {r['email']}: trying again later") from None
            raise PermissionError(f"Google refused the login for {r['email']} ({e.code}): re-link it in Inbox Zero") from None
        except ValueError:   # not JSON
            d = None
        if not isinstance(d, dict) or not isinstance(d.get("access_token"), str) or not d["access_token"]:
            raise PermissionError(f"Google answered the login refresh for {r['email']} without a token: re-link it in "
                                  "Inbox Zero if this keeps happening")
        try:
            life = int(d.get("expires_in", 3600))
        except (TypeError, ValueError):
            life = 3600
        tok = d["access_token"]
        self.tokens[account_id] = (tok, time.time() + life)
        self.refreshed[account_id] = time.time()
        return tok


ACC = Accounts()


class Bucket:
    """Per-account token bucket in Gmail quota units. Gmail allows 15,000 units per user per minute (250/s), and
    Inbox Zero spends from the same per-user quota, so this keeps well below: GMAIL_UNITS_PER_SEC (default 50)."""
    RATE = env_number("GMAIL_UNITS_PER_SEC", 50.0, 0.01, 10000.0, float)
    # the clock, as attributes so a test can give one bucket a virtual clock instead of waiting in real time
    now: Callable[[], float] = staticmethod(time.monotonic)
    sleep: Callable[[float], None] = staticmethod(time.sleep)

    def __init__(self) -> None:
        self.lock, self.tokens, self.at = threading.Lock(), self.RATE * 5, self.now()
        self.spare_after = 0.0   # spare() lets no other caller go before this (monotonic seconds)

    def take(self, cost: float) -> None:
        cost = min(cost, self.RATE * 5)   # dearer than a full bucket (a low GMAIL_UNITS_PER_SEC): wait for it to fill
        while True:
            with self.lock:
                now = self.now()
                self.tokens = min(self.RATE * 5, self.tokens + (now - self.at) * self.RATE)
                self.at = now
                if self.tokens >= cost:
                    self.tokens -= cost
                    return
                wait = (cost - self.tokens) / self.RATE
            self.sleep(wait)

    def spare(self, timeout: float, cost: float = 0) -> bool:
        """Wait until the bucket is at least half full, i.e. nothing else is spending this account's quota right now,
        and take nothing. True when it is, False after `timeout` seconds. `cost` is about how many units the caller
        spends next: no other spare() caller is let go until the bucket has had time to earn them back (cost / RATE
        seconds), so several jobs waiting on the same account start one after another, not all at once.
        Background work calls this before each small step, so it only starts a step while the quota is idle. Nothing
        is reserved: a request (or the collector) starting during that step shares the bucket with it for those few
        seconds."""
        end = self.now() + timeout
        while True:
            with self.lock:
                now = self.now()
                self.tokens = min(self.RATE * 5, self.tokens + (now - self.at) * self.RATE)
                self.at = now
                if self.tokens >= self.RATE * 2.5 and now >= self.spare_after:
                    self.spare_after = now + cost / self.RATE
                    return True
                wait = max((self.RATE * 2.5 - self.tokens) / self.RATE, self.spare_after - now)
            left = end - self.now()
            if left <= 0:
                return False
            self.sleep(min(wait + random.uniform(0.1, 0.5), left))   # spread out: waiters do not all wake together


_buckets: dict[str, Bucket] = {}
_bucket_lock = threading.Lock()


def gmail_spare(account_id: str, timeout: float = 300, cost: float = 0) -> bool:
    """Bucket.spare for one account: wait until its Gmail quota is not being used by anything else."""
    with _bucket_lock:
        bucket = _buckets.setdefault(account_id, Bucket())
    return bucket.spare(timeout, cost)


def _cost(method: str, path: str) -> int:
    """Approximate Gmail API quota units (developers.google.com/gmail/api/reference/quota)."""
    p = path.split("?")[0]
    if "batchModify" in p:
        return 50
    if p.startswith("/labels"):
        return 1 if method == "GET" else 5
    if method == "POST":
        return 10
    return 5


def _idempotent(method: str, path: str) -> bool:
    """Can this request be sent twice with the same result as once?"""
    return method in ("GET", "PUT", "DELETE") or path.split("?")[0].rsplit("/", 1)[-1] in (
        "batchModify", "modify", "trash", "untrash")


class GmailError(RuntimeError):
    """Gmail refused a request. `retried`: the answer came to a repeat of a try that may already have been applied."""
    retried = False


def gmail(account_id: str, path: str, method: str = "GET", body: object = None, retry: bool = True) -> dict[str, Any]:
    with _bucket_lock:
        bucket = _buckets.setdefault(account_id, Bucket())
    req = urllib.request.Request(GMAIL + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {ACC.token(account_id, force=not retry)}",
                                          "Content-Type": "application/json"})
    maybe_applied = False   # an earlier try got an answer that does not say whether Gmail did the work
    attempt, refreshed = 0, not retry
    while True:
        bucket.take(_cost(method, path))
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                answer: dict[str, Any] = json.loads(raw) if raw else {}   # Gmail answers with an object
                return answer
        except urllib.error.HTTPError as e:
            if e.code == 401 and not refreshed:
                # asked again here with a fresh token, so what the earlier tries may have done (maybe_applied) is kept
                refreshed = True
                req.add_header("Authorization", f"Bearer {ACC.token(account_id, force=True)}")
                continue
            detail = e.read()[:300].decode("utf-8", "replace")
            low = detail.lower()
            limited = e.code == 429 or (e.code == 403 and ("ratelimit" in low.replace(" ", "") or "quota exceeded" in low))
            # 502 / 504: a gateway gave up, but Gmail may have done the work: asked again only when doing it twice is
            # harmless (a read, a label change); a new filter or label would be made twice, or fail as "exists"
            busy = e.code in (500, 503) or (e.code in (502, 504) and _idempotent(method, path))
            if (limited or busy) and attempt < 5:  # quota is per minute: back off up to a minute
                # a rate limit is a refusal (nothing was done); a 5xx may come after the work was done
                maybe_applied = maybe_applied or busy
                time.sleep(min(60, 4 * 2 ** attempt) if limited else 2 ** attempt)
                attempt += 1
                continue
            err = GmailError(f"Gmail {method} {path.split('?')[0]}: {e.code} {detail}")
            err.retried = maybe_applied   # this answer came to a repeat of a try that may have been applied
            raise err from None
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            # no answer at all (reset, timeout, DNS): a read is simply asked again; a change is not, since Gmail may
            # have applied it before the connection dropped, and the caller decides what to do about that
            if method == "GET" and attempt < 5:
                time.sleep(2 ** attempt)
                attempt += 1
                continue
            raise


def gmail_list(account_id: str, path: str, key_: str, limit: int) -> list[Any]:
    """Page through a Gmail list endpoint (messages, threads) up to `limit` items."""
    out: list[Any] = []
    token = None
    sep = "&" if "?" in path else "?"
    while len(out) < limit:
        p = f"{path}{sep}maxResults={min(500, limit - len(out))}" + (f"&pageToken={urllib.parse.quote(token, safe='')}" if token else "")
        d = gmail(account_id, p)
        out += d.get(key_, [])
        token = d.get("nextPageToken")
        if not token:
            break
    return out


_labels: dict[str, tuple[float, dict[str, str]]] = {}   # account id -> (when read, {label id: name})


def labels(account_id: str, fresh: bool = False) -> dict[str, str]:
    """{label id: name} for the account's user labels, cached 10 min."""
    m: dict[str, str] | None
    t, m = _labels.get(account_id, (0.0, None))
    if fresh or m is None or time.time() - t > 600:
        m = {l["id"]: l["name"] for l in gmail(account_id, "/labels").get("labels", []) if l.get("type") == "user"}
        _labels[account_id] = (time.time(), m)
    return m


@overload
def label_id(account_id: str, name: str, create: Literal[True] = True) -> str: ...
@overload
def label_id(account_id: str, name: str, create: bool) -> str | None: ...
def label_id(account_id: str, name: str, create: bool = True) -> str | None:
    """Gmail label id for `name` in this account; creates the label when missing (nested names like A/B work)."""
    for lid, n in labels(account_id).items():
        if n.lower() == name.lower():
            return lid
    for lid, n in labels(account_id, fresh=True).items():
        if n.lower() == name.lower():
            return lid
    if not create:
        return None
    try:
        d = gmail(account_id, "/labels", "POST", {"name": name, "labelListVisibility": "labelShow",
                                                   "messageListVisibility": "show"})
    except RuntimeError as e:   # made meanwhile (or by a first try whose answer was lost): use that one
        if ": 409 " not in str(e) and "exists" not in str(e).lower():
            raise
        found = [lid for lid, n in labels(account_id, fresh=True).items() if n.lower() == name.lower()]
        if not found:
            raise
        return found[0]
    labels(account_id, fresh=True)
    made: str = d["id"]
    return made
