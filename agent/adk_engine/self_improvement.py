"""Closed-Loop Self-Improvement & Reflexion Engine for Nix-Agent-2 (CoALA FTS5 + Claude Code Learned Rules)."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from memory_fts import UnifiedCoalaMemory
except Exception:
    try:
        from ..memory_fts import UnifiedCoalaMemory  # type: ignore
    except Exception:
        UnifiedCoalaMemory = None  # type: ignore

MAX_LEARNED_LINES = 200
MAX_LEARNED_BYTES = 25_000


class SelfImprovementEngine:
    """
    Teaches Nix-Agent-2 to correct and enhance itself after every run:
    1. Evaluates trajectory & CriticSubagent findings (visual, acoustic, code, timing).
    2. Distills verified root-cause lessons into UnifiedCoalaMemory (SQLite WAL + FTS5)
       across Episodic (what failed) and Procedural (actionable rule) tiers.
    3. Syncs verified procedural rules to `.nix/rules/learned.md` (Claude Code's
       bounded 200-line / 25 KB auto-memory contract) for cache-stable prompt injection.
    4. Recalls domain-matched guardrails BEFORE every new run so mistakes never repeat.
    """

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.db_path = self.workspace / "data" / "adk" / "memory" / "coala_fts.db"
        self.learned_md = self.workspace / ".nix" / "rules" / "learned.md"
        self.history_jsonl = self.workspace / "data" / "adk" / "memory" / "reflexion_log.jsonl"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.learned_md.parent.mkdir(parents=True, exist_ok=True)
        self._mem = UnifiedCoalaMemory(self.db_path) if UnifiedCoalaMemory is not None else None

    def teach_lesson(
        self,
        domain: str,
        defect: str,
        root_cause: str,
        rule: str,
        verified: bool = True,
        confidence: float = 0.92,
    ) -> Dict[str, Any]:
        """Persist a verified self-correction lesson into CoALA FTS5 memory and `.nix/rules/learned.md`."""
        ts = time.time()
        lesson_id = hashlib.sha256(f"{domain}:{rule.strip().lower()}".encode("utf-8")).hexdigest()[:12]
        entry = {
            "id": lesson_id,
            "ts": ts,
            "domain": domain,
            "defect": defect.strip(),
            "root_cause": root_cause.strip(),
            "rule": rule.strip(),
            "verified": verified,
            "confidence": confidence,
        }

        if self._mem is not None:
            self._mem.upsert(
                tier="episodic",
                key=f"{domain}:defect:{lesson_id}",
                content=f"Defect: {entry['defect']} | Root cause: {entry['root_cause']}",
                namespace=domain or "global",
                tags=[domain, "defect", "reflexion"],
                confidence=confidence,
                provenance="critic_verified" if verified else "critic_observed",
            )
            self._mem.upsert(
                tier="procedural",
                key=f"{domain}:rule:{lesson_id}",
                content=entry["rule"],
                namespace=domain or "global",
                tags=[domain, "procedural_rule", "self_improvement"],
                confidence=confidence,
                provenance="critic_verified" if verified else "critic_observed",
            )

        with self.history_jsonl.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        if verified:
            self._sync_learned_md(domain=domain, rule=entry["rule"], lesson_id=lesson_id)
        return entry

    def _sync_learned_md(self, domain: str, rule: str, lesson_id: str) -> None:
        """Atomically append deduplicated rule to `.nix/rules/learned.md`, enforcing Claude Code's 200-line / 25 KB cap."""
        header = "# Nix-Agent-2 Learned Procedural Rules (Auto-Maintained)\n"
        bullet = f"- [{domain}][{lesson_id}] {rule}"
        existing_lines: List[str] = []
        if self.learned_md.exists():
            existing_lines = self.learned_md.read_text(encoding="utf-8", errors="replace").splitlines()
        body_lines = [ln for ln in existing_lines if ln.startswith("- [")]
        if any(f"[{lesson_id}]" in ln or rule in ln for ln in body_lines):
            return
        body_lines.append(bullet)
        # Keep most recent rules within 200 lines & 25 KB
        body_lines = body_lines[-(MAX_LEARNED_LINES - 2):]
        content = header + "\n" + "\n".join(body_lines) + "\n"
        while len(content.encode("utf-8")) > MAX_LEARNED_BYTES and len(body_lines) > 1:
            body_lines.pop(0)
            content = header + "\n" + "\n".join(body_lines) + "\n"

        tmp = self.learned_md.with_suffix(".md.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, self.learned_md)

    def recall_guardrails(self, goal: str, domain: str = "", limit: int = 6) -> List[str]:
        """Recall verified procedural rules matching the upcoming task before execution."""
        rules: List[str] = []
        query = f"{domain} {goal}".strip()
        if self._mem is not None and query:
            hits = self._mem.search(query, tiers=("procedural",), limit=limit)
            for h in hits:
                txt = str(h.get("content") or "").strip()
                if txt and txt not in rules:
                    rules.append(txt)
        if not rules and self.learned_md.exists():
            for ln in self.learned_md.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.startswith("- [") and (not domain or f"[{domain}]" in ln):
                    rules.append(ln.split("] ", 1)[-1].strip())
                    if len(rules) >= limit:
                        break
        return rules

    def evaluate_and_learn_from_context(
        self,
        domain: str,
        goal: str,
        critic_issues: List[str],
        ok: bool,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Post-run reflexion: turn any verified critic failure into a permanent self-correction guardrail."""
        taught: List[Dict[str, Any]] = []
        for issue in critic_issues:
            low = issue.lower()
            if "true peak" in low or "dbfs" in low:
                taught.append(self.teach_lesson(
                    domain=domain or "video",
                    defect=issue,
                    root_cause="Single-pass loudnorm overshot True Peak above -1.0 dBFS.",
                    rule="Always chain alimiter=limit=0.82:level=disabled:attack=3:release=50 after loudnorm=I=-14.0:TP=-1.0:LRA=11 so True Peak stays <= -1.0 dBFS.",
                ))
            elif "misaligned" in low or "beat" in low:
                taught.append(self.teach_lesson(
                    domain=domain or "video",
                    defect=issue,
                    root_cause="Percentage-based beat timestamps cut across assembled clip boundaries.",
                    rule="Snap every multi-clip editorial beat boundary 1:1 to segments_used timeline_start timestamps instead of fixed percentages.",
                ))
            elif "occlud" in low or "luma" in low or "matte" in low:
                taught.append(self.teach_lesson(
                    domain=domain or "video",
                    defect=issue,
                    root_cause="LAB behind-subject cutout fired on an uneven/backlit studio wall.",
                    rule="Only activate behind-subject LAB matte when top_luma > 165 AND top_std < 22 (uniform bright wall); otherwise render crisp foreground text over a dark top gradient scrim.",
                ))
            else:
                taught.append(self.teach_lesson(
                    domain=domain or "general",
                    defect=issue,
                    root_cause="Detected by CriticSubagent during post-execution audit.",
                    rule=f"Prevent recurrence of critic defect: {issue[:180]}",
                ))

        if ok and not critic_issues and self._mem is not None:
            self._mem.upsert(
                tier="episodic",
                key=f"{domain or 'general'}:pass:{int(time.time())}",
                content=f"PASS run for '{goal[:120]}' | metrics={json.dumps(metrics or {}, ensure_ascii=False)[:300]}",
                namespace=domain or "global",
                tags=[domain or "general", "pass"],
                confidence=0.9,
                provenance="critic_verified",
            )

        return {
            "ok": ok,
            "issues_audited": len(critic_issues),
            "lessons_taught": len(taught),
            "learned_md": str(self.learned_md),
            "coala_db": str(self.db_path),
        }
