"""Orion-native swarm runner that fans work out across every free Nous model.

Strategies
----------
distribute  Each task goes to a different free model (round-robin) with automatic failover.
race        The same prompt goes to N free models in parallel; the first good answer wins.
ensemble    The same prompt goes to N free models; a synthesizer model merges the answers.

Failing models are put on a cooldown so the swarm quickly routes around rate limits and outages.
The set of models is re-read from the catalog on every run, so newly released free models are
picked up automatically.
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from .nous_free_models import NousModelCatalog
from .nous_portal_oauth import (
    NousHTTPError,
    NousPortalAuth,
    error_message,
    http_json,
)


class NousChatClient:
    """Minimal OpenAI-compatible chat client for the Nous inference API."""

    def __init__(self, auth: NousPortalAuth, timeout: float = 120.0) -> None:
        self.auth = auth
        self.timeout = timeout

    def chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"model": model, "messages": messages}
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        if temperature is not None:
            payload["temperature"] = float(temperature)
        for attempt in (1, 2):
            key = self.auth.get_api_key()
            status, body = http_json(
                "POST",
                f"{self.auth.inference_url}/chat/completions",
                json_body=payload,
                headers={"Authorization": f"Bearer {key}"},
                timeout=self.timeout,
            )
            if status == 401 and attempt == 1:
                self.auth.invalidate_agent_key()
                continue
            if status >= 400:
                raise NousHTTPError(status, error_message(body), body)
            try:
                text = body["choices"][0]["message"].get("content") or ""
            except (KeyError, IndexError, TypeError, AttributeError):
                raise NousHTTPError(status, "malformed chat completion response", body)
            return {"text": text, "usage": body.get("usage", {}) if isinstance(body, dict) else {}}
        raise NousHTTPError(401, "unauthorized")


@dataclass
class SwarmTask:
    id: str
    prompt: str
    system: Optional[str] = None
    max_tokens: Optional[int] = None


@dataclass
class SwarmResult:
    task_id: str
    model: str
    ok: bool
    text: str = ""
    error: str = ""
    latency_s: float = 0.0
    attempts: int = 1


@dataclass
class SwarmReport:
    strategy: str
    ok: bool
    final_text: str = ""
    results: List[SwarmResult] = field(default_factory=list)
    models_available: List[str] = field(default_factory=list)
    elapsed_s: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


Work = Union[str, SwarmTask, Sequence[Union[str, SwarmTask]]]


class NousSwarm:
    """Parallel multi-model executor over all free Nous models."""

    def __init__(
        self,
        workspace: str | Path = ".",
        auth: Optional[NousPortalAuth] = None,
        catalog: Optional[NousModelCatalog] = None,
        client: Optional[NousChatClient] = None,
        max_workers: int = 4,
        max_attempts: int = 3,
        cooldown_s: float = 120.0,
        persist: bool = True,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.auth = auth or NousPortalAuth(self.workspace)
        self.catalog = catalog or NousModelCatalog(self.auth)
        self.client = client or NousChatClient(self.auth)
        self.max_workers = max(1, int(max_workers))
        self.max_attempts = max(1, int(max_attempts))
        self.cooldown_s = float(cooldown_s)
        self.persist = persist
        self._cooldown: Dict[str, float] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ models
    def _eligible(self) -> List[str]:
        ids = [m["id"] for m in self.catalog.get_free_models()]
        now = time.monotonic()
        with self._lock:
            ready = [i for i in ids if self._cooldown.get(i, 0.0) <= now]
        pool = ready or ids  # if everything is cooling down, retry them all
        return sorted(pool, key=lambda i: (0 if "hermes" in i.lower() else 1, i))

    def _mark_bad(self, model: str) -> None:
        with self._lock:
            self._cooldown[model] = time.monotonic() + self.cooldown_s

    # -------------------------------------------------------------------- core
    @staticmethod
    def _coerce(work: Work) -> List[SwarmTask]:
        items: List[Any] = [work] if isinstance(work, (str, SwarmTask)) else list(work)
        tasks: List[SwarmTask] = []
        for i, item in enumerate(items):
            if isinstance(item, SwarmTask):
                tasks.append(item)
            else:
                tasks.append(SwarmTask(id=f"t{i + 1}", prompt=str(item)))
        return tasks

    def _call(self, task: SwarmTask, order: List[str]) -> SwarmResult:
        started = time.monotonic()
        errors: List[str] = []
        attempts = 0
        messages: List[Dict[str, str]] = []
        if task.system:
            messages.append({"role": "system", "content": task.system})
        messages.append({"role": "user", "content": task.prompt})
        for model in order[: self.max_attempts]:
            attempts += 1
            try:
                out = self.client.chat(model, messages, max_tokens=task.max_tokens)
                text = str(out.get("text", ""))
                if not text.strip():
                    raise NousHTTPError(0, "empty completion")
                return SwarmResult(task.id, model, True, text, "", time.monotonic() - started, attempts)
            except Exception as exc:
                self._mark_bad(model)
                errors.append(f"{model}: {exc}")
        return SwarmResult(
            task.id,
            order[0] if order else "",
            False,
            "",
            "; ".join(errors) or "no free models available",
            time.monotonic() - started,
            attempts,
        )

    # -------------------------------------------------------------- strategies
    def _distribute(self, tasks: List[SwarmTask], models: List[str]) -> SwarmReport:
        if not models:
            results = [SwarmResult(t.id, "", False, error="no free models available") for t in tasks]
            return SwarmReport("distribute", False, results=results)
        workers = min(self.max_workers, len(tasks)) or 1
        results: List[Optional[SwarmResult]] = [None] * len(tasks)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {}
            for idx, task in enumerate(tasks):
                shift = idx % len(models)
                order = models[shift:] + models[:shift]
                futs[pool.submit(self._call, task, order)] = idx
            for fut in as_completed(futs):
                results[futs[fut]] = fut.result()
        done = [r for r in results if r is not None]
        joined = "\n\n".join(f"[{r.task_id} via {r.model}]\n{r.text}" for r in done if r.ok)
        return SwarmReport("distribute", all(r.ok for r in done), joined, done)

    def _race(self, task: SwarmTask, models: List[str], n: int) -> SwarmReport:
        chosen = models[: max(1, n)]
        if not chosen:
            return SwarmReport("race", False, results=[SwarmResult(task.id, "", False, error="no free models available")])
        pool = ThreadPoolExecutor(max_workers=min(self.max_workers, len(chosen)) if len(chosen) > self.max_workers else len(chosen))
        futs = [pool.submit(self._call, task, [m]) for m in chosen]
        results: List[SwarmResult] = []
        winner: Optional[SwarmResult] = None
        try:
            for fut in as_completed(futs):
                res = fut.result()
                results.append(res)
                if res.ok:
                    winner = res
                    break
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return SwarmReport("race", winner is not None, winner.text if winner else "", results)

    def _ensemble(self, task: SwarmTask, models: List[str], n: int) -> SwarmReport:
        chosen = models[: max(1, n)]
        if not chosen:
            return SwarmReport("ensemble", False, results=[SwarmResult(task.id, "", False, error="no free models available")])
        results: List[SwarmResult] = []
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(chosen))) as pool:
            for res in pool.map(lambda m: self._call(task, [m]), chosen):
                results.append(res)
        good = [r for r in results if r.ok]
        if not good:
            return SwarmReport("ensemble", False, results=results)
        if len(good) == 1:
            return SwarmReport("ensemble", True, good[0].text, results)
        candidates = "\n\n".join(f"--- Candidate {i + 1} ({r.model}) ---\n{r.text}" for i, r in enumerate(good))
        synth = SwarmTask(
            id=f"{task.id}-synth",
            system="You merge several candidate answers into one best, accurate, concise answer.",
            prompt=f"Question:\n{task.prompt}\n\n{candidates}\n\nWrite the single best final answer.",
            max_tokens=task.max_tokens,
        )
        synth_res = self._call(synth, self._eligible() or chosen)
        results.append(synth_res)
        final = synth_res.text if synth_res.ok else good[0].text
        return SwarmReport("ensemble", True, final, results)

    # --------------------------------------------------------------------- API
    def run(
        self,
        work: Work,
        strategy: str = "distribute",
        n: int = 3,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
    ) -> SwarmReport:
        """Execute a swarm run. The free-model list is re-read from the catalog every time."""
        started = time.monotonic()
        tasks = self._coerce(work)
        if not tasks:
            return SwarmReport(strategy, False, final_text="", results=[])
        for t in tasks:
            if system and not t.system:
                t.system = system
            if max_tokens and not t.max_tokens:
                t.max_tokens = max_tokens
        models = self._eligible()
        strat = strategy.lower().strip()
        if strat == "distribute":
            report = self._distribute(tasks, models)
        elif strat == "race":
            report = self._race(tasks[0], models, n)
        elif strat == "ensemble":
            report = self._ensemble(tasks[0], models, n)
        else:
            raise ValueError(f"Unknown swarm strategy: {strategy!r} (use distribute, race, ensemble)")
        report.models_available = models
        report.elapsed_s = time.monotonic() - started
        if self.persist:
            self._persist(report)
        return report

    def _persist(self, report: SwarmReport) -> None:
        try:
            out_dir = self.auth.store_dir / "swarm_runs"
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"swarm_{int(time.time() * 1000)}.json"
            path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        except Exception:
            pass