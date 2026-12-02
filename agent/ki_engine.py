"""Nix Agent Dual-Tier Knowledge Items (KI) Subsystem (stdlib only).

Implements Nix Agent's dual-tier persistent knowledge architecture:
  - Tier 1 (data/brain/<conv_id>/logs/overview.txt): immutable chronological
    episodic execution logs written per conversation turn.
  - Tier 2 (data/knowledge/<topic>/metadata.json + artifacts/*.md): distilled
    semantic knowledge items with structured manifests for zero-scan reads.
  - Asymmetric Read/Write Privilege Separation:
      * Main agent has READ-ONLY access (`list_knowledge_items`, `read_knowledge_item`,
        `search_knowledge_items`) following the KI-first research protocol.
      * Background `KnowledgeSubagent` holds exclusive WRITE authority using atomic
        temp-file + `os.replace()` writes and a bounded `ThreadPoolExecutor`.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "about",
    "your", "have", "will", "what", "when", "where", "which", "how", "why",
    "can", "should", "could", "would", "make", "create", "update", "build",
    "fix", "add", "use", "using", "based", "all", "new", "our", "are", "was",
})


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "_", (text or "").strip().lower()).strip("_")
    return s[:48] or "general_knowledge"


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via a same-directory temp file + os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _merge_summaries(existing: str, incoming: str, max_chars: int = 800) -> str:
    """Merge an existing KI summary with new knowledge instead of overwriting it."""
    old = (existing or "").strip()
    new = (incoming or "").strip()
    if not old:
        return new[:max_chars]
    if not new:
        return old[:max_chars]
    if new.lower() in old.lower():
        return old[:max_chars]
    if old.lower() in new.lower():
        return new[:max_chars]

    # Split into deduplicated clauses separated by " | "
    parts: list[str] = []
    seen: set[str] = set()
    for chunk in old.split(" | ") + new.split(" | "):
        c = chunk.strip()
        if not c:
            continue
        key = c.lower()
        if key not in seen:
            seen.add(key)
            parts.append(c)

    merged = " | ".join(parts)
    if len(merged) <= max_chars:
        return merged
    # Preserve the first baseline clause plus the most recent clauses within max_chars
    head = parts[0]
    tail_parts: list[str] = []
    remaining = max_chars - len(head) - 3
    for p in reversed(parts[1:]):
        need = len(p) + (3 if tail_parts else 0)
        if need <= remaining:
            tail_parts.append(p)
            remaining -= need
        else:
            break
    if tail_parts:
        tail_parts.reverse()
        return f"{head} | {' | '.join(tail_parts)}"[:max_chars]
    return merged[:max_chars]


def _extract_tokens(text: str) -> list[str]:
    return [
        tok.lower()
        for tok in re.findall(r"[a-zA-Z0-9_]{3,}", text or "")
        if tok.lower() not in _STOPWORDS
    ]


class DualTierKnowledgeStore:
    """Manages Tier 1 brain/ logs and Tier 2 knowledge/ KIs with asymmetric access."""

    def __init__(
        self,
        data_dir: Path,
        *,
        synthesizer: Callable[..., dict[str, Any] | None] | None = None,
        max_workers: int = 2,
    ):
        self.data_dir = Path(data_dir)
        self.brain_dir = self.data_dir / "brain"
        self.knowledge_dir = self.data_dir / "knowledge"
        self._lock = threading.Lock()
        self._synthesizer = synthesizer
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, min(int(max_workers), 4)),
            thread_name_prefix="nix-knowledge-subagent",
        )
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.knowledge_dir.mkdir(parents=True, exist_ok=True)
        self._seed_architecture_ki()

    def set_synthesizer(self, synthesizer: Callable[..., dict[str, Any] | None] | None) -> None:
        """Attach or clear an optional LLM synthesizer callback for background KI distillation."""
        self._synthesizer = synthesizer

    def shutdown(self, wait: bool = True) -> None:
        """Gracefully shut down the bounded background distillation executor."""
        self._executor.shutdown(wait=wait)

    def _seed_architecture_ki(self) -> None:
        meta_path = self.knowledge_dir / "nix_desktop_android_parity" / "metadata.json"
        if meta_path.is_file():
            return
        try:
            self.consolidate_ki(
                topic="nix_desktop_android_parity",
                summary=(
                    "Nix Agent Thin-Shell + Shared Hub architecture & Clean-Room Android Desktop-Parity "
                    "blueprint (4-Zone BREAKPOINTS_V2, 4-Backend HarnessTransport, 33ms Frame Coalescer, SEP-1865 MCP Apps, "
                    "A2UI Native Compose, StrongBox Approval Gate, and WAL SQLite + Thought Signature persistence)."
                ),
                artifact_name="architecture_blueprint.md",
                markdown_content=(
                    "# Nix Agent Desktop & Clean-Room Android Parity Architecture\n\n"
                    "## 1. Thin-Shell & Shared Hub Pattern\n"
                    "- **Desktop**: Thin launcher + shared hub over ConnectRPC, SSE, and WebSockets.\n"
                    "- **Wire Race Mitigations**: Guard against premature EOFs with monotonic `seq_id` cursor replay.\n\n"
                    "## 2. Four-Zone BREAKPOINTS_V2 Adaptive Layout\n"
                    "- **Zone 1**: Left Navigation Sidebar (Projects, Worktree Mode, Inbox, Customizations).\n"
                    "- **Zone 2**: Central Conversation Canvas (Split Right/Down, A2UI & Inline Generative UI, Three.js AI Scene).\n"
                    "- **Zone 3**: Per-Conversation Overview Panel (Review +added/-deleted, Files, Terminal, Plugins).\n"
                    "- **Zone 4**: Tabbed Side Panel (Preview vs. Pinned tabs, Diff Review, Swarm Board, Built-in Browser).\n\n"
                    "## 3. Pluggable Dual-Engine Backend\n"
                    "- **Nix CLI Main Agent**: Streaming NDJSON autonomous runtime with native session resume.\n"
                    "- **Nix Native Agent**: Full tool-calling loop powered by Nous Portal (Hermes proxy :8645 or direct API) and Direct Gemini API.\n"
                ),
                source_refs=["research/nix_agent_android_parity_2026"],
            )
        except Exception:  # noqa: BLE001
            pass

    # ---- Tier 1: Immutable Episodic Brain Logs ----
    def append_brain_log(self, conv_id: str, event_kind: str, text: str) -> None:
        if not conv_id or not text:
            return
        log_dir = self.brain_dir / _slug(conv_id) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        entry = f"[{_iso_now()}] [{event_kind}] {text.strip()[:1200]}\n"
        with self._lock:
            with (log_dir / "overview.txt").open("a", encoding="utf-8") as f:
                f.write(entry)

    # ---- Tier 2: Read-Only Main-Agent Access (KI-First Protocol) ----
    def list_kis(self, limit: int = 20) -> list[dict]:
        items: list[dict] = []
        if not self.knowledge_dir.is_dir():
            return items
        for meta_file in sorted(self.knowledge_dir.glob("*/metadata.json")):
            try:
                m = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(m, dict):
                    m.setdefault("topic", meta_file.parent.name)
                    items.append(m)
            except Exception:  # noqa: BLE001
                continue
        items.sort(key=lambda x: str(x.get("modified") or ""), reverse=True)
        return items[:limit]

    def read_ki(
        self,
        topic: str,
        artifact_name: str = "",
        *,
        offset: int = 0,
        max_chars: int = 14000,
    ) -> str:
        """Read a KI's metadata or a specific artifact with explicit pagination."""
        t_slug = _slug(topic)
        t_dir = self.knowledge_dir / t_slug
        if not t_dir.is_dir():
            avail = ", ".join(k["topic"] for k in self.list_kis()) or "(none)"
            return f"read_knowledge_item: unknown topic '{topic}'. Available KIs: {avail}"

        start = max(0, int(offset))
        window = max(200, int(max_chars))
        meta_path = t_dir / "metadata.json"

        if not artifact_name:
            meta = meta_path.read_text(encoding="utf-8", errors="replace") if meta_path.is_file() else "{}"
            arts = sorted(p.name for p in (t_dir / "artifacts").glob("*.md")) if (t_dir / "artifacts").is_dir() else []
            full = (
                f"# Knowledge Item: {t_slug}\n\n"
                f"## metadata.json\n```json\n{meta}\n```\n\n"
                f"## Artifacts\n" + ("\n".join(f"- {a}" for a in arts) if arts else "(none)")
            )
        else:
            safe_art = Path(artifact_name).name
            art_path = t_dir / "artifacts" / safe_art
            if not art_path.is_file():
                return f"read_knowledge_item: artifact '{safe_art}' not found in '{t_slug}'"
            full = art_path.read_text(encoding="utf-8", errors="replace")

        total = len(full)
        if start >= total:
            return f"[End of content: offset={start} >= total={total} chars]"
        chunk = full[start : start + window]
        end = start + len(chunk)
        if end < total or start > 0:
            chunk += f"\n\n[Showing chars {start}-{end} of {total}; pass offset={end} for next page]"
        return chunk

    def search_knowledge_items(
        self,
        query: str = "",
        topic: str = "",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search across KI metadata and Markdown artifacts by relevance."""
        q_raw = (query or "").strip().lower()
        q_tokens = _extract_tokens(q_raw)
        topic_filter = _slug(topic) if topic else ""
        results: list[dict[str, Any]] = []

        if not self.knowledge_dir.is_dir():
            return results

        for meta_file in sorted(self.knowledge_dir.glob("*/metadata.json")):
            t_dir = meta_file.parent
            t_slug = t_dir.name
            if topic_filter and t_slug != topic_filter:
                continue
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                if not isinstance(meta, dict):
                    continue
            except Exception:  # noqa: BLE001
                continue

            summary = str(meta.get("summary") or "")
            modified = str(meta.get("modified") or "")
            meta_blob = f"{t_slug} {summary} {' '.join(meta.get('source_refs') or [])}".lower()

            base_score = 0.0
            if not q_raw:
                base_score = 1.0
            else:
                if q_raw in t_slug.lower():
                    base_score += 5.0
                if q_raw in summary.lower():
                    base_score += 4.0
                for tok in q_tokens:
                    if tok in t_slug.lower():
                        base_score += 2.0
                    if tok in meta_blob:
                        base_score += 1.5

            best_artifact = ""
            best_snippet = summary[:240]
            best_score = base_score

            art_dir = t_dir / "artifacts"
            if art_dir.is_dir():
                for art_file in sorted(art_dir.glob("*.md")):
                    try:
                        text = art_file.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    low = text.lower()
                    art_score = base_score
                    hit_pos = -1
                    if q_raw:
                        pos = low.find(q_raw)
                        if pos != -1:
                            art_score += 4.0
                            hit_pos = pos
                        for tok in q_tokens:
                            tpos = low.find(tok)
                            if tpos != -1:
                                art_score += 1.0
                                if hit_pos == -1:
                                    hit_pos = tpos
                    if art_score > best_score or (not best_artifact and art_score > 0):
                        best_score = art_score
                        best_artifact = art_file.name
                        if hit_pos != -1:
                            s_start = max(0, hit_pos - 80)
                            s_end = min(len(text), hit_pos + 180)
                            best_snippet = text[s_start:s_end].replace("\n", " ").strip()
                        else:
                            best_snippet = text[:240].replace("\n", " ").strip()

            if best_score > 0:
                results.append({
                    "topic": t_slug,
                    "summary": summary,
                    "artifact_name": best_artifact,
                    "snippet": best_snippet,
                    "score": round(best_score, 3),
                    "modified": modified,
                })

        results.sort(key=lambda x: (x["score"], x["modified"]), reverse=True)
        return results[: max(1, int(limit))]

    def format_ki_prompt_summaries(self, limit: int = 8) -> str:
        kis = self.list_kis(limit=limit)
        if not kis:
            return "(no Knowledge Items distilled yet)"
        lines = []
        for k in kis:
            paths = ", ".join((k.get("artifact_paths") or [])[:4])
            lines.append(f"- `{k['topic']}`: {k.get('summary', '')[:180]} (artifacts: {paths or 'overview.md'})")
        return "\n".join(lines)

    # ---- Tier 2: Exclusive Background Knowledge Subagent Writer ----
    def consolidate_ki(
        self,
        topic: str,
        summary: str,
        artifact_name: str,
        markdown_content: str,
        source_refs: list[str] | None = None,
    ) -> dict:
        """Exclusive background writer: atomically creates/updates a Tier 2 Knowledge Item.

        Merges `metadata.json["summary"]` rather than overwriting prior knowledge,
        and preserves all deduplicated `source_refs` and `artifact_paths` without truncation.
        """
        t_slug = _slug(topic)
        t_dir = self.knowledge_dir / t_slug
        art_dir = t_dir / "artifacts"
        art_dir.mkdir(parents=True, exist_ok=True)
        safe_art = re.sub(r"[^a-zA-Z0-9._-]+", "_", artifact_name or "overview.md")
        if not safe_art.endswith(".md"):
            safe_art += ".md"
        art_path = art_dir / safe_art
        meta_path = t_dir / "metadata.json"
        now_iso = _iso_now()

        with self._lock:
            _atomic_write_text(art_path, markdown_content.strip() + "\n")
            meta: dict = {}
            if meta_path.is_file():
                try:
                    loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        meta = loaded
                except Exception:  # noqa: BLE001
                    meta = {}
            refs = list(dict.fromkeys((meta.get("source_refs") or []) + (source_refs or [])))
            rel_art = f"artifacts/{safe_art}"
            apaths = list(dict.fromkeys((meta.get("artifact_paths") or []) + [rel_art]))
            merged_summary = _merge_summaries(str(meta.get("summary") or ""), summary or t_slug)
            meta.update({
                "topic": t_slug,
                "summary": merged_summary or t_slug,
                "created": meta.get("created") or now_iso,
                "modified": now_iso,
                "source_refs": refs,
                "artifact_paths": apaths,
            })
            _atomic_write_text(meta_path, json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        return meta

    def _infer_topic_offline(self, goal: str, final_answer: str, existing_kis: list[dict]) -> str:
        """Structured offline fallback topic selector (replaces hardcoded 5-keyword buckets).

        Matches existing KI topics by token overlap first; otherwise synthesizes a concise
        domain topic slug from the most informative goal tokens.
        """
        tokens = _extract_tokens(goal)
        ans_tokens = _extract_tokens(final_answer[:600])
        query_set = set(tokens) | set(ans_tokens[:12])

        best_topic = ""
        best_overlap = 0
        for ki in existing_kis:
            t_slug = str(ki.get("topic") or "")
            ki_tokens = set(_extract_tokens(f"{t_slug} {ki.get('summary', '')}"))
            overlap = len(query_set & ki_tokens)
            if overlap > best_overlap:
                best_overlap = overlap
                best_topic = t_slug

        if best_topic and best_overlap >= 2:
            return best_topic
        if tokens:
            return _slug("_".join(tokens[:3]))
        return "workspace_engineering"

    def distill_conversation_async(
        self,
        conv_id: str,
        goal: str,
        final_answer: str,
        tools_used: list[str],
        *,
        synthesizer: Callable[..., dict[str, Any] | None] | None = None,
    ) -> Future:
        """Background KNOWLEDGE SUBAGENT: distills completed runs via bounded ThreadPoolExecutor."""
        synth_fn = synthesizer or self._synthesizer

        def _worker() -> dict | None:
            try:
                self.append_brain_log(
                    conv_id,
                    "episode_complete",
                    f"Goal: {goal[:300]} | Tools: {','.join(tools_used[:10])}",
                )
                if len(final_answer or "") < 120 or not goal:
                    return None

                existing_kis = self.list_kis(limit=30)
                synth_out: dict[str, Any] | None = None
                if callable(synth_fn):
                    try:
                        res = synth_fn(goal, final_answer, tools_used, existing_kis)
                        if isinstance(res, dict):
                            synth_out = res
                    except Exception:  # noqa: BLE001
                        synth_out = None

                if synth_out and synth_out.get("topic"):
                    topic = _slug(str(synth_out["topic"]))
                    summary = str(synth_out.get("summary") or f"Distilled knowledge for {topic}: {goal[:120]}")
                    art_name = str(synth_out.get("artifact_name") or f"{_slug(conv_id)}_patterns.md")
                    md = str(synth_out.get("markdown") or "").strip()
                    extra_refs = [str(x) for x in (synth_out.get("source_refs") or []) if str(x).strip()]
                else:
                    topic = self._infer_topic_offline(goal, final_answer, existing_kis)
                    summary = f"{goal[:140]}"
                    art_name = f"{_slug(conv_id)}_patterns.md"
                    md = ""
                    extra_refs = []

                if not md:
                    md = (
                        f"# {goal[:100]}\n\n"
                        f"- **Conversation ID**: `{conv_id}`\n"
                        f"- **Distilled At**: `{_iso_now()}`\n"
                        f"- **Tools Observed**: `{', '.join(tools_used[:12]) or 'none'}`\n\n"
                        f"## Key Findings & Outcome\n\n{final_answer[:3500]}\n"
                    )

                refs = [f"brain/{_slug(conv_id)}/logs/overview.txt"] + extra_refs
                return self.consolidate_ki(
                    topic=topic,
                    summary=summary,
                    artifact_name=art_name,
                    markdown_content=md,
                    source_refs=refs,
                )
            except Exception:  # noqa: BLE001
                return None

        return self._executor.submit(_worker)


KI_READ_TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "list_knowledge_items",
            "description": "List all distilled Tier-2 Knowledge Items (KIs) and their artifact paths. Follow the KI-first protocol before scanning the workspace.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_knowledge_item",
            "description": "Read a Tier-2 Knowledge Item's metadata or a specific Markdown artifact directly by topic and artifact_name (read-only, paginated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "KI topic directory name"},
                    "artifact_name": {"type": "string", "description": "Optional specific .md artifact filename"},
                    "offset": {"type": "integer", "description": "Optional character offset for pagination"},
                    "max_chars": {"type": "integer", "description": "Optional max characters to return per page"},
                },
                "required": ["topic"],
            },
        },
    },
]
