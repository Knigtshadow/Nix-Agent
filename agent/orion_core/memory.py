"""SQLite (WAL + FTS5) store: runs, events, long-term memory, failure records, skill stats."""
from __future__ import annotations
import json, re, sqlite3, time, threading
from pathlib import Path

from . import vector

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, agent TEXT, goal TEXT, status TEXT, options TEXT, summary TEXT,
  result TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL, kind TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS ev_run ON events(run_id, seq);
CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, title TEXT, body TEXT, tags TEXT,
  data TEXT, ts REAL, hits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS skill_stats(name TEXT PRIMARY KEY, uses INTEGER DEFAULT 0, wins INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS memory_vec(id INTEGER PRIMARY KEY, emb TEXT, vec BLOB);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL, provider TEXT, model TEXT, input INTEGER, output INTEGER);
"""
FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(title, body, tags)"


def _fts_query(q: str) -> str:
    toks = [t for t in re.findall(r"[A-Za-z0-9_]{3,}", q.lower())][:12]
    return " OR ".join(f'"{t}"' for t in toks)


class Store:
    def __init__(self, path: str | Path, embedder=None):
        self.path = str(path); self.embedder = embedder or vector.HashEmbedder()
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._wlock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            try:
                c.execute(FTS); self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            try:
                c.execute("ALTER TABLE memory ADD COLUMN utility REAL DEFAULT 0")        # migration for older databases
            except sqlite3.OperationalError:
                pass

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=30)
        try:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
        except Exception:
            c.close(); raise
        return c

    def _exec(self, sql, args=(), many=False):
        with self._wlock:
            c = self._conn()
            try:
                cur = c.execute(sql, args); c.commit()
                return cur.lastrowid
            finally:
                c.close()

    def _q(self, sql, args=()):
        c = self._conn()
        try:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    # ---- runs ----
    def create_run(self, run_id, agent, goal, options):
        now = time.time()
        self._exec("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
                   (run_id, agent, goal, "queued", json.dumps(options), "", "{}", now, now))

    def update_run(self, run_id, **f):
        if "result" in f and not isinstance(f["result"], str):
            f["result"] = json.dumps(f["result"], default=str)
        f["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in f)
        self._exec(f"UPDATE runs SET {cols} WHERE id=?", (*f.values(), run_id))

    def get_run(self, run_id):
        r = self._q("SELECT * FROM runs WHERE id=?", (run_id,))
        if not r:
            return None
        r = r[0]; r["options"] = json.loads(r["options"] or "{}"); r["result"] = json.loads(r["result"] or "{}")
        return r

    def list_runs(self, limit=50):
        return self._q("SELECT id,agent,goal,status,summary,created,updated FROM runs ORDER BY created DESC LIMIT ?", (limit,))

    def add_event(self, run_id, kind, data) -> int:
        return self._exec("INSERT INTO events(run_id,ts,kind,data) VALUES(?,?,?,?)",
                          (run_id, time.time(), kind, json.dumps(data, default=str)))

    def get_events(self, run_id, after=0):
        rows = self._q("SELECT seq,ts,kind,data FROM events WHERE run_id=? AND seq>? ORDER BY seq", (run_id, after))
        for r in rows:
            r["data"] = json.loads(r["data"])
        return rows

    # ---- memory ----
    def remember(self, kind, title, body, tags=(), data=None) -> int:
        tags_s = " ".join(tags)
        with self._wlock:
            c = self._conn()
            try:
                cur = c.execute("INSERT INTO memory(kind,title,body,tags,data,ts) VALUES(?,?,?,?,?,?)",
                                (kind, title[:200], body[:20000], tags_s, json.dumps(data or {}), time.time()))
                if self.fts:
                    c.execute("INSERT INTO memory_fts(rowid,title,body,tags) VALUES(?,?,?,?)",
                              (cur.lastrowid, title, body, tags_s))
                try:
                    c.execute("INSERT OR REPLACE INTO memory_vec VALUES(?,?,?)", (cur.lastrowid, self.embedder.name, vector.pack(self.embedder.embed(f"{title}\n{body[:3000]} {tags_s}"))))
                except Exception:
                    pass                                         # embedding failure must never lose the memory
                c.commit()
                return cur.lastrowid
            finally:
                c.close()

    def search(self, query, kinds=None, limit=5):
        """Hybrid retrieval: BM25 (FTS5) + vector cosine fused with reciprocal-rank fusion, then small boosts for
        recency, past usefulness (feedback/outcomes) and use count."""
        q = _fts_query(query)
        if not q and not query.strip():
            return []
        fts_ids, vec_ids, rows = [], [], {}
        if q and self.fts:
            try:
                for r in self._q("SELECT m.*, bm25(memory_fts) AS s FROM memory_fts f JOIN memory m ON m.id=f.rowid WHERE memory_fts MATCH ? ORDER BY s LIMIT ?", (q, limit * 6)):
                    rows[r["id"]] = r; fts_ids.append(r["id"])
            except sqlite3.OperationalError:
                pass
        if not fts_ids and q:
            like = f"%{query.split()[0]}%"
            for r in self._q("SELECT *, 0 AS s FROM memory WHERE title LIKE ? OR body LIKE ? LIMIT ?", (like, like, limit * 6)):
                rows[r["id"]] = r; fts_ids.append(r["id"])
        try:
            qv = self.embedder.embed(query)
            scored = []
            for r in self._q("SELECT m.*, v.vec FROM memory_vec v JOIN memory m ON m.id=v.id WHERE v.emb=? ORDER BY m.id DESC LIMIT 5000", (self.embedder.name,)):
                c = vector.cosine(qv, vector.unpack(r.pop("vec")))
                if c > 0.05:
                    scored.append((c, r))
            scored.sort(key=lambda t: -t[0])
            for c, r in scored[: limit * 6]:
                r.setdefault("s", 0); rows.setdefault(r["id"], r); vec_ids.append(r["id"])
        except Exception:
            pass
        now = time.time(); out = []
        for rid, r in rows.items():
            if kinds and r["kind"] not in kinds:
                continue
            score = 0.0
            if rid in fts_ids:
                score += 1.0 / (60 + fts_ids.index(rid))
            if rid in vec_ids:
                score += 1.0 / (60 + vec_ids.index(rid))
            age_days = (now - r["ts"]) / 86400
            score += 0.01 / (1.0 + age_days) + 0.01 * max(-5, min(5, r.get("utility") or 0)) + 0.001 * min(r["hits"], 10)
            r["score"] = score; r["data"] = json.loads(r["data"] or "{}"); out.append(r)
        out.sort(key=lambda r: -r["score"])
        out = out[:limit]
        for r in out:
            self._exec("UPDATE memory SET hits=hits+1 WHERE id=?", (r["id"],))
        return out

    def feedback(self, memory_id: int, delta: float):
        """Reinforce (+) or demote (-) a memory based on real outcomes. This is the self-learning signal."""
        self._exec("UPDATE memory SET utility=COALESCE(utility,0)+? WHERE id=?", (float(delta), int(memory_id)))

    def reindex(self) -> int:
        """Embed rows that have no vector for the current embedder (e.g. after switching to Gemini embeddings)."""
        n = 0
        for r in self._q("SELECT m.id,m.title,m.body,m.tags FROM memory m LEFT JOIN memory_vec v ON v.id=m.id AND v.emb=? WHERE v.id IS NULL", (self.embedder.name,)):
            try:
                self._exec("INSERT OR REPLACE INTO memory_vec VALUES(?,?,?)", (r["id"], self.embedder.name, vector.pack(self.embedder.embed(f"{r['title']}\n{r['body'][:3000]} {r['tags']}")))); n += 1
            except Exception:
                continue
        return n

    def add_usage(self, run_id, provider, model, inp, out):
        self._exec("INSERT INTO usage(run_id,ts,provider,model,input,output) VALUES(?,?,?,?,?,?)", (run_id, time.time(), provider, model, int(inp), int(out)))

    def usage_summary(self):
        return self._q("SELECT provider, model, COUNT(DISTINCT run_id) runs, SUM(input) input, SUM(output) output FROM usage GROUP BY provider, model")

    def record_failure(self, symptom, cause, fix, tags=()):
        body = f"SYMPTOM: {symptom}\nROOT CAUSE: {cause}\nVERIFIED FIX: {fix}"
        return self.remember("failure", symptom[:120], body, tags, {"symptom": symptom, "cause": cause, "fix": fix})

    def bump_skill(self, name, win: bool):
        self._exec("INSERT INTO skill_stats(name,uses,wins) VALUES(?,1,?) "
                   "ON CONFLICT(name) DO UPDATE SET uses=uses+1, wins=wins+?", (name, int(win), int(win)))

    def skill_stats(self):
        return {r["name"]: r for r in self._q("SELECT * FROM skill_stats")}

    def metrics(self):
        c = self._q("SELECT status, COUNT(*) n FROM runs GROUP BY status")
        m = self._q("SELECT kind, COUNT(*) n FROM memory GROUP BY kind")
        return {"runs": {r["status"]: r["n"] for r in c}, "memory": {r["kind"]: r["n"] for r in m}}
