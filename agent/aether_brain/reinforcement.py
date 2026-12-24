"""Blender 5.2 Reinforcement Engine: Scalar Reward Scoring, Few-Shot Trajectory Distillation & User Feedback."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Dict, List

from ..brain.learning import LEARNING
from ..brain.memory import MEMORY
from ..core.state import STATE


class ReinforcementEngine:
    """Computes task rewards (Spatial QA + Tool Success + User Feedback) and distills high-reward exemplars."""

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
                CREATE TABLE IF NOT EXISTS trajectories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    prompt TEXT NOT NULL,
                    tools_json TEXT NOT NULL,
                    qa_score REAL NOT NULL,
                    success_rate REAL NOT NULL,
                    user_rating INTEGER NOT NULL DEFAULT 0,
                    reward REAL NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self._sync_avg(conn)

    def _sync_avg(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT AVG(reward) AS avg_r, COUNT(*) AS c FROM trajectories").fetchone()
        if row and row["c"]:
            STATE.reward_avg = round(float(row["avg_r"]), 1)
            STATE.exemplars_count = int(row["c"])

    def compute_reward(self, qa_score: float, success_rate: float, user_rating: int = 0) -> float:
        """Scalar reward in [0, 100]: 45% Spatial QA + 30% Tool Success + 25% Feedback/Baseline."""
        qa_clamped = max(0.0, min(100.0, float(qa_score)))
        sr_clamped = max(0.0, min(1.0, float(success_rate))) * 100.0
        fb_score = 100.0 if user_rating > 0 else (20.0 if user_rating < 0 else 75.0)
        return round(0.45 * qa_clamped + 0.30 * sr_clamped + 0.25 * fb_score, 1)

    def record_trajectory(
        self,
        prompt: str,
        tool_sequence: List[Dict[str, Any]],
        qa_score: float = 85.0,
        success_rate: float = 1.0,
        user_rating: int = 0,
    ) -> Dict[str, Any]:
        reward = self.compute_reward(qa_score, success_rate, user_rating)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO trajectories (prompt, tools_json, qa_score, success_rate, user_rating, reward, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (prompt, json.dumps(tool_sequence), float(qa_score), float(success_rate), int(user_rating), reward, time.time()),
            )
            tid = int(cur.lastrowid)
            self._sync_avg(conn)

        if reward >= 80.0:
            tool_names = [t.get("tool") or t.get("name", "") for t in tool_sequence]
            LEARNING.record_lesson(
                "exemplar",
                "trajectory",
                f"High-reward ({reward}/100) sequence for '{prompt[:60]}': {' -> '.join(tool_names[:8])}",
                confidence=min(1.0, reward / 100.0),
            )
        elif reward < 60.0:
            LEARNING.record_lesson(
                "reflexion",
                "low_reward",
                f"Low-reward ({reward}/100) on '{prompt[:60]}': verify Spatial QA grounding and lighting balance before finishing.",
                confidence=0.85,
            )

        return {"ok": True, "trajectory_id": tid, "reward": reward}

    def apply_user_feedback(self, trajectory_id: int, rating: int) -> Dict[str, Any]:
        """Apply 👍 (+1) or 👎 (-1) from the Chat Canvas to update trajectory reward & distilled lessons."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM trajectories WHERE id = ?", (int(trajectory_id),)).fetchone()
            if not row:
                return {"ok": False, "error": f"Trajectory {trajectory_id} not found."}
            new_reward = self.compute_reward(row["qa_score"], row["success_rate"], rating)
            conn.execute(
                "UPDATE trajectories SET user_rating = ?, reward = ? WHERE id = ?",
                (int(rating), new_reward, int(trajectory_id)),
            )
            self._sync_avg(conn)
        return {"ok": True, "trajectory_id": trajectory_id, "rating": rating, "reward": new_reward}

    def retrieve_exemplars(self, prompt: str, min_reward: float = 78.0, limit: int = 3) -> List[Dict[str, Any]]:
        """Retrieve top-K high-reward Blender tool trajectories as in-context few-shot reinforcement."""
        tokens = [w.lower() for w in (prompt or "").split() if len(w) >= 3]
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trajectories WHERE reward >= ? ORDER BY reward DESC, created_at DESC LIMIT 40",
                (float(min_reward),),
            ).fetchall()

        scored = []
        for r in rows:
            overlap = sum(1 for t in tokens if t in r["prompt"].lower())
            scored.append((overlap, r["reward"], r))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)

        out = []
        for _ov, _rw, r in scored[:limit]:
            try:
                tools = json.loads(r["tools_json"])
            except Exception:
                tools = []
            out.append({"id": r["id"], "prompt": r["prompt"], "reward": r["reward"], "tools": tools})
        return out


REINFORCEMENT = ReinforcementEngine()
