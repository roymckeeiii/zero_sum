"""One message as the page shows it (meta), read from Gmail's metadata and cached for two minutes per message. Used
by the merged inbox and by the cleanup modules, so it has its own module and imports neither of them."""
import email.utils, time
from collections.abc import Collection
from typing import Any

from core import gmail, header, labels

Item = dict[str, Any]   # a message as the page gets it (meta())

_meta: dict[tuple[str, str], tuple[float, Item]] = {}  # (account id, message id) -> (time, item)


def folder_of(label_ids: Collection[str]) -> str:
    """Where a message lives, for search results: Trash/Spam win, then Inbox, Sent, Drafts, else Archived."""
    for sys_id, name in (("TRASH", "Trash"), ("SPAM", "Spam"), ("INBOX", "Inbox"), ("SENT", "Sent"), ("DRAFT", "Drafts")):
        if sys_id in label_ids:
            return name
    return "Archived"


def recipients(to_header: str | None) -> str:
    """Display form of a To header: names (or addresses), comma-separated, at most 3 then "+N"."""
    people = [n or a for n, a in email.utils.getaddresses([to_header or ""]) if n or a]
    return ", ".join(people[:3]) + (f" +{len(people) - 3}" if len(people) > 3 else "")


def meta(account: dict[str, Any], mid: str) -> Item:
    k = (account["id"], mid)
    t, cached = _meta.get(k, (0, None))
    if cached and time.time() - t < 120:
        return cached
    m = gmail(account["id"], f"/messages/{mid}?format=metadata&metadataHeaders=From&metadataHeaders=To&metadataHeaders=Subject")
    hs = m.get("payload", {}).get("headers", [])
    name, addr = email.utils.parseaddr(header(hs, "from"))
    lab = labels(account["id"])
    ids = m.get("labelIds", [])
    item = {"account": account["id"], "email": account["email"], "id": m["id"], "threadId": m["threadId"],
            "from": name or addr, "fromAddr": addr, "to": recipients(header(hs, "to")), "subject": header(hs, "subject") or "(no subject)",
            "snippet": m.get("snippet", ""), "ts": int(m.get("internalDate", 0)) // 1000,
            "unread": "UNREAD" in ids, "starred": "STARRED" in ids, "folder": folder_of(ids),
            "labels": sorted(lab[x] for x in ids if x in lab)}
    _meta[k] = (time.time(), item)
    if len(_meta) > 20000:
        _meta.clear()
    return item


def forget(account_id: str, mid: str) -> None:
    """Drop one message from the cache (it moved)."""
    _meta.pop((account_id, mid), None)


def forget_thread(account_id: str, thread_id: str) -> None:
    """Drop every cached message of one thread (the thread moved)."""
    for k in [k for k, (_, it) in list(_meta.items()) if it["threadId"] == thread_id and k[0] == account_id]:
        _meta.pop(k, None)
