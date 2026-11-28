"""Build a local, incremental map from indexed materials to topic evidence."""

import json
import os
from pathlib import Path
import re
from collections import defaultdict

from discovery import TOPICS


def load_rules():
    rules = dict(TOPICS)
    path = os.environ.get("RESEARCH_IDEAS_TOPIC_RULES")
    if path:
        with Path(path).expanduser().open(encoding="utf-8") as stream:
            extra = json.load(stream)
        if not isinstance(extra, dict) or any(
            not isinstance(pattern, str) for pattern in extra.values()
        ):
            raise ValueError("Topic rules must be a JSON object mapping names to regex strings")
        rules.update(extra)
    return rules


RULES = load_rules()
PATTERNS = {name: re.compile(pattern, re.I) for name, pattern in RULES.items()}
TEXT_CONTENT = re.compile(r"[^\W_]")

FEED_LABELS = {
    "ai": "AI 学术对话",
    "course": "课程资料",
    "curated": "已核对摘录",
    "feishu": "飞书",
    "idea": "思想目录",
    "research": "研究项目",
    "zotero": "Zotero 文献",
    "zotero-ocr": "Zotero 图像 OCR",
}
ZOTERO_LABELS = {"note": "Zotero 笔记", "annotation": "Zotero 批注"}
METADATA_ROLES = {
    "文件元数据",
    "空文件标题",
    "文献元数据",
    "批注位置",
    "数据文件属性",
    "表头及样本",
    "飞书文件元数据",
    "未确认",
}
CONTEXT_ROLES = {"用户原话", "Zotero 评论", "文献作者"}


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS topic_sources (
            source TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
            fingerprint TEXT NOT NULL,
            passage_count INTEGER NOT NULL,
            text_quality TEXT NOT NULL,
            topics TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS topic_evidence (
            topic TEXT NOT NULL,
            source TEXT NOT NULL REFERENCES topic_sources(source) ON DELETE CASCADE,
            passage INTEGER NOT NULL REFERENCES passages(id) ON DELETE CASCADE,
            excerpt TEXT NOT NULL,
            score REAL NOT NULL,
            PRIMARY KEY (topic,source,passage)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS topic_evidence_source ON topic_evidence(source)")
    db.execute("CREATE INDEX IF NOT EXISTS topic_evidence_passage ON topic_evidence(passage)")
    db.execute("CREATE TABLE IF NOT EXISTS topic_catalog_removals (topic TEXT PRIMARY KEY)")
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS topic_catalog_source_removed
        AFTER DELETE ON topic_sources
        BEGIN
            INSERT OR IGNORE INTO topic_catalog_removals SELECT value FROM json_each(OLD.topics);
        END
    """)


def _context(title, meta):
    labels = []
    for field in ("tags", "collections", "hierarchy"):
        value = meta.get(field)
        if isinstance(value, str):
            labels.append(value)
        elif isinstance(value, list):
            labels.extend(x for x in value if isinstance(x, str))
    return title, " / ".join(labels)[:2500]


def _sample(text, pattern, limit=650):
    """Keep a contiguous excerpt including the matching expression when possible."""
    if len(text) <= limit:
        return text
    match = pattern.search(text) if pattern else None
    if not match or match.end() <= limit:
        return text[:limit].rstrip()
    lower = max(0, match.start() - 180)
    start = max(text.rfind(x, lower, match.start()) for x in "。！？\n")
    return text[(start + 1 if start >= 0 else lower):][:limit].rstrip()


def _representatives(candidates, maximum=3):
    """Keep distinct evidence across a source instead of only its opening lines."""
    chosen, seen = [], set()
    for candidate in sorted(candidates, key=lambda row: (-row[0], row[1])):
        _score, ordinal, _pid, excerpt = candidate
        signature = re.sub(r"\s+", "", excerpt)[:80]
        if signature in seen:
            continue
        # Adjacent long indexing chunks overlap. Leave room for another part of the source.
        if len(candidates) >= 7 and any(abs(ordinal - old[1]) < 2 for old in chosen):
            continue
        chosen.append(candidate)
        seen.add(signature)
        if len(chosen) >= maximum:
            break
    return chosen


def _organize(title, feed, kind, raw_meta, passages):
    # Zotero's Chartero plug-in stores reading activity as note records.
    if feed == "zotero" and kind == "note" and title.strip().casefold() in {"阅读历史记录", "chartero"}:
        first = passages[0][2].lstrip() if passages else ""
        if first.startswith(("chartero#", '{"lib":')):
            return "metadata_only", ["Zotero 阅读记录"], []
    meta = json.loads(raw_meta or "{}")
    title, context = _context(title, meta)
    context_strength = {
        topic: (3 if pattern.search(title) else 0) + (1 if pattern.search(context) else 0)
        for topic, pattern in PATTERNS.items()
    }
    substantive = [
        (ordinal, pid, role, text.strip())
        for ordinal, (pid, role, text) in enumerate(passages)
        if role not in METADATA_ROLES and TEXT_CONTENT.search(text)
    ]
    fallback = "待归主题 · " + (ZOTERO_LABELS.get(kind) if feed == "zotero" and kind in ZOTERO_LABELS
                              else FEED_LABELS.get(feed, "其他资料"))
    if not substantive:
        topics = sorted((x for x in PATTERNS if context_strength[x]), key=lambda x: -context_strength[x])[:3]
        return ("metadata_only" if passages else "empty"), topics or [fallback], []

    matches = defaultdict(list)
    default = []
    for ordinal, pid, role, text in substantive:
        quality = min(len(text), 450) / 180 + (0.5 if role in CONTEXT_ROLES else 0)
        default.append((quality, ordinal, pid, _sample(text, None)))
        for topic, pattern in PATTERNS.items():
            if pattern.search(text):
                score = quality + 2 + context_strength[topic]
                matches[topic].append((score, ordinal, pid, _sample(text, pattern)))

    # Title/collection context determines the theme when the note uses short references or symbols.
    # It contributes at most a few inferred themes, and does not override several clear text matches.
    topics = sorted(
        (x for x in PATTERNS if x in matches or context_strength[x]),
        key=lambda x: -(context_strength[x] * 3 + min(len(matches.get(x, [])), 8)),
    )[:4]
    if not topics:
        topics = [fallback]
    evidence = [
        (topic, pid, excerpt, score)
        for topic in topics
        for score, _ordinal, pid, excerpt in _representatives(matches.get(topic, default))
    ]
    return "substantive", topics, evidence


def refresh(db):
    """Refresh only new/changed sources and return topics affected by this pass.

    The caller can persist any synthesis jobs in the same transaction. On source
    replacement the old topic names are retained even if the evidence rows have
    already been cascaded away by SQLite.
    """
    initialize(db)
    changed_topics = {row[0] for row in db.execute("SELECT topic FROM topic_catalog_removals")}
    stale = db.execute("""
        SELECT ts.source,ts.topics FROM topic_sources ts LEFT JOIN sources s ON s.id=ts.source
        WHERE s.id IS NULL OR s.state<>'indexed'
    """).fetchall()
    for sid, topics in stale:
        changed_topics.update(json.loads(topics))
        db.execute("DELETE FROM topic_evidence WHERE source=?", (sid,))
        db.execute("DELETE FROM topic_sources WHERE source=?", (sid,))

    pending = db.execute("""
        SELECT s.id,s.fingerprint,s.title,s.feed,s.kind,s.meta,ts.topics
        FROM sources s LEFT JOIN topic_sources ts ON ts.source=s.id
        WHERE s.state='indexed' AND (ts.source IS NULL OR ts.fingerprint<>s.fingerprint)
        ORDER BY s.id
    """).fetchall()
    for sid, fingerprint, title, feed, kind, meta, previous_topics in pending:
        passages = db.execute("SELECT id,role,text FROM passages WHERE source=? ORDER BY id", (sid,)).fetchall()
        quality, topics, evidence = _organize(title, feed, kind, meta, passages)
        changed_topics.update(topics)
        if previous_topics:
            changed_topics.update(json.loads(previous_topics))
        db.execute("""
            INSERT INTO topic_sources(source,fingerprint,passage_count,text_quality,topics) VALUES (?,?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET fingerprint=excluded.fingerprint,passage_count=excluded.passage_count,
                text_quality=excluded.text_quality,topics=excluded.topics
        """, (sid, fingerprint, len(passages), quality, json.dumps(topics, ensure_ascii=False)))
        db.execute("DELETE FROM topic_evidence WHERE source=?", (sid,))
        db.executemany("""
            INSERT INTO topic_evidence(topic,source,passage,excerpt,score) VALUES (?,?,?,?,?)
        """, ((topic, sid, pid, excerpt, score) for topic, pid, excerpt, score in evidence))
    db.execute("DELETE FROM topic_catalog_removals")
    counts = dict(db.execute("SELECT text_quality,COUNT(*) FROM topic_sources GROUP BY text_quality"))
    return {
        "changed_topics": changed_topics,
        "processed": len(pending),
        "removed": len(stale),
        "cataloged": sum(counts.values()),
        "substantive": counts.get("substantive", 0),
        "metadata_only": counts.get("metadata_only", 0),
        "empty": counts.get("empty", 0),
    }
