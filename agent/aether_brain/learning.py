"""Self-Improving Learning & Experience Distillation Engine for Aether Agent."""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Dict, List

from ..core.state import STATE
from .memory import MEMORY

SEED_LESSONS = [
    ("blender52", "compositor", "Use scene.compositing_node_group instead of deprecated scene.node_tree in Blender 5.2."),
    ("blender52", "sky", "Use sky_type='MULTIPLE_SCATTERING' on ShaderNodeTexSky; never use NISHITA."),
    ("blender52", "textures", "Use ShaderNodeTexNoise with noise_type='MULTIFRACTAL'; ShaderNodeTexMusgrave was removed."),
    ("blender52", "render", "Real-time render engine identifier is 'BLENDER_EEVEE', not 'BLENDER_EEVEE_NEXT'."),
    ("composition", "camera", "Avoid framing hero cameras directly behind reflective glazing; use an open 3/4 architectural sightline."),
    ("lighting", "exposure", "Pair golden-hour sky with exposure around -0.65 and warm 3300-3700K key light for crisp contrast."),
]


class LearningEngine:
    """Persists distilled Blender lessons, error->fix pairs, and polish wins across sessions."""

    def __init__(self, db_path: str = "") -> None:
        self.db_path = db_path or MEMORY.db_path
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS lessons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    domain TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    lesson TEXT NOT NULL UNIQUE,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    uses INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            now = time.time()
            for domain, topic, text in SEED_LESSONS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO lessons (domain, topic, lesson, confidence, uses, updated_at)
                    VALUES (?, ?, ?, 1.0, 0, ?)
                    """,
                    (domain, topic, text, now),
                )
            self._sync_count(conn)

    def _sync_count(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT COUNT(*) AS c FROM lessons").fetchone()
        STATE.lessons_count = int(row["c"]) if row else 0

    def query_blender_rag(self, error_text: str) -> str:
        """Local BlenderRAG: match a Blender 5.2 traceback against known API fixes & learned lessons."""
        err = (error_text or "").lower()
        if not err:
            return ""
        builtin_fixes = [
            ("shadernodeoutput", "Use 'ShaderNodeOutputMaterial' (not 'ShaderNodeOutput') for material outputs."),
            ("lamps", "Use 'bpy.data.lights' (not 'bpy.data.lamps') in Blender 5.2."),
            ("node_tree", "Use 'scene.compositing_node_group' (not 'scene.node_tree') for Blender 5.2 compositing."),
            ("nishita", "Use sky_type='MULTIPLE_SCATTERING' (not 'NISHITA') on ShaderNodeTexSky in Blender 5.2."),
            ("musgrave", "Use 'ShaderNodeTexNoise' with noise_type='MULTIFRACTAL'; ShaderNodeTexMusgrave was removed."),
            ("eevee_next", "Use render.engine = 'BLENDER_EEVEE' (not 'BLENDER_EEVEE_NEXT') in Blender 5.2."),
            ("file_slots", "Use CompositorNodeOutputFile.file_output_items (not .file_slots) in Blender 5.2."),
            ("fast", "Use Boolean modifier solver='FLOAT' or 'EXACT' (not 'FAST') in Blender 5.2."),
        ]
        for key, fix in builtin_fixes:
            if key in err:
                return fix
        # Search learned SQLite lessons for matching keywords
        try:
            with self._lock, self._connect() as conn:
                rows = conn.execute(
                    "SELECT topic, lesson FROM lessons ORDER BY confidence DESC, uses DESC LIMIT 20"
                ).fetchall()
                for r in rows:
                    if str(r["topic"]).lower() in err:
                        return str(r["lesson"])
        except Exception:
            pass
        return ""

    def record_lesson(self, domain: str, topic: str, lesson: str, confidence: float = 0.9) -> None:
        clean = (lesson or "").strip()
        if not clean:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lessons (domain, topic, lesson, confidence, uses, updated_at)
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(lesson) DO UPDATE SET
                    confidence = MIN(1.0, lessons.confidence + 0.05),
                    uses = lessons.uses + 1,
                    updated_at = excluded.updated_at
                """,
                (domain.lower(), topic.lower(), clean, float(confidence), time.time()),
            )
            self._sync_count(conn)

    def record_error_fix(self, tool_name: str, error: str, fix_summary: str) -> None:
        msg = f"When '{tool_name}' fails with '{error[:90]}', fix via: {fix_summary[:140]}"
        self.record_lesson("error_fix", tool_name, msg, confidence=0.95)

    def get_relevant_lessons(self, query: str, limit: int = 8) -> List[str]:
        tokens = [w.lower() for w in (query or "").split() if len(w) >= 3]
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT domain, topic, lesson, confidence, uses FROM lessons ORDER BY confidence DESC, updated_at DESC LIMIT 60"
            ).fetchall()

        scored = []
        for r in rows:
            hay = f"{r['domain']} {r['topic']} {r['lesson']}".lower()
            overlap = sum(1 for t in tokens if t in hay)
            priority = 2 if r["domain"] == "blender52" else 0
            scored.append((priority + overlap, r["confidence"], r["lesson"]))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item[2] for item in scored[:limit]]

    def count(self) -> int:
        with self._lock, self._connect() as conn:
            c = conn.execute("SELECT COUNT(*) AS c FROM lessons").fetchone()["c"]
            STATE.lessons_count = int(c)
            return int(c)


LEARNING = LearningEngine()
