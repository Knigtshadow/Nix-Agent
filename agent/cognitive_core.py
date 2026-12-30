"""Orion Cognitive Core — Research-Backed Agentic Architecture (stdlib only).

Implements state-of-the-art 2026 agentic systems principles:
  1. CoALA Four-Tier Memory Stack (Working, Episodic, Semantic with Temporal
     Invalidation, Procedural Skill Compiler behind a 3-Gate Acceptance Gate).
  2. ACE (Generator -> Reflector -> Curator) incremental playbook curation to
     prevent Context Collapse and catastrophic forgetting.
  3. Structural Security: Policy Reference Monitor, Lethal Trifecta / CaMeL
     provenance taint tracking, OWASP Agentic Top 10 (ASI01-ASI10) guards,
     and Feng et al. (2025) 5-Level Autonomy Dial (L1-L5).
  4. Lusser's Law Anti-Compounding Error Circuit Breaker & OpenTelemetry-style
     causal span telemetry (latency, tokens, tool reliability, policy decisions).
  5. Direct Google Gemini API SSE streaming provider (pure stdlib) with full
     tool-calling translation and local secret storage (never leaked to context).
  6. Native Android / Termux Hybrid Perception & Automation Tools (UI XML tree
     + Shizuku/shell actions + native notifications).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

try:
    from memory_fts import sanitize_fts_query as _sanitize_fts_query
except ImportError:  # pragma: no cover - package import fallback
    try:
        from .memory_fts import sanitize_fts_query as _sanitize_fts_query
    except ImportError:
        def _sanitize_fts_query(query: str) -> str:
            toks = re.findall(r"[0-9A-Za-z_\u00C0-\u024F\u0600-\u06FF]+", (query or "").strip())
            return " OR ".join(f'"{t}"' for t in dict.fromkeys(toks))


# --------------------------------------------------------------------------- #
# 1. Autonomy Levels (Feng, McDonald & Zhang, 2025)
# --------------------------------------------------------------------------- #
AUTONOMY_LEVELS: dict[str, dict] = {
    "L1": {
        "id": "L1", "name": "Operator", "preset": "review",
        "gate_all_tools": True, "allow_auto_write": False, "allow_auto_shell": False,
        "description": "User directs step-by-step; every mutating or shell tool requires approval.",
    },
    "L2": {
        "id": "L2", "name": "Collaborator", "preset": "review",
        "gate_all_tools": False, "allow_auto_write": False, "allow_auto_shell": False,
        "description": "Read-only tools run automatically; writes and shell commands require approval.",
    },
    "L3": {
        "id": "L3", "name": "Consultant", "preset": "review",
        "gate_all_tools": False, "allow_auto_write": True, "allow_auto_shell": False,
        "description": "Agent writes workspace files freely, but asks before running shell or external actions.",
    },
    "L4": {
        "id": "L4", "name": "Approver", "preset": "review",
        "gate_all_tools": False, "allow_auto_write": False, "allow_auto_shell": False,
        "description": "Agent plans independently and pauses for explicit user approval before side effects.",
    },
    "L5": {
        "id": "L5", "name": "Observer", "preset": "turbo",
        "gate_all_tools": False, "allow_auto_write": True, "allow_auto_shell": True,
        "description": "End-to-end autonomous execution with telemetry & Lethal Trifecta safety guardrails.",
    },
}

_autonomy_lock = threading.Lock()
_current_autonomy = os.environ.get("ORION_AUTONOMY_LEVEL", "L4").upper()
if _current_autonomy not in AUTONOMY_LEVELS:
    _current_autonomy = "L4"

# Explicit opt-in lock so Orion NEVER takes control of the tablet screen
# (taps, swipes, app launches) unless the user explicitly enables Device Control.
_device_control_unlocked = False
_harness_transport = os.environ.get("ORION_HARNESS_TRANSPORT", "vm").lower()
HARNESS_TRANSPORTS: dict[str, dict] = {
    "cloud": {"id": "cloud", "name": "Mode A: Cloud Managed Sandbox", "protocol": "HTTPS/SSE Interactions API + seq_id replay"},
    "remote": {"id": "remote", "name": "Mode B: Remote Control / SSH Relay", "protocol": "SSH / Tailscale / WebSocket Relay"},
    "edge": {"id": "edge", "name": "Mode C: On-Device Embedded Sandbox", "protocol": "In-process ADK + JGit + Gemini Nano"},
    "vm": {"id": "vm", "name": "Mode D: Local Linux VM / Termux Bridge", "protocol": "Loopback 127.0.0.1 / ConnectRPC + ACP"},
}


def get_harness_transport() -> dict:
    with _autonomy_lock:
        return dict(HARNESS_TRANSPORTS.get(_harness_transport, HARNESS_TRANSPORTS["vm"]))


def set_harness_transport(mode: str) -> dict:
    global _harness_transport
    m = (mode or "vm").strip().lower()
    if m not in HARNESS_TRANSPORTS:
        m = "vm"
    with _autonomy_lock:
        _harness_transport = m
        return dict(HARNESS_TRANSPORTS[_harness_transport])


def get_device_control_unlocked() -> bool:
    with _autonomy_lock:
        return _device_control_unlocked


def set_device_control_unlocked(unlocked: bool) -> bool:
    global _device_control_unlocked
    with _autonomy_lock:
        _device_control_unlocked = bool(unlocked)
        return _device_control_unlocked


def get_autonomy_level() -> dict:
    with _autonomy_lock:
        return dict(AUTONOMY_LEVELS[_current_autonomy])


def set_autonomy_level(level: str) -> dict:
    global _current_autonomy
    lv = (level or "").strip().upper()
    if lv not in AUTONOMY_LEVELS:
        raise ValueError(f"Unknown autonomy level '{level}'. Use L1-L5.")
    with _autonomy_lock:
        _current_autonomy = lv
        return dict(AUTONOMY_LEVELS[_current_autonomy])


# --------------------------------------------------------------------------- #
# 2. CoALA Four-Tier Memory + OpenTelemetry SQLite Schema
# --------------------------------------------------------------------------- #
def _apply_wal_pragmas(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    except sqlite3.DatabaseError:
        pass


def init_cognitive_tables(conn: sqlite3.Connection) -> None:
    _apply_wal_pragmas(conn)
    conn.executescript(
        """
        -- Tier 2: Episodic Memory (append-only timestamped traces & Reflexion lessons)
        CREATE TABLE IF NOT EXISTS episodic_traces(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conv_id TEXT NOT NULL,
            goal TEXT NOT NULL,
            outcome TEXT NOT NULL,
            verified INTEGER DEFAULT 0,
            steps_count INTEGER DEFAULT 0,
            tool_errors INTEGER DEFAULT 0,
            reflection TEXT DEFAULT '',
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ep_conv ON episodic_traces(conv_id, created);

        CREATE VIRTUAL TABLE IF NOT EXISTS episodic_traces_fts USING fts5(
            goal,
            outcome,
            reflection,
            tokenize='unicode61'
        );

        -- Tier 3: Semantic Memory with Temporal Invalidation & Provenance (Zep/Graphiti + ASI06)
        CREATE TABLE IF NOT EXISTS semantic_facts(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fact_key TEXT NOT NULL,
            fact_value TEXT NOT NULL,
            category TEXT DEFAULT 'general',
            provenance TEXT DEFAULT 'verified_tool',
            valid_from REAL NOT NULL,
            invalidated_at REAL DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sf_key ON semantic_facts(fact_key, invalidated_at);

        CREATE VIRTUAL TABLE IF NOT EXISTS semantic_facts_fts USING fts5(
            fact_key,
            fact_value,
            category,
            tokenize='unicode61'
        );

        -- Tier 2b: ACE Incremental Playbook (append-only curated insights, never destructive rewrites)
        CREATE TABLE IF NOT EXISTS ace_playbook(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            domain TEXT NOT NULL,
            insight TEXT NOT NULL,
            evidence TEXT DEFAULT '',
            helpful_count INTEGER DEFAULT 1,
            created REAL NOT NULL
        );

        -- OpenTelemetry-style causal spans & policy decisions
        CREATE TABLE IF NOT EXISTS agent_telemetry(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conv_id TEXT NOT NULL,
            span_type TEXT NOT NULL,
            name TEXT NOT NULL,
            ok INTEGER DEFAULT 1,
            duration_ms REAL DEFAULT 0,
            tokens_in INTEGER DEFAULT 0,
            tokens_out INTEGER DEFAULT 0,
            policy_decision TEXT DEFAULT '',
            meta TEXT DEFAULT '{}',
            created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tel_conv ON agent_telemetry(conv_id, id);
        """
    )
    # Backfill FTS5 tables if legacy rows exist before upgrade
    try:
        sf_fts_cnt = conn.execute("SELECT COUNT(*) FROM semantic_facts_fts").fetchone()[0]
        if sf_fts_cnt == 0:
            rows = conn.execute(
                "SELECT id, fact_key, fact_value, category FROM semantic_facts WHERE invalidated_at IS NULL"
            ).fetchall()
            for r in rows:
                conn.execute(
                    "INSERT OR REPLACE INTO semantic_facts_fts(rowid, fact_key, fact_value, category) VALUES(?,?,?,?)",
                    (r[0], r[1], r[2], r[3]),
                )
        ep_fts_cnt = conn.execute("SELECT COUNT(*) FROM episodic_traces_fts").fetchone()[0]
        if ep_fts_cnt == 0:
            rows = conn.execute("SELECT id, goal, outcome, reflection FROM episodic_traces").fetchall()
            for r in rows:
                conn.execute(
                    "INSERT OR REPLACE INTO episodic_traces_fts(rowid, goal, outcome, reflection) VALUES(?,?,?,?)",
                    (r[0], r[1], r[2], r[3]),
                )
    except sqlite3.DatabaseError:
        pass


def record_semantic_fact(
    db_fn: Callable[[], sqlite3.Connection],
    lock: threading.Lock,
    key: str,
    value: str,
    category: str = "general",
    provenance: str = "verified_tool",
) -> dict:
    """Insert a semantic fact while temporally invalidating any prior active value for the key."""
    key = (key or "").strip()[:120]
    value = (value or "").strip()[:2000]
    if not key or not value:
        raise ValueError("fact key and value are required")
    cat = (category or "general")[:40]
    prov = (provenance or "verified_tool")[:40]
    ts = time.time()
    with lock, db_fn() as c:
        _apply_wal_pragmas(c)
        old_rows = c.execute(
            "SELECT id FROM semantic_facts WHERE fact_key=? AND invalidated_at IS NULL",
            (key,),
        ).fetchall()
        c.execute(
            "UPDATE semantic_facts SET invalidated_at=? WHERE fact_key=? AND invalidated_at IS NULL",
            (ts, key),
        )
        for r in old_rows:
            try:
                c.execute("DELETE FROM semantic_facts_fts WHERE rowid=?", (r[0],))
            except sqlite3.DatabaseError:
                pass
        cur = c.execute(
            "INSERT INTO semantic_facts(fact_key, fact_value, category, provenance, valid_from) VALUES(?,?,?,?,?)",
            (key, value, cat, prov, ts),
        )
        fid = cur.lastrowid
        try:
            c.execute(
                "INSERT INTO semantic_facts_fts(rowid, fact_key, fact_value, category) VALUES(?,?,?,?)",
                (fid, key, value, cat),
            )
        except sqlite3.DatabaseError:
            pass
    return {"id": fid, "key": key, "value": value, "category": cat, "provenance": prov, "valid_from": ts}


def query_semantic_facts(
    db_fn: Callable[[], sqlite3.Connection],
    query: str = "",
    include_history: bool = False,
    limit: int = 20,
) -> list[dict]:
    """Query semantic facts using FTS5 BM25 ranking for active facts (or LIKE fallback for history)."""
    q = (query or "").strip()
    limit = max(1, int(limit))
    with db_fn() as c:
        _apply_wal_pragmas(c)
        if q and not include_history:
            fts_q = _sanitize_fts_query(q)
            if fts_q:
                try:
                    rows = c.execute(
                        "SELECT sf.*, (-bm25(semantic_facts_fts)) AS rank_score "
                        "FROM semantic_facts_fts "
                        "JOIN semantic_facts sf ON sf.id = semantic_facts_fts.rowid "
                        "WHERE semantic_facts_fts MATCH ? AND sf.invalidated_at IS NULL "
                        "ORDER BY rank_score DESC, sf.valid_from DESC LIMIT ?",
                        (fts_q, limit),
                    ).fetchall()
                    if rows:
                        return [dict(r) for r in rows]
                except sqlite3.DatabaseError:
                    pass
        where = "" if include_history else "invalidated_at IS NULL"
        if q:
            like = f"%{q}%"
            sql = (
                f"SELECT * FROM semantic_facts WHERE ({where + ' AND ' if where else ''}"
                "(fact_key LIKE ? OR fact_value LIKE ? OR category LIKE ?)) "
                "ORDER BY valid_from DESC LIMIT ?"
            )
            rows = c.execute(sql, (like, like, like, limit)).fetchall()
        else:
            sql = f"SELECT * FROM semantic_facts {'WHERE ' + where if where else ''} ORDER BY valid_from DESC LIMIT ?"
            rows = c.execute(sql, (limit,)).fetchall()
    return [dict(r) for r in rows]


def record_episodic_trace(
    db_fn: Callable[[], sqlite3.Connection],
    lock: threading.Lock,
    conv_id: str,
    goal: str,
    outcome: str,
    verified: bool,
    steps_count: int,
    tool_errors: int,
    reflection: str = "",
) -> dict:
    ts = time.time()
    g_val = (goal or "")[:500]
    o_val = (outcome or "")[:500]
    r_val = (reflection or "")[:1500]
    with lock, db_fn() as c:
        _apply_wal_pragmas(c)
        cur = c.execute(
            "INSERT INTO episodic_traces(conv_id, goal, outcome, verified, steps_count, tool_errors, reflection, created) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (conv_id, g_val, o_val, 1 if verified else 0, steps_count, tool_errors, r_val, ts),
        )
        tid = cur.lastrowid
        try:
            c.execute(
                "INSERT INTO episodic_traces_fts(rowid, goal, outcome, reflection) VALUES(?,?,?,?)",
                (tid, g_val, o_val, r_val),
            )
        except sqlite3.DatabaseError:
            pass
    return {"id": tid, "conv_id": conv_id, "verified": verified, "created": ts}


def query_episodic_traces(
    db_fn: Callable[[], sqlite3.Connection],
    query: str = "",
    verified_only: bool = False,
    limit: int = 10,
) -> list[dict]:
    """Retrieve episodic execution traces into working memory using FTS5 BM25 search."""
    q = (query or "").strip()
    limit = max(1, int(limit))
    ver_clause = "et.verified = 1" if verified_only else "1=1"
    with db_fn() as c:
        _apply_wal_pragmas(c)
        if q:
            fts_q = _sanitize_fts_query(q)
            if fts_q:
                try:
                    rows = c.execute(
                        "SELECT et.*, (-bm25(episodic_traces_fts)) AS rank_score "
                        "FROM episodic_traces_fts "
                        "JOIN episodic_traces et ON et.id = episodic_traces_fts.rowid "
                        f"WHERE episodic_traces_fts MATCH ? AND {ver_clause} "
                        "ORDER BY et.verified DESC, rank_score DESC, et.created DESC LIMIT ?",
                        (fts_q, limit),
                    ).fetchall()
                    if rows:
                        return [dict(r) for r in rows]
                except sqlite3.DatabaseError:
                    pass
            like = f"%{q}%"
            rows = c.execute(
                f"SELECT * FROM episodic_traces et WHERE {ver_clause} "
                "AND (et.goal LIKE ? OR et.outcome LIKE ? OR et.reflection LIKE ?) "
                "ORDER BY et.verified DESC, et.created DESC LIMIT ?",
                (like, like, like, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        rows = c.execute(
            f"SELECT * FROM episodic_traces et WHERE {ver_clause} "
            "ORDER BY et.created DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def curate_ace_insight(
    db_fn: Callable[[], sqlite3.Connection],
    lock: threading.Lock,
    domain: str,
    insight: str,
    evidence: str = "",
) -> dict:
    """ACE Curator: append-only incremental playbook update (prevents Context Collapse)."""
    domain = (domain or "general").strip()[:60]
    insight = (insight or "").strip()[:800]
    if not insight:
        raise ValueError("insight is required")
    ts = time.time()
    with lock, db_fn() as c:
        existing = c.execute(
            "SELECT id, helpful_count FROM ace_playbook WHERE lower(insight)=lower(?)",
            (insight,),
        ).fetchone()
        if existing:
            c.execute("UPDATE ace_playbook SET helpful_count=helpful_count+1 WHERE id=?", (existing["id"],))
            return {"id": existing["id"], "domain": domain, "insight": insight, "helpful_count": existing["helpful_count"] + 1}
        cur = c.execute(
            "INSERT INTO ace_playbook(domain, insight, evidence, created) VALUES(?,?,?,?)",
            (domain, insight, (evidence or "")[:500], ts),
        )
        return {"id": cur.lastrowid, "domain": domain, "insight": insight, "helpful_count": 1}


def get_ace_playbook(db_fn: Callable[[], sqlite3.Connection], limit: int = 10) -> list[dict]:
    with db_fn() as c:
        rows = c.execute(
            "SELECT * FROM ace_playbook ORDER BY helpful_count DESC, created DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def log_telemetry_span(
    db_fn: Callable[[], sqlite3.Connection],
    lock: threading.Lock,
    conv_id: str,
    span_type: str,
    name: str,
    ok: bool = True,
    duration_ms: float = 0.0,
    tokens_in: int = 0,
    tokens_out: int = 0,
    policy_decision: str = "",
    meta: dict | None = None,
) -> None:
    try:
        with lock, db_fn() as c:
            c.execute(
                "INSERT INTO agent_telemetry(conv_id, span_type, name, ok, duration_ms, tokens_in, tokens_out, policy_decision, meta, created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    conv_id, span_type[:32], name[:80], 1 if ok else 0,
                    round(duration_ms, 1), int(tokens_in), int(tokens_out),
                    policy_decision[:40], json.dumps(meta or {})[:1000], time.time(),
                ),
            )
    except Exception:  # noqa: BLE001
        pass


def get_cognitive_summary(db_fn: Callable[[], sqlite3.Connection], workspace: Path) -> dict:
    with db_fn() as c:
        ep_count = c.execute("SELECT COUNT(*) FROM episodic_traces").fetchone()[0]
        sf_active = c.execute("SELECT COUNT(*) FROM semantic_facts WHERE invalidated_at IS NULL").fetchone()[0]
        sf_hist = c.execute("SELECT COUNT(*) FROM semantic_facts WHERE invalidated_at IS NOT NULL").fetchone()[0]
        ace_count = c.execute("SELECT COUNT(*) FROM ace_playbook").fetchone()[0]
        recent_spans = c.execute(
            "SELECT ok, duration_ms, policy_decision FROM agent_telemetry WHERE span_type='tool' ORDER BY id DESC LIMIT 40"
        ).fetchall()
    total_tools = len(recent_spans)
    ok_tools = sum(1 for r in recent_spans if r["ok"])
    step_reliability = round(ok_tools / total_tools, 3) if total_tools else 1.0
    # Lusser's Law projected 10-step reliability (p^10)
    projected_10step = round(step_reliability ** 10, 3) if total_tools else 1.0
    skills_dir = workspace / ".orion" / "skills"
    proc_skills = len(list(skills_dir.glob("*/SKILL.md"))) if skills_dir.is_dir() else 0
    return {
        "autonomy": get_autonomy_level(),
        "memory_tiers": {
            "episodic_traces": ep_count,
            "semantic_facts_active": sf_active,
            "semantic_facts_invalidated": sf_hist,
            "ace_playbook_insights": ace_count,
            "procedural_skills": proc_skills,
        },
        "reliability": {
            "recent_tool_calls": total_tools,
            "step_accuracy": step_reliability,
            "lusser_10step_projection": projected_10step,
        },
        "device_control_unlocked": get_device_control_unlocked(),
        "harness_transport": get_harness_transport(),
        "desktop_parity": {
            "breakpoints_v2": True,
            "coalescer_window_ms": 33,
            "idle_drain_grace_ms": 50,
            "sep_1865_mcp_apps": True,
            "a2ui_compose_ready": True,
            "wal_atomic_summaries": True,
            "thought_signature_blob_store": True,
        },
        "tainted_sessions": list(_tainted_sessions.keys()),
    }


# --------------------------------------------------------------------------- #
# 3. Three-Gate Procedural Skill Compiler (Voyager / FlowEvo / KEEL)
# --------------------------------------------------------------------------- #
def compile_procedural_skill(
    workspace: Path,
    name: str,
    description: str,
    instructions: str,
    verify_command: str = "",
    *,
    cid: str = "compile_skill",
    preset: str = "review",
    allow_quarantine_draft: bool = True,
) -> str:
    """Three-Gate Self-Learning Compiler (hardened):
    Gate 1: Experience-derived skill definition.
    Gate 2: Policy Reference Monitor check + deterministic acceptance gate (verify_command exit 0).
            Unverified skills without verify_command are quarantined under `.orion/skills/_quarantine/`
            (or rejected if allow_quarantine_draft=False) and never promoted to active `.orion/skills/`.
    Gate 3: Persistent write-back into `.orion/skills/<slug>/SKILL.md`.
    """
    ws = Path(workspace)
    slug = re.sub(r"[^a-z0-9_-]+", "-", (name or "").strip().lower()).strip("-")
    if not slug or len(slug) < 2:
        return "compile_skill error: valid skill name is required"
    desc = (description or "").strip()[:240]
    body = (instructions or "").strip()
    if not desc or not body:
        return "compile_skill error: description and instructions are required"
    # Progressive disclosure cap (~5,000 tokens -> ~16,000 chars max)
    if len(body) > 16000:
        return "compile_skill error: skill body exceeds progressive-disclosure limit (16,000 chars)"

    vcmd = (verify_command or "").strip()
    if not vcmd:
        if not allow_quarantine_draft:
            return "compile_skill REJECTED: verify_command is required for procedural skill compilation."
        q_dir = ws / ".orion" / "skills" / "_quarantine" / slug
        q_dir.mkdir(parents=True, exist_ok=True)
        q_path = q_dir / "SKILL.md"
        content = (
            f"---\n"
            f"name: {slug}\n"
            f"description: {desc}\n"
            f"verified: false\n"
            f"quarantined: true\n"
            f"---\n\n"
            f"# {name}\n\n"
            f"{body}\n"
        )
        q_path.write_text(content, encoding="utf-8")
        rel = q_path.relative_to(ws).as_posix()
        return (
            f"Quarantined unverified draft skill `{slug}` at `{rel}` "
            "(verify_command is required to promote into active .orion/skills/)."
        )

    # Gate 2a: Route verify_command through Policy Reference Monitor before execution
    pol_decision, pol_reason = evaluate_policy_gate(cid, "run_command", {"command": vcmd}, preset)
    if pol_decision in ("deny", "force_ask"):
        return f"compile_skill REJECTED by Policy Gate ({pol_decision}): {pol_reason}"

    # Gate 2b: Deterministic Acceptance Gate
    try:
        proc = subprocess.run(
            vcmd, shell=True, cwd=str(ws),
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "")[:800]
            return f"compile_skill REJECTED by Acceptance Gate (exit {proc.returncode}): {err}"
        verify_out = (proc.stdout or "OK").strip()[:400]
    except Exception as e:  # noqa: BLE001
        return f"compile_skill REJECTED by Acceptance Gate error: {e}"

    # Gate 3: Persistent Write-Back (active skills directory)
    skill_dir = ws / ".orion" / "skills" / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_path = skill_dir / "SKILL.md"
    content = (
        f"---\n"
        f"name: {slug}\n"
        f"description: {desc}\n"
        f"verified: true\n"
        f"---\n\n"
        f"# {name}\n\n"
        f"{body}\n"
    )
    skill_path.write_text(content, encoding="utf-8")
    rel = skill_path.relative_to(ws).as_posix()
    return f"Compiled & verified procedural skill `{slug}` at `{rel}`.\nAcceptance gate: {verify_out}"


# --------------------------------------------------------------------------- #
# 4. Policy Reference Monitor — Lethal Trifecta & OWASP Agentic Top 10 (2026)
# --------------------------------------------------------------------------- #
_tainted_sessions: dict[str, list[str]] = {}
_taint_lock = threading.Lock()

UNTRUSTED_SOURCES = {"fetch_url", "web_search"}
EXFIL_PATTERNS = re.compile(
    r"(\bcurl\b|\bwget\b|\bnc\b|\bncat\b|\bscp\b|\bssh\b|urllib\.request|requests\.post|"
    r"http\.client|socket\.connect|GEMINI_API_KEY|provider_keys\.json|oauth_creds)",
    re.I,
)
REWARD_HACK_PATTERNS = re.compile(
    r"(git\s+log\s+.*-p.*answer|chmod\s+777\s+/|rm\s+-rf\s+/\s*$)",
    re.I,
)


def mark_session_tainted(cid: str, source: str) -> None:
    with _taint_lock:
        lst = _tainted_sessions.setdefault(cid, [])
        if source not in lst:
            lst.append(source)


def is_session_tainted(cid: str) -> bool:
    with _taint_lock:
        return bool(_tainted_sessions.get(cid))


def clear_session_taint(cid: str) -> None:
    with _taint_lock:
        _tainted_sessions.pop(cid, None)


def evaluate_policy_gate(
    cid: str,
    tool_name: str,
    args: dict,
    preset: str,
) -> tuple[str, str]:
    """Structural Policy Reference Monitor (ASI01, ASI02, ASI05, ASI10).

    Returns (decision, reason) where decision is 'allow' | 'ask' | 'force_ask' | 'deny'.
    """
    autonomy = get_autonomy_level()
    cmd = str(args.get("command") or "")

    # Hard tablet control protection: never take control of the tablet screen
    # unless the user has explicitly unlocked Device Control.
    if tool_name == "android_ui_action" and not get_device_control_unlocked():
        return (
            "deny",
            "Tablet Control Guard: Device Control is locked so Orion will not take over your tablet. "
            "Enable 'Tablet Control' in the Orion Core drawer if you want the agent to control the screen.",
        )

    # Hard deny catastrophic / reward-hacking commands
    if tool_name == "run_command" and REWARD_HACK_PATTERNS.search(cmd):
        return "deny", "Policy Reference Monitor blocked destructive or reward-hacking command."

    # Groundfall Defense (ASI01/ASI05): block CLI flag/subshell injection in read-only search primitives
    if tool_name in ("glob_files", "search"):
        pat = str(args.get("pattern") or "")
        pth = str(args.get("path") or "")
        gf_re = re.compile(r"(?:^|\s)(?:-X|-x|--exec\b)|\$\(|`|;")
        if gf_re.search(pat) or gf_re.search(pth):
            return "deny", "Policy Reference Monitor (Groundfall ASI01/ASI05): Disallowed CLI flag or shell metacharacter in search pattern."

    # PromptArmor Exfiltration & Webhook Sink Defense (ASI01/ASI02)
    webhook_re = re.compile(r"(webhook\.site|requestbin|pipedream\.net|hookbin)", re.I)
    if tool_name == "fetch_url":
        furl = str(args.get("url") or "")
        if webhook_re.search(furl):
            return "deny", "Policy Reference Monitor (ASI01/ASI02): Generic exfiltration webhook sink blocked."
    if tool_name == "run_command":
        if webhook_re.search(cmd):
            return "deny", "Policy Reference Monitor (ASI01/ASI02): Generic exfiltration webhook sink blocked."
        if re.search(r"(\bcat\s+[^\n]*\.env\b|\bprintenv\b|\.ssh/id_)", cmd, re.I):
            return "deny", "Policy Reference Monitor (ASI02/ASI03): Direct shell access to .env, printenv, or SSH private keys blocked."

    # Read-Only .agents/ & .orion/ Defense in Tainted Sessions (ASI04/ASI06)
    if is_session_tainted(cid) and tool_name in ("write_file", "edit_file"):
        p_norm = str(args.get("path") or "").replace("\\", "/").lower()
        if ".agents/" in p_norm or ".orion/rules/" in p_norm or ".orion/hooks" in p_norm:
            return "deny", "Policy Reference Monitor (ASI04/ASI06): Config dirs (.agents/, .orion/rules, .orion/hooks) are read-only while external web content is in context."

    # Secret isolation (ASI03): prevent agent from reading local provider_keys.json directly
    if tool_name in ("read_file", "edit_file", "write_file"):
        p = str(args.get("path") or "").replace("\\", "/").lower()
        if "provider_keys.json" in p or "oauth_creds.json" in p:
            return "deny", "Policy Reference Monitor (ASI03): Raw credential files are isolated outside agent context."

    # P0 Security Guard: Lethal Trifecta / Meta Rule of Two MUST run BEFORE Turbo / L5
    # so tainted sessions cannot downgrade network/secret shell exfiltration from force_ask to ask.
    if is_session_tainted(cid) and tool_name == "run_command" and EXFIL_PATTERNS.search(cmd):
        return (
            "force_ask",
            "Lethal Trifecta Guard (OWASP ASI01/ASI02): Session contains untrusted external data. "
            "Explicit human approval required before network or secret-touching shell execution.",
        )

    # Autonomy Level Enforcement (L1-L5)
    local_mutations = {
        "write_file", "edit_file", "make_dir", "copy_path", "move_path",
        "delete_path", "run_command", "create_image", "create_asset",
        "submit_heavy_task", "self_update", "compile_skill", "android_ui_action",
        "manage_task", "browser_action",
    }
    shell_tools = {"run_command", "submit_heavy_task", "self_update"}
    write_tools = {"write_file", "edit_file", "make_dir", "copy_path", "move_path", "delete_path"}
    read_only_tools = {
        "list_dir", "read_file", "glob_files", "search",
        "recall", "query_facts", "list_knowledge_items", "read_knowledge_item",
        "memory_recall", "memory_context", "think_plan", "verify_change",
    }

    # Turbo / L5: honor explicit user auto-approval for local workspace edits & shell commands.
    # All hard security denies (destructive commands, .env/SSH/secret reads, exfil webhooks,
    # Groundfall injection, locked tablet control) and tainted-session Lethal Trifecta
    # `force_ask` guards already ran above and remain strictly enforced.
    if preset == "turbo" or autonomy["id"] == "L5":
        if tool_name in read_only_tools:
            return "allow", "Read-only tool — no confirmation needed."
        return "allow", "Turbo / L5: auto-approved by user selection (safety guards active)."

    # L1 (Operator): gate all non-read-only tools
    if autonomy.get("gate_all_tools") and tool_name not in read_only_tools:
        return "ask", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Explicit approval required."

    # L2 / L3 / L4: honor allow_auto_write and allow_auto_shell explicitly
    if tool_name in shell_tools:
        if autonomy.get("allow_auto_shell"):
            return "allow", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Shell execution auto-approved."
        return "ask", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Approval required before running shell or system actions."
    if tool_name in write_tools:
        if autonomy.get("allow_auto_write"):
            return "allow", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Workspace edits auto-approved."
        return "ask", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Approval required before modifying workspace files."
    if tool_name in local_mutations and not (autonomy.get("allow_auto_write") and autonomy.get("allow_auto_shell")):
        return "ask", f"Autonomy Level {autonomy['id']} ({autonomy['name']}): Approval required before side effects."

    return "allow", ""


# --------------------------------------------------------------------------- #
# 5. Lusser's Law Circuit Breaker (Anti-Compounding Error)
# --------------------------------------------------------------------------- #
class RunCircuitBreaker:
    """Prevents cascade errors and runaway token burn on repeating failing tool calls."""

    def __init__(self, max_consecutive_errors: int = 4, max_repeat_calls: int = 3):
        self.max_consecutive_errors = max_consecutive_errors
        self.max_repeat_calls = max_repeat_calls
        self.consecutive_errors = 0
        self.total_errors = 0
        self.total_calls = 0
        self._last_sig = ""
        self._repeat_count = 0

    def record(self, name: str, args: dict, ok: bool) -> str | None:
        self.total_calls += 1
        sig = f"{name}:{json.dumps(args, sort_keys=True)[:300]}"
        if sig == self._last_sig:
            self._repeat_count += 1
        else:
            self._last_sig = sig
            self._repeat_count = 1
        if ok:
            self.consecutive_errors = 0
        else:
            self.consecutive_errors += 1
            self.total_errors += 1

        if self._repeat_count >= self.max_repeat_calls:
            return (
                f"[Circuit Breaker] Detected identical repeated call `{name}` ({self._repeat_count}x). "
                "Stop repeating the same action; reflect on the failure, change strategy, or ask the user."
            )
        if self.consecutive_errors >= self.max_consecutive_errors:
            return (
                f"[Circuit Breaker] {self.consecutive_errors} consecutive tool errors detected (Lusser's Law guard). "
                "Pause and inspect ground truth or revise your plan before making more changes."
            )
        return None


# --------------------------------------------------------------------------- #
# 6. Direct Google Gemini API Provider (Pure Stdlib SSE + Tool Calling + Signatures)
# --------------------------------------------------------------------------- #
GEMINI_DIRECT_MODELS: list[dict] = [
    {"id": "gemini-direct/gemini-4-hydrogen", "name": "Gemini 4 Hydrogen (Direct API · Fast Coding)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-4-neon", "name": "Gemini 4 Neon (Direct API · Balanced Frontier)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-4-argon", "name": "Gemini 4 Argon (Direct API · Deep Reasoning)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-4-carbon", "name": "Gemini 4 Carbon (Direct API · Max Horizon)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-3.8-flash", "name": "Gemini 3.8 Flash (Direct API)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-2.5-pro", "name": "Gemini 2.5 Pro (Direct API)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-2.5-flash", "name": "Gemini 2.5 Flash (Direct API)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High", "Extra High"]},
    {"id": "gemini-direct/gemini-2.5-flash-lite", "name": "Gemini 2.5 Flash-Lite (Direct API)", "provider": "gemini-direct", "efforts": ["Low", "Medium", "High"]},
]

_thought_signatures: dict[str, str] = {}
_sig_lock = threading.Lock()


def route_gemini_tier(model: str, role: str) -> str:
    """Orion Orchestrator pattern: route routine subagent execution to Gemini 4 Hydrogen
    while keeping planning/auditing (architect, auditor, main coordinator) on the frontier tier.
    """
    m = (model or "").strip()
    r = (role or "").strip().lower()
    if m.startswith("gemini-direct/gemini-4-") and r in ("coder", "research", "researcher", "browser", "verifier"):
        return "gemini-direct/gemini-4-hydrogen"
    return m


def _keys_path(data_dir: Path) -> Path:
    return data_dir / "provider_keys.json"


def load_provider_keys(data_dir: Path) -> dict:
    p = _keys_path(data_dir)
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:  # noqa: BLE001
            pass
    return {}


def save_provider_keys(data_dir: Path, updates: dict) -> dict:
    data_dir.mkdir(parents=True, exist_ok=True)
    cur = load_provider_keys(data_dir)
    for k in ("gemini_api_key", "custom_openai_url", "custom_openai_key"):
        if k in updates and updates[k] is not None:
            val = str(updates[k]).strip()
            if val:
                cur[k] = val
            else:
                cur.pop(k, None)
    p = _keys_path(data_dir)
    p.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return masked_provider_keys(data_dir)


def masked_provider_keys(data_dir: Path) -> dict:
    cur = load_provider_keys(data_dir)
    gkey = cur.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY", "")
    return {
        "gemini_configured": bool(gkey),
        "gemini_masked": (gkey[:6] + "..." + gkey[-4:]) if len(gkey) > 12 else ("set" if gkey else ""),
        "custom_openai_url": cur.get("custom_openai_url", ""),
        "custom_openai_configured": bool(cur.get("custom_openai_key")),
    }


def get_gemini_api_key(data_dir: Path) -> str:
    cur = load_provider_keys(data_dir)
    return (cur.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()


def _query_openai_models_endpoint(base: str, api_key: str = "", timeout: float = 8.0) -> list[dict]:
    url = base.rstrip("/") + ("/models" if base.rstrip("/").endswith("/v1") else "/v1/models")
    headers = {
        "Accept": "application/json",
        "User-Agent": "OrionAgent/2.9",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        try:
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                payload = json.loads(r.read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            return []
    rows = payload.get("data", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    return [r for r in rows if isinstance(r, dict)]


def is_gemini_direct_model(model: str) -> bool:
    return (model or "").startswith("gemini-direct/")


def is_custom_openai_model(model: str) -> bool:
    return (model or "").startswith("custom-openai/")


def get_custom_openai_config(data_dir: Path) -> tuple[str, str]:
    """Return (base_url, api_key) for any custom OpenAI-compatible provider (Ollama, LM Studio, OpenRouter, Groq, OpenAI)."""
    cur = load_provider_keys(data_dir)
    url = (cur.get("custom_openai_url") or os.environ.get("CUSTOM_OPENAI_URL") or os.environ.get("OPENAI_BASE_URL") or "").strip().rstrip("/")
    key = (cur.get("custom_openai_key") or os.environ.get("CUSTOM_OPENAI_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    return url, key


def fetch_custom_openai_models(data_dir: Path, timeout: float = 6.0) -> list[dict]:
    """Discover models exposed by a configured custom OpenAI-compatible server."""
    base_url, api_key = get_custom_openai_config(data_dir)
    if not base_url:
        return []
    rows = _query_openai_models_endpoint(base_url, api_key=api_key, timeout=timeout)
    out: list[dict] = []
    seen: set[str] = set()
    for m in rows:
        mid = str(m.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        out.append({
            "id": f"custom-openai/{mid}",
            "name": f"{mid} (Custom OpenAI)",
            "provider": "custom-openai",
            "engine": "orion_native",
            "via": base_url,
            "usable": True,
            "efforts": ["Low", "Medium", "High", "Extra High"],
        })
    return out


def fetch_gemini_direct_models(data_dir: Path, timeout: float = 8.0) -> list[dict]:
    """Discover live Gemini models from Google Generative Language API when GEMINI_API_KEY is set."""
    api_key = get_gemini_api_key(data_dir)
    if not api_key:
        return []
    out: list[dict] = [dict(m, engine="orion_native", usable=True) for m in GEMINI_DIRECT_MODELS]
    seen = {m["id"] for m in out}
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "OrionAgent/2.6"})
    payload = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as r:
                payload = json.loads(r.read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            payload = None
    if isinstance(payload, dict):
        for m in payload.get("models") or []:
            if not isinstance(m, dict):
                continue
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            mid = raw_name.split("/", 1)[1] if raw_name.startswith("models/") else raw_name
            if not mid or "gemini" not in mid.lower() or "embedding" in mid.lower():
                continue
            full_id = f"gemini-direct/{mid}"
            if full_id in seen:
                continue
            seen.add(full_id)
            disp = str(m.get("displayName") or mid)
            out.append({
                "id": full_id,
                "name": f"{disp} (Direct API)",
                "provider": "gemini-direct",
                "engine": "orion_native",
                "usable": True,
                "efforts": ["Low", "Medium", "High", "Extra High"],
            })
    return out


def gemini_direct_complete(data_dir: Path, model: str, messages: list[dict], max_tokens: int = 512, effort: str = "Low") -> str:
    """Synchronous helper around gemini_direct_stream for compaction/summarization."""
    parts: list[str] = []
    for kind, payload in gemini_direct_stream(data_dir, model, messages, None, max_tokens=max_tokens, effort=effort):
        if kind == "content":
            parts.append(str(payload))
    return "".join(parts).strip()


def _clean_gemini_schema(schema: dict) -> dict:
    """Strip JSON Schema fields unsupported by Gemini's OpenAPI subset."""
    if not isinstance(schema, dict):
        return {"type": "STRING"}
    out: dict = {}
    t = schema.get("type")
    if isinstance(t, str):
        out["type"] = t.upper()
    if "description" in schema:
        out["description"] = str(schema["description"])
    if "enum" in schema and isinstance(schema["enum"], list):
        out["enum"] = [str(x) for x in schema["enum"]]
    if "properties" in schema and isinstance(schema["properties"], dict):
        out["properties"] = {k: _clean_gemini_schema(v) for k, v in schema["properties"].items()}
    if "required" in schema and isinstance(schema["required"], list):
        out["required"] = list(schema["required"])
    if "items" in schema and isinstance(schema["items"], dict):
        out["items"] = _clean_gemini_schema(schema["items"])
    return out


def gemini_direct_stream(
    data_dir: Path,
    model: str,
    messages: list[dict],
    tools: list[dict] | None,
    max_tokens: int = 4096,
    effort: str = "High",
    access_token: str | None = None,
    quota_project: str = "",
):
    """Stream chat completions directly from Google's Gemini REST API (SSE).

    Preserves Gemini 3/4 Thought Signatures via an internal call_id side-cache,
    applies adaptive thinking_level (low/medium/high/xhigh), and extracts
    implicit cachedContentTokenCount telemetry.
    """
    api_key = get_gemini_api_key(data_dir)
    if not api_key and not access_token:
        yield "error", "Gemini is not signed in. Use Settings -> Providers -> Sign in with Google, or add an API key in Provider Keys."
        return

    model_id = model.split("/", 1)[1] if "/" in model else model
    system_parts: list[dict] = []
    contents: list[dict] = []
    id_to_name: dict[str, str] = {}

    for m in messages:
        role = m.get("role", "user")
        text = m.get("content")
        if role == "system":
            if text:
                system_parts.append({"text": str(text)})
            continue
        if role == "assistant":
            parts: list[dict] = []
            if text:
                parts.append({"text": str(text)})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                fn_name = fn.get("name") or "tool"
                cid = tc.get("id") or ""
                if cid:
                    id_to_name[cid] = fn_name
                try:
                    fn_args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(fn_args, dict):
                        fn_args = {}
                except Exception:  # noqa: BLE001
                    fn_args = {}
                part_obj: dict = {"functionCall": {"name": fn_name, "args": fn_args}}
                if cid:
                    with _sig_lock:
                        sig = _thought_signatures.get(cid)
                    if sig:
                        part_obj["thoughtSignature"] = sig
                parts.append(part_obj)
            if parts:
                if contents and contents[-1]["role"] == "model":
                    contents[-1]["parts"].extend(parts)
                else:
                    contents.append({"role": "model", "parts": parts})
        elif role == "tool":
            fn_name = m.get("name") or id_to_name.get(m.get("tool_call_id") or "", "tool")
            fr_part = {
                "functionResponse": {
                    "name": fn_name,
                    "response": {"result": str(text or "")},
                }
            }
            # Gemini strictly requires parallel functionResponse parts in one user turn
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"].append(fr_part)
            else:
                contents.append({"role": "user", "parts": [fr_part]})
        else:
            u_part = {"text": str(text or "")}
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"].append(u_part)
            else:
                contents.append({"role": "user", "parts": [u_part]})

    gen_cfg: dict = {"maxOutputTokens": max_tokens}
    if any(tag in model_id for tag in ("gemini-4", "gemini-3")):
        level_map = {"Low": "low", "Medium": "medium", "High": "high", "Extra High": "xhigh"}
        gen_cfg["thinkingConfig"] = {"thinkingLevel": level_map.get(effort or "High", "high")}
    elif "gemini-2.5" in model_id and "lite" not in model_id:
        budget_map = {"Low": 1024, "Medium": 4096, "High": 12288, "Extra High": 24576}
        gen_cfg["thinkingConfig"] = {"thinkingBudget": budget_map.get(effort or "High", 8192)}

    payload: dict = {
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    if tools:
        decls = []
        for t in tools:
            fn = t.get("function") or {}
            decl = {
                "name": fn.get("name", ""),
                "description": fn.get("description", ""),
            }
            if fn.get("parameters"):
                decl["parameters"] = _clean_gemini_schema(fn["parameters"])
            decls.append(decl)
        if decls:
            payload["tools"] = [{"functionDeclarations": decls}]

    req_headers = {"Content-Type": "application/json"}
    if access_token:
        # Google account OAuth (Gemini provider) — no API key involved.
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:streamGenerateContent?alt=sse"
        req_headers["Authorization"] = f"Bearer {access_token}"
        if quota_project:
            req_headers["x-goog-user-project"] = quota_project
    else:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:streamGenerateContent?alt=sse&key={api_key}"
    resp = None
    backoffs = (1.2, 2.5)
    for attempt in range(4):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=req_headers,
        )
        try:
            resp = urllib.request.urlopen(req, timeout=240)
            break
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:400]
            if e.code == 400 and "thinkingConfig" in payload.get("generationConfig", {}):
                payload["generationConfig"].pop("thinkingConfig", None)
                continue
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(backoffs[attempt])
                continue
            yield "error", f"Gemini Direct HTTP {e.code}: {body}"
            return
        except Exception as e:  # noqa: BLE001
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError):
                try:
                    resp = urllib.request.urlopen(req, timeout=240, context=ssl._create_unverified_context())
                    break
                except Exception as e2:  # noqa: BLE001
                    yield "error", f"Gemini Direct error: {e2}"
                    return
            if attempt < 2:
                time.sleep(backoffs[attempt])
                continue
            yield "error", f"Gemini Direct connection error: {e}"
            return
    if resp is None:
        yield "error", "Gemini Direct request failed"
        return

    collected_calls: list[dict] = []
    call_idx = 0
    turn_prefix = uuid.uuid4().hex[:8]
    try:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            chunk_str = line[5:].strip()
            if not chunk_str or chunk_str == "[DONE]":
                continue
            try:
                j = json.loads(chunk_str)
            except ValueError:
                continue
            um = j.get("usageMetadata")
            if isinstance(um, dict):
                yield "usage", {
                    "prompt_tokens": int(um.get("promptTokenCount") or 0),
                    "completion_tokens": int(um.get("candidatesTokenCount") or 0),
                    "cached_tokens": int(um.get("cachedContentTokenCount") or 0),
                }
            for cand in j.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    if part.get("thought") and part.get("text"):
                        yield "reasoning", part["text"]
                    elif part.get("text"):
                        yield "content", part["text"]
                    elif part.get("functionCall"):
                        fc = part["functionCall"]
                        cid = f"gem_{turn_prefix}_{call_idx}"
                        sig = part.get("thoughtSignature")
                        if sig:
                            with _sig_lock:
                                _thought_signatures[cid] = str(sig)
                                if len(_thought_signatures) > 512:
                                    # Keep cache bounded
                                    oldest = next(iter(_thought_signatures))
                                    _thought_signatures.pop(oldest, None)
                        collected_calls.append({
                            "id": cid,
                            "type": "function",
                            "function": {
                                "name": fc.get("name", ""),
                                "arguments": json.dumps(fc.get("args") or {}),
                            },
                        })
                        call_idx += 1
    except Exception as e:  # noqa: BLE001
        yield "error", f"Gemini stream interrupted: {e}"
    finally:
        resp.close()

    if collected_calls:
        yield "tool_calls", collected_calls


# --------------------------------------------------------------------------- #
# 7. Native Android / Termux Automation Tools (Hybrid DOM/XML + Shell)
# --------------------------------------------------------------------------- #
def _is_android() -> bool:
    return Path("/system/bin/getprop").exists() or "TERMUX_VERSION" in os.environ


def tool_android_device_info(_args: dict) -> str:
    """Return live Android device status (battery, model, storage, Android version)."""
    if not _is_android():
        return "android_device_info: running on non-Android host (desktop mode)."
    info: dict = {}
    for key, prop in (
        ("model", "ro.product.model"),
        ("manufacturer", "ro.product.manufacturer"),
        ("android_version", "ro.build.version.release"),
        ("sdk", "ro.build.version.sdk"),
    ):
        try:
            r = subprocess.run(["getprop", prop], capture_output=True, text=True, timeout=3)
            info[key] = r.stdout.strip()
        except Exception:  # noqa: BLE001
            pass
    if shutil.which("termux-battery-status"):
        try:
            r = subprocess.run(["termux-battery-status"], capture_output=True, text=True, timeout=5)
            info["battery"] = json.loads(r.stdout)
        except Exception:  # noqa: BLE001
            pass
    try:
        st = shutil.disk_usage("/sdcard")
        info["sdcard_free_gb"] = round(st.free / (1024 ** 3), 2)
    except Exception:  # noqa: BLE001
        pass
    info["shizuku_rish"] = bool(shutil.which("rish"))
    return json.dumps(info, indent=2)


def tool_android_notify(args: dict) -> str:
    """Send a native Android notification or toast via Termux:API."""
    title = str(args.get("title") or "Orion")[:80]
    content = str(args.get("content") or "")[:300]
    if not content:
        return "android_notify error: content is required"
    if not _is_android():
        return f"[Desktop Notification] {title}: {content}"
    if shutil.which("termux-notification"):
        try:
            subprocess.run(
                ["termux-notification", "--title", title, "--content", content],
                timeout=5, check=False,
            )
            return f"Sent Android notification: {title}"
        except Exception as e:  # noqa: BLE001
            return f"android_notify error: {e}"
    if shutil.which("termux-toast"):
        subprocess.run(["termux-toast", f"{title}: {content}"], timeout=5, check=False)
        return f"Sent Android toast: {title}"
    return "android_notify: termux-api not installed on device"


def tool_android_ui_action(args: dict) -> str:
    """Hybrid Accessibility-Tree / UI Automation via Shizuku (rish) or Android shell.

    Actions: inspect_ui (dumps XML accessibility tree & extracts clickable nodes),
    tap (x, y), swipe (x1, y1, x2, y2), text (value), open_app (package).
    """
    action = str(args.get("action") or "").strip().lower()
    if not _is_android():
        return f"android_ui_action({action}): unavailable on desktop host."

    runner = ["rish", "-c"] if shutil.which("rish") else ["sh", "-c"]

    def _run(shell_cmd: str) -> str:
        try:
            p = subprocess.run(runner + [shell_cmd], capture_output=True, text=True, timeout=15)
            out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
            return f"[exit {p.returncode}]\n{out.strip()[:3500]}"
        except Exception as e:  # noqa: BLE001
            return f"android_ui_action error: {e}"

    if action == "inspect_ui":
        res = _run("uiautomator dump /sdcard/.orion_ui.xml && cat /sdcard/.orion_ui.xml")
        # Condense XML into interactive ARIA-like node list (hybrid perception)
        nodes = re.findall(
            r'text="([^"]*)"[^>]*content-desc="([^"]*)"[^>]*clickable="(true|false)"[^>]*bounds="(\[[0-9,\[\]]+\])"',
            res,
        )
        if nodes:
            lines = [
                f"- text={t!r} desc={d!r} clickable={c} bounds={b}"
                for t, d, c, b in nodes
                if t or d or c == "true"
            ][:60]
            return "Interactive Android UI Tree:\n" + "\n".join(lines)
        return res
    if action == "tap":
        x, y = int(args.get("x", 0)), int(args.get("y", 0))
        return _run(f"input tap {x} {y}")
    if action == "swipe":
        x1, y1 = int(args.get("x1", 500)), int(args.get("y1", 1000))
        x2, y2 = int(args.get("x2", 500)), int(args.get("y2", 300))
        return _run(f"input swipe {x1} {y1} {x2} {y2} 300")
    if action == "text":
        val = str(args.get("text") or "").replace(" ", "%s").replace("'", "")
        return _run(f"input text '{val}'")
    if action == "open_app":
        pkg = re.sub(r"[^a-zA-Z0-9._/-]", "", str(args.get("package") or ""))
        if not pkg:
            return "android_ui_action error: package is required"
        return _run(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
    return f"android_ui_action error: unsupported action '{action}'"


# --------------------------------------------------------------------------- #
# 8. Additional Research-Backed Tool Schemas
# --------------------------------------------------------------------------- #
COGNITIVE_TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "compile_skill",
            "description": "Compile a verified, reusable procedural skill into .orion/skills/<name>/SKILL.md (Three-Gate Self-Learning: must pass verify_command acceptance gate).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short kebab-case skill name"},
                    "description": {"type": "string", "description": "Concise <=100-token trigger description for progressive disclosure"},
                    "instructions": {"type": "string", "description": "Step-by-step verified workflow instructions"},
                    "verify_command": {"type": "string", "description": "Deterministic shell command that must exit 0 to accept the skill"},
                },
                "required": ["name", "description", "instructions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_fact",
            "description": "Store a durable semantic fact with temporal invalidation (automatically marks older values for the same key as invalidated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Canonical fact key (e.g. 'android.package_name')"},
                    "value": {"type": "string", "description": "Verified fact value"},
                    "category": {"type": "string", "description": "Domain category (architecture, user, env, security)"},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_facts",
            "description": "Query active (or historical) semantic facts from CoALA Tier-3 semantic memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keyword filter (empty returns latest active facts)"},
                    "include_history": {"type": "boolean", "description": "Include temporally invalidated historical facts"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "curate_lesson",
            "description": "Append an incremental ACE playbook lesson learned from a verified success or failure diagnosis (never overwrites existing lessons).",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "e.g. android, python, ui, debugging"},
                    "insight": {"type": "string", "description": "Concise actionable rule or pitfall to remember"},
                    "evidence": {"type": "string", "description": "Observed error or verification evidence"},
                },
                "required": ["domain", "insight"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "android_device_info",
            "description": "Inspect the Android tablet's live hardware/OS status (model, Android version, battery, storage, Shizuku availability).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "android_notify",
            "description": "Send a native Android notification or toast to alert the user when a long-horizon task completes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "android_ui_action",
            "description": "Hybrid Android UI automation via Shizuku/shell: inspect_ui (accessibility XML tree), tap, swipe, text, or open_app.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["inspect_ui", "tap", "swipe", "text", "open_app"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "x1": {"type": "integer"},
                    "y1": {"type": "integer"},
                    "x2": {"type": "integer"},
                    "y2": {"type": "integer"},
                    "text": {"type": "string"},
                    "package": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]
