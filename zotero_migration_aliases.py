"""Exact, verified migration aliases; original and mutable Zotero note are never deleted."""
from contextlib import contextmanager
import argparse
import fcntl
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from db import STATE, connect

TAG = "飞书迁移"
FILE = STATE / "zotero-feishu-import-aliases.json"
TOKEN = re.compile(r"[A-Za-z0-9]{12,80}\Z")
KEY = re.compile(r"[A-Z0-9]{8}\Z")
HASH = re.compile(r"[a-f0-9]{64}\Z")


def content_hash(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class _OriginLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = set()

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href") or ""
        try:
            u = urlsplit(href)
            host = u.hostname or ""
        except ValueError:
            return
        if u.scheme != "https" or u.username is not None or u.password is not None:
            return
        if not (host == "feishu.cn" or host.endswith(".feishu.cn") or
                host == "larksuite.com" or host.endswith(".larksuite.com")):
            return
        m = re.fullmatch(r"/mindnotes/([A-Za-z0-9]{12,80})/?", u.path)
        if m:
            self.tokens.add(m.group(1))


def origin_tokens(note):
    p = _OriginLinks()
    p.feed(note)
    return p.tokens


def origin_match(item, token):
    return item.get("itemType") == "note" and any(
        t.get("tag") == TAG for t in item.get("tags", [])
    ) and token in origin_tokens(item.get("note") or "")


def live_origin(db, token):
    return db.execute("""SELECT s.id,s.fingerprint,s.locator
                         FROM sources s
                         WHERE s.id=? AND s.feed='feishu' AND s.kind IN ('mindnote','mindnotes')
                           AND s.state='indexed'
                           AND COALESCE(json_extract(s.meta,'$.coverage'),'')
                                 NOT IN ('metadata','元数据','标题')
                           AND EXISTS(SELECT 1 FROM passages p WHERE p.source=s.id
                                      AND p.anchor<>'标题' AND length(trim(p.text))>0)""",
                      ("feishu:" + token,)).fetchone()


def load_aliases():
    try:
        doc = json.loads(FILE.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {} # fail open: continue indexing rather than losing evidence


def matched_duplicate(db, item, aliases):
    """Only suppress an unchanged, explicitly registered import with an available source."""
    reg = aliases.get(item.get("key"))
    if not isinstance(reg, dict):
        return None
    token = reg.get("token")
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None
    raw = item.get("note")
    if not isinstance(raw, str) or content_hash(raw) != reg.get("note_sha256"):
        return None
    if not origin_match(item, token):
        return None
    src = live_origin(db, token)
    if src and src["fingerprint"] == reg.get("origin_fingerprint"):
        return src


@contextmanager
def _locked_registry():
    STATE.mkdir(parents=True, exist_ok=True)
    lock_path = STATE / "zotero-feishu-import-aliases.lock"
    with lock_path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def register(rows, get_item, dry_run=False):
    new, existing, failures = [], [], []
    with _locked_registry():
        aliases = load_aliases()
        with connect() as db:
            for row in rows:
                key, token = row.get("key"), row.get("token")
                try:
                    if not isinstance(key, str) or not KEY.fullmatch(key) or not isinstance(token, str) or not TOKEN.fullmatch(token):
                        raise ValueError("invalid key or token")
                    if key in aliases:
                        if aliases[key].get("token") != token:
                            raise ValueError("key already registered against another source")
                        existing.append(key)
                        continue   # never re-baseline a user edit
                    item = get_item(key)
                    if item.get("key") != key or not origin_match(item, token):
                        raise ValueError("the live note does not have the import tag and matching source link")
                    digest = content_hash(item["note"])
                    expected = row.get("note_sha256")
                    if expected is not None and (not isinstance(expected, str) or not HASH.fullmatch(expected) or expected != digest):
                        raise ValueError("the live note differs from the import-time hash")
                    src = live_origin(db, token)
                    if not src:
                        raise ValueError("the Feishu original has no readable indexed body; Zotero copy remains indexed")
                    aliases[key] = dict(token=token, note_sha256=digest, origin_fingerprint=src["fingerprint"])
                    new.append(key)
                except Exception as e:
                    failures.append(dict(key=key, token=token, reason=str(e)))
            if new and not dry_run:
                tmp = FILE.with_name(FILE.name+f".{os.getpid()}.tmp")
                try:
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump(aliases, f, ensure_ascii=False, sort_keys=True, indent=2)
                        f.write("\n")
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, FILE)
                finally:
                    tmp.unlink(missing_ok=True)
    return dict(registered=new, already_registered=existing, skipped=failures, dry_run=dry_run)


def main():
    from sources import sync_zotero, zotero_get
    ap=argparse.ArgumentParser()
    ap.add_argument("jsonl", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sync", action="store_true", help="run only the Zotero source ingest; no topic or embedding job")
    args=ap.parse_args()
    rows=[json.loads(line) for line in args.jsonl.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not all(isinstance(r, dict) for r in rows):
        ap.error("Each nonempty line must be a JSON object")
    result=register(rows, lambda k: zotero_get(f"users/0/items/{k}")[0]["data"], args.dry_run)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.sync and not args.dry_run and (result["registered"] or result["already_registered"]):
        with (STATE/"worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            sync_zotero()


if __name__ == "__main__":
    main()
