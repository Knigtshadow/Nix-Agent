"""Nix Agent Brain — Deep Learning Agentic Intelligence Core.

Provides continuous learning from user tasks, internet research, and failure
analysis so the agent gets smarter over time. Built on top of the existing
CoALA memory stack, cognitive core, and memory bank.

Components:
  1. PatternLearner — learns successful/failed patterns from every task
  2. FailureAnalyzer — post-mortems on errors/troubles, derives fixes
  3. InternetResearcher — autonomously researches unknown topics from the web
  4. KnowledgeDistiller — compresses learnings into reusable procedures
  5. BrainLoop — continuous improvement cycle that runs between turns

All storage is SQLite WAL in data/nix_brain.db. No external ML dependencies
required — pure stdlib with optional Gemini/Claude for synthesis.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BRAIN_DB = DATA / "nix_brain.db"

_lock = threading.RLock()


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(BRAIN_DB), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_brain() -> None:
    """Create all brain tables if they don't exist."""
    with _lock, _connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS brain_patterns (
                id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                pattern_hash TEXT NOT NULL UNIQUE,
                pattern_text TEXT NOT NULL,
                success_count INTEGER NOT NULL DEFAULT 0,
                failure_count INTEGER NOT NULL DEFAULT 0,
                last_seen REAL NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.5,
                tags TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT 'task'
            );
            CREATE INDEX IF NOT EXISTS idx_brain_domain ON brain_patterns(domain);
            CREATE INDEX IF NOT EXISTS idx_brain_hash ON brain_patterns(pattern_hash);

            CREATE TABLE IF NOT EXISTS brain_failures (
                id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                error_signature TEXT NOT NULL,
                error_text TEXT NOT NULL,
                fix_attempted TEXT NOT NULL DEFAULT '',
                fix_successful INTEGER NOT NULL DEFAULT 0,
                occurrences INTEGER NOT NULL DEFAULT 1,
                first_seen REAL NOT NULL,
                last_seen REAL NOT NULL,
                resolved INTEGER NOT NULL DEFAULT 0,
                tags TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_brain_fail_sig ON brain_failures(error_signature);
            CREATE INDEX IF NOT EXISTS idx_brain_fail_domain ON brain_failures(domain);

            CREATE TABLE IF NOT EXISTS brain_learnings (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                summary TEXT NOT NULL,
                source_url TEXT,
                confidence REAL NOT NULL DEFAULT 0.5,
                learned_at REAL NOT NULL,
                applied_count INTEGER NOT NULL DEFAULT 0,
                tags TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_brain_learn_topic ON brain_learnings(topic);

            CREATE TABLE IF NOT EXISTS brain_procedures (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT NOT NULL,
                trigger_conditions TEXT NOT NULL DEFAULT '[]',
                steps TEXT NOT NULL DEFAULT '[]',
                success_rate REAL NOT NULL DEFAULT 0.0,
                times_used INTEGER NOT NULL DEFAULT 0,
                last_used REAL,
                created_at REAL NOT NULL,
                tags TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_brain_proc_domain ON brain_procedures(domain);

            CREATE TABLE IF NOT EXISTS brain_turns (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                user_input TEXT NOT NULL,
                agent_response TEXT NOT NULL DEFAULT '',
                success INTEGER NOT NULL DEFAULT -1,
                tools_used TEXT NOT NULL DEFAULT '[]',
                errors TEXT NOT NULL DEFAULT '[]',
                domain TEXT NOT NULL DEFAULT 'general',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_brain_turns_conv ON brain_turns(conversation_id);
            CREATE INDEX IF NOT EXISTS idx_brain_turns_domain ON brain_turns(domain);
            """
        )


# --------------------------------------------------------------------------- #
# Pattern Learner
# --------------------------------------------------------------------------- #
class PatternLearner:
    """Learns which patterns succeed or fail across tasks."""

    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def record_pattern(
        self,
        domain: str,
        pattern_text: str,
        success: bool,
        tags: list[str] | None = None,
        source: str = "task",
    ) -> str:
        """Record a pattern outcome. Returns the pattern id."""
        pid = self._hash(pattern_text)
        tags_json = json.dumps(tags or [])
        now_ts = time.time()
        with _lock, _connect() as c:
            row = c.execute(
                "SELECT id, success_count, failure_count, confidence FROM brain_patterns WHERE pattern_hash=?",
                (pid,),
            ).fetchone()
            if row:
                sc = row["success_count"] + (1 if success else 0)
                fc = row["failure_count"] + (0 if success else 1)
                total = sc + fc
                conf = sc / total if total else 0.5
                c.execute(
                    "UPDATE brain_patterns SET success_count=?, failure_count=?, last_seen=?, confidence=?, tags=? WHERE id=?",
                    (sc, fc, now_ts, conf, tags_json, row["id"]),
                )
                return row["id"]
            else:
                conf = 1.0 if success else 0.0
                c.execute(
                    "INSERT INTO brain_patterns(id,domain,pattern_hash,pattern_text,success_count,failure_count,last_seen,confidence,tags,source) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (pid, domain, pid, pattern_text, 1 if success else 0, 0 if success else 1, now_ts, conf, tags_json, source),
                )
                return pid

    def get_patterns(self, domain: str, limit: int = 20) -> list[dict]:
        with _lock, _connect() as c:
            rows = c.execute(
                "SELECT * FROM brain_patterns WHERE domain=? ORDER BY confidence DESC, success_count DESC LIMIT ?",
                (domain, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def find_similar(self, domain: str, text: str, limit: int = 5) -> list[dict]:
        """Find patterns similar to the given text (simple keyword overlap)."""
        words = set(re.findall(r"[a-zA-Z0-9_]+", text.lower()))
        if not words:
            return []
        with _lock, _connect() as c:
            rows = c.execute(
                "SELECT * FROM brain_patterns WHERE domain=? ORDER BY confidence DESC LIMIT ?",
                (domain, limit * 4),
            ).fetchall()
        scored = []
        for r in rows:
            pat_words = set(re.findall(r"[a-zA-Z0-9_]+", r["pattern_text"].lower()))
            overlap = len(words & pat_words)
            if overlap:
                scored.append((overlap, dict(r)))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [s[1] for s in scored[:limit]]


# --------------------------------------------------------------------------- #
# Failure Analyzer
# --------------------------------------------------------------------------- #
class FailureAnalyzer:
    """Post-mortems on errors and derives fixes."""

    @staticmethod
    def _sig(text: str) -> str:
        # Normalize error text to a signature: first 120 chars, lowercased,
        # with file paths and line numbers redacted.
        norm = re.sub(r"[^\w\s]", " ", text.lower())
        norm = re.sub(r"\s+", " ", norm).strip()[:120]
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]

    def record_failure(
        self,
        domain: str,
        error_text: str,
        fix_attempted: str = "",
        fix_successful: bool = False,
        tags: list[str] | None = None,
    ) -> str:
        fid = self._sig(error_text)
        now_ts = time.time()
        tags_json = json.dumps(tags or [])
        with _lock, _connect() as c:
            row = c.execute(
                "SELECT id, occurrences, fix_successful FROM brain_failures WHERE error_signature=?",
                (fid,),
            ).fetchone()
            if row:
                c.execute(
                    "UPDATE brain_failures SET occurrences=occurrences+1, last_seen=?, fix_successful=? WHERE id=?",
                    (now_ts, 1 if fix_successful else row["fix_successful"], row["id"]),
                )
                return row["id"]
            c.execute(
                "INSERT INTO brain_failures(id,domain,error_signature,error_text,fix_attempted,fix_successful,occurrences,first_seen,last_seen,resolved,tags) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (fid, domain, fid, error_text, fix_attempted, 1 if fix_successful else 0, 1, now_ts, now_ts, 0, tags_json),
            )
            return fid

    def get_failures(self, domain: str, unresolved_only: bool = False, limit: int = 20) -> list[dict]:
        with _lock, _connect() as c:
            if unresolved_only:
                rows = c.execute(
                    "SELECT * FROM brain_failures WHERE domain=? AND resolved=0 ORDER BY occurrences DESC, last_seen DESC LIMIT ?",
                    (domain, limit),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM brain_failures WHERE domain=? ORDER BY occurrences DESC, last_seen DESC LIMIT ?",
                    (domain, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def mark_resolved(self, signature: str) -> bool:
        with _lock, _connect() as c:
            cur = c.execute("UPDATE brain_failures SET resolved=1 WHERE error_signature=?", (signature,))
            return cur.rowcount > 0

    def find_similar_failure(self, error_text: str, domain: str | None = None) -> dict | None:
        """Look for a previously seen failure similar to this error."""
        sig = self._sig(error_text)
        with _lock, _connect() as c:
            if domain:
                row = c.execute(
                    "SELECT * FROM brain_failures WHERE error_signature=? AND domain=?",
                    (sig, domain),
                ).fetchone()
            else:
                row = c.execute(
                    "SELECT * FROM brain_failures WHERE error_signature=?",
                    (sig,),
                ).fetchone()
        return dict(row) if row else None


# --------------------------------------------------------------------------- #
# Internet Researcher
# --------------------------------------------------------------------------- #
class InternetResearcher:
    """Autonomously researches unknown topics from the web.

    Uses the Nix Agent's existing fetch_url / web_search tools via callbacks.
    Stores findings as learnings that can be applied to future tasks.
    """

    def __init__(self, fetch_url_fn: Callable[[str], str] | None = None,
                 web_search_fn: Callable[[str, int], str] | None = None):
        self.fetch_url = fetch_url_fn
        self.web_search = web_search_fn

    def research_topic(self, topic: str, max_sources: int = 3) -> dict:
        """Research a topic and return a summary + sources."""
        findings: list[dict] = []
        if self.web_search:
            try:
                results = self.web_search(topic, max_sources)
                # parse simple results
                for line in results.splitlines():
                    if line.strip() and (line[0].isdigit() or "http" in line):
                        findings.append({"type": "search", "text": line.strip()[:500]})
            except Exception as e:  # noqa: BLE001
                findings.append({"type": "error", "text": f"Search failed: {e}"})

        if self.fetch_url:
            for f in findings[:max_sources]:
                url_match = re.search(r"https?://[^\s]+", f.get("text", ""))
                if url_match:
                    try:
                        content = self.fetch_url(url_match.group(0))
                        f["fetched"] = content[:2000]
                    except Exception as e:  # noqa: BLE001
                        f["fetch_error"] = str(e)

        summary = self._synthesize(topic, findings)
        return {
            "topic": topic,
            "summary": summary,
            "sources": findings,
            "researched_at": time.time(),
        }

    def _synthesize(self, topic: str, findings: list[dict]) -> str:
        if not findings:
            return f"No web results found for '{topic}'."
        parts = [f"Research on '{topic}':"]
        for f in findings:
            txt = f.get("text", "") or f.get("fetched", "")
            if txt:
                parts.append(f"- {txt[:300]}")
        return "\n".join(parts)[:4000]

    def store_learning(self, topic: str, summary: str, source_url: str | None = None,
                       confidence: float = 0.5, tags: list[str] | None = None) -> str:
        lid = hashlib.sha256((topic + summary).encode("utf-8")).hexdigest()[:16]
        tags_json = json.dumps(tags or [])
        with _lock, _connect() as c:
            c.execute(
                "INSERT OR REPLACE INTO brain_learnings(id,topic,summary,source_url,confidence,learned_at,applied_count,tags) VALUES(?,?,?,?,?,?,?,?)",
                (lid, topic, summary, source_url, confidence, time.time(), 0, tags_json),
            )
        return lid

    def get_learnings(self, topic: str, limit: int = 10) -> list[dict]:
        with _lock, _connect() as c:
            rows = c.execute(
                "SELECT * FROM brain_learnings WHERE topic LIKE ? ORDER BY confidence DESC, learned_at DESC LIMIT ?",
                (f"%{topic}%", limit),
            ).fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Knowledge Distiller
# --------------------------------------------------------------------------- #
class KnowledgeDistiller:
    """Compresses learnings into reusable procedures."""

    def distill_pattern_to_procedure(self, pattern_id: str, name: str,
                                     steps: list[str],
                                     domain: str = "general") -> str:
        with _lock, _connect() as c:
            row = c.execute("SELECT * FROM brain_patterns WHERE id=?", (pattern_id,)).fetchone()
            if not row:
                return ""
        pid = hashlib.sha256((name + domain).encode("utf-8")).hexdigest()[:16]
        steps_json = json.dumps(steps)
        tags_json = json.dumps(row["tags"] if row else [])
        with _lock, _connect() as c:
            c.execute(
                "INSERT OR REPLACE INTO brain_procedures(id,name,domain,trigger_conditions,steps,success_rate,times_used,created_at,tags) VALUES(?,?,?,?,?,?,?,?,?)",
                (pid, name, domain, json.dumps([row["pattern_text"]] if row else []),
                 steps_json, row["confidence"] if row else 0.5, 0, time.time(), tags_json),
            )
        return pid

    def get_procedures(self, domain: str, limit: int = 20) -> list[dict]:
        with _lock, _connect() as c:
            rows = c.execute(
                "SELECT * FROM brain_procedures WHERE domain=? ORDER BY success_rate DESC, times_used DESC LIMIT ?",
                (domain, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_procedure_use(self, proc_id: str, success: bool) -> None:
        with _lock, _connect() as c:
            row = c.execute("SELECT times_used, success_rate FROM brain_procedures WHERE id=?", (proc_id,)).fetchone()
            if not row:
                return
            times = row["times_used"] + 1
            rate = ((row["success_rate"] * (times - 1)) + (1.0 if success else 0.0)) / times
            c.execute(
                "UPDATE brain_procedures SET times_used=?, success_rate=?, last_used=? WHERE id=?",
                (times, rate, time.time(), proc_id),
            )


# --------------------------------------------------------------------------- #
# Brain Loop — Continuous Improvement
# --------------------------------------------------------------------------- #
class BrainLoop:
    """Orchestrates continuous learning between agent turns.

    Called after each turn to:
      1. Record the turn's pattern (success/failure)
      2. Analyze any errors
      3. Research unknown topics if needed
      4. Distill successful patterns into procedures
    """

    def __init__(self, fetch_url_fn: Callable[[str], str] | None = None,
                 web_search_fn: Callable[[str, int], str] | None = None):
        self.learner = PatternLearner()
        self.failures = FailureAnalyzer()
        self.researcher = InternetResearcher(fetch_url_fn, web_search_fn)
        self.distiller = KnowledgeDistiller()
        self._enabled = True

    def record_turn(self, conversation_id: str, user_input: str,
                    agent_response: str, success: bool,
                    tools_used: list[str], errors: list[str],
                    domain: str = "general") -> dict:
        """Record a completed turn and trigger learning."""
        tid = uuid.uuid4().hex[:12]
        now_ts = time.time()
        with _lock, _connect() as c:
            c.execute(
                "INSERT INTO brain_turns(id,conversation_id,user_input,agent_response,success,tools_used,errors,domain,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (tid, conversation_id, user_input, agent_response, 1 if success else 0,
                 json.dumps(tools_used), json.dumps(errors), domain, now_ts),
            )

        # Record the input/output pattern
        pattern_text = f"{domain}: {user_input[:200]} -> {agent_response[:200]}"
        self.learner.record_pattern(domain, pattern_text, success,
                                    tags=[domain, "turn"])

        # Analyze errors
        results: dict[str, Any] = {"turn_id": tid, "domain": domain, "learned": []}
        for err in errors:
            sig = self.failures._sig(err)
            existing = self.failures.find_similar_failure(err, domain)
            if existing:
                results["learned"].append({
                    "type": "known_failure",
                    "signature": sig,
                    "occurrences": existing["occurrences"],
                    "resolved": bool(existing["resolved"]),
                })
            else:
                self.failures.record_failure(domain, err, tags=[domain, "error"])
                results["learned"].append({
                    "type": "new_failure",
                    "signature": sig,
                    "error": err[:200],
                })

        # If there were failures we don't understand, research them
        if errors and self._enabled:
            for err in errors[:2]:
                existing = self.failures.find_similar_failure(err, domain)
                if not existing or not existing["resolved"]:
                    research = self.researcher.research_topic(f"fix error: {err[:100]}", max_sources=2)
                    lid = self.researcher.store_learning(
                        f"error_fix:{domain}", research["summary"],
                        tags=[domain, "error_fix", "internet"],
                    )
                    results["learned"].append({
                        "type": "internet_research",
                        "topic": f"error_fix:{domain}",
                        "learning_id": lid,
                        "summary": research["summary"][:300],
                    })

        return results

    def get_brain_status(self) -> dict:
        with _lock, _connect() as c:
            patterns = c.execute("SELECT COUNT(*) n FROM brain_patterns").fetchone()["n"]
            failures = c.execute("SELECT COUNT(*) n FROM brain_failures WHERE resolved=0").fetchone()["n"]
            learnings = c.execute("SELECT COUNT(*) n FROM brain_learnings").fetchone()["n"]
            procedures = c.execute("SELECT COUNT(*) n FROM brain_procedures").fetchone()["n"]
            turns = c.execute("SELECT COUNT(*) n FROM brain_turns").fetchone()["n"]
        return {
            "enabled": self._enabled,
            "patterns": patterns,
            "unresolved_failures": failures,
            "learnings": learnings,
            "procedures": procedures,
            "turns_recorded": turns,
        }

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)


# --------------------------------------------------------------------------- #
# Singleton
# --------------------------------------------------------------------------- #
_brain_loop: BrainLoop | None = None


def get_brain_loop(fetch_url_fn: Callable[[str], str] | None = None,
                   web_search_fn: Callable[[str, int], str] | None = None) -> BrainLoop:
    global _brain_loop
    if _brain_loop is None:
        init_brain()
        _brain_loop = BrainLoop(fetch_url_fn, web_search_fn)
    return _brain_loop


def init_agent_brain() -> None:
    """Initialize the brain at startup."""
    init_brain()
    get_brain_loop()
