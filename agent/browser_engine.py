"""Dedicated single-thread Playwright Chromium browser engine for Nix-Agent-2.

Runs ``playwright.sync_api`` strictly inside ONE persistent background worker
thread serviced via ``queue.Queue`` + ``concurrent.futures.Future`` so HTTP
handler threads on Windows never encounter greenlet/thread-affinity errors.
"""
from __future__ import annotations

import atexit
from collections import deque
from concurrent.futures import Future
from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable
from urllib.parse import quote
import uuid

ROOT = Path(__file__).resolve().parent.parent
DATA_BRAIN_DIR = ROOT / "data" / "brain"

DEFAULT_VIEWPORT = {"width": 1280, "height": 800}
_MAX_CONSOLE_LOGS = 100


def _sanitize_cid(cid: str) -> str:
    raw = str(cid or "default").strip()
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in raw)
    return cleaned.strip("._") or "default"


class _TabRecord:
    __slots__ = ("tab_id", "page", "loading", "console_logs", "viewport")

    def __init__(self, tab_id: str, page: Any, viewport: dict[str, int]) -> None:
        self.tab_id = tab_id
        self.page = page
        self.loading = False
        self.console_logs: deque[dict[str, Any]] = deque(maxlen=_MAX_CONSOLE_LOGS)
        self.viewport = dict(viewport)


class BrowserEngine:
    """Thread-safe Playwright Chromium controller backed by a single worker thread."""

    def __init__(self, headless: bool = True, viewport: dict[str, int] | None = None) -> None:
        self._headless = headless
        self._default_viewport = dict(viewport or DEFAULT_VIEWPORT)

        self._queue: queue.Queue[tuple[Callable[[], Any], Future[Any]] | None] = queue.Queue()
        self._worker_lock = threading.Lock()
        self._worker_thread: threading.Thread | None = None
        self._closed = False

        # State mutated ONLY on the worker thread:
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._tabs: dict[str, _TabRecord] = {}
        self._tab_order: list[str] = []
        self._active_tab_id: str | None = None
        self._available: bool | None = None
        self._init_error: str = ""

        # Shared UI flags
        self._agent_active: bool = False
        self._takeover: bool = False

    # ------------------------------------------------------------------
    # Worker thread lifecycle & dispatch
    # ------------------------------------------------------------------
    def _ensure_worker(self) -> None:
        with self._worker_lock:
            if self._closed:
                raise RuntimeError("BrowserEngine has been shut down")
            if self._worker_thread is None or not self._worker_thread.is_alive():
                self._worker_thread = threading.Thread(
                    target=self._worker_loop,
                    name="nix-browser-engine",
                    daemon=True,
                )
                self._worker_thread.start()

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._shutdown_browser_on_worker()
                break
            fn, fut = item
            if fut.cancelled():
                continue
            try:
                res = fn()
                if not fut.done():
                    fut.set_result(res)
            except Exception as exc:
                if not fut.done():
                    fut.set_exception(exc)

    def _run_on_worker(self, fn: Callable[[], Any], timeout: float = 45.0) -> Any:
        if threading.current_thread() is self._worker_thread:
            return fn()
        self._ensure_worker()
        fut: Future[Any] = Future()
        self._queue.put((fn, fut))
        return fut.result(timeout=timeout)

    def _shutdown_browser_on_worker(self) -> None:
        for rec in list(self._tabs.values()):
            try:
                rec.page.close()
            except Exception:
                pass
        self._tabs.clear()
        self._tab_order.clear()
        self._active_tab_id = None
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def close(self) -> None:
        with self._worker_lock:
            if self._closed:
                return
            self._closed = True
            t = self._worker_thread
        if t is not None and t.is_alive():
            self._queue.put(None)
            t.join(timeout=5.0)

    # ------------------------------------------------------------------
    # Lazy Playwright / Chromium initialization (worker thread only)
    # ------------------------------------------------------------------
    def _ensure_browser_on_worker(self) -> bool:
        if self._browser is not None and self._context is not None:
            return True
        if self._available is False:
            return False
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            self._available = False
            self._init_error = f"Playwright import failed: {exc}"
            return False

        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                headless=self._headless,
                args=[
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ],
            )
            self._context = self._browser.new_context(
                viewport=dict(self._default_viewport),
                device_scale_factor=1,
            )
            self._available = True
            self._init_error = ""
            return True
        except Exception as exc:
            self._available = False
            self._init_error = f"Chromium launch failed: {exc}"
            self._shutdown_browser_on_worker()
            return False

    def _attach_page_listeners(self, rec: _TabRecord) -> None:
        page = rec.page

        def _on_console(msg: Any) -> None:
            try:
                rec.console_logs.append(
                    {
                        "type": getattr(msg, "type", "log"),
                        "text": getattr(msg, "text", str(msg)),
                        "ts": time.time(),
                    }
                )
            except Exception:
                pass

        def _on_pageerror(err: Any) -> None:
            try:
                rec.console_logs.append(
                    {
                        "type": "pageerror",
                        "text": str(err),
                        "ts": time.time(),
                    }
                )
            except Exception:
                pass

        def _on_load(_p: Any = None) -> None:
            rec.loading = False

        try:
            page.on("console", _on_console)
            page.on("pageerror", _on_pageerror)
            page.on("load", _on_load)
            page.on("domcontentloaded", _on_load)
        except Exception:
            pass

    def _resolve_tab_on_worker(
        self,
        tab_id: str | None = None,
        *,
        create_if_missing: bool = False,
    ) -> _TabRecord | None:
        if tab_id and tab_id in self._tabs:
            return self._tabs[tab_id]
        if self._active_tab_id and self._active_tab_id in self._tabs:
            return self._tabs[self._active_tab_id]
        if self._tab_order:
            first_id = self._tab_order[0]
            self._active_tab_id = first_id
            return self._tabs.get(first_id)
        if create_if_missing:
            return self._create_tab_on_worker("about:blank")
        return None

    def _create_tab_on_worker(self, url: str = "about:blank") -> _TabRecord | None:
        if not self._ensure_browser_on_worker():
            return None
        page = self._context.new_page()
        page.set_viewport_size(dict(self._default_viewport))
        tid = f"tab_{uuid.uuid4().hex[:8]}"
        rec = _TabRecord(tid, page, self._default_viewport)
        self._attach_page_listeners(rec)
        self._tabs[tid] = rec
        self._tab_order.append(tid)
        self._active_tab_id = tid
        if url and url != "about:blank":
            self._navigate_record_on_worker(rec, url)
        return rec

    def _normalize_url(self, url: str) -> str:
        u = str(url or "").strip()
        if not u:
            return "about:blank"
        if "://" not in u and not u.startswith(("about:", "data:", "javascript:", "file:")):
            u = "https://" + u
        return u

    def _navigate_record_on_worker(self, rec: _TabRecord, url: str) -> dict[str, Any]:
        target = self._normalize_url(url)
        rec.loading = True
        err = ""
        try:
            rec.page.goto(target, wait_until="domcontentloaded", timeout=25000)
        except Exception as exc:
            err = str(exc)
        finally:
            rec.loading = False
        return {
            "ok": not bool(err),
            "error": err,
            "tab_id": rec.tab_id,
            "url": self._safe_url(rec.page),
            "title": self._safe_title(rec.page),
        }

    @staticmethod
    def _safe_url(page: Any) -> str:
        try:
            return str(page.url or "about:blank")
        except Exception:
            return "about:blank"

    @staticmethod
    def _safe_title(page: Any) -> str:
        try:
            return str(page.title() or "")
        except Exception:
            return ""

    def _serialize_tabs_on_worker(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tid in list(self._tab_order):
            rec = self._tabs.get(tid)
            if rec is None:
                continue
            out.append(
                {
                    "id": tid,
                    "url": self._safe_url(rec.page),
                    "title": self._safe_title(rec.page),
                    "active": tid == self._active_tab_id,
                    "loading": rec.loading,
                    "viewport": dict(rec.viewport),
                }
            )
        return out

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_agent_active(self, active: bool) -> None:
        self._agent_active = bool(active)

    def set_takeover(self, takeover: bool) -> None:
        self._takeover = bool(takeover)

    def list_tabs(self) -> list[dict[str, Any]]:
        try:
            return self._run_on_worker(self._serialize_tabs_on_worker)
        except Exception:
            return []

    def create_tab(self, url: str = "about:blank") -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            rec = self._create_tab_on_worker(url)
            if rec is None:
                return {
                    "ok": False,
                    "available": False,
                    "error": self._init_error or "Browser unavailable",
                    "tabs": [],
                }
            return {
                "ok": True,
                "available": True,
                "tab_id": rec.tab_id,
                "active_tab_id": self._active_tab_id,
                "url": self._safe_url(rec.page),
                "title": self._safe_title(rec.page),
                "tabs": self._serialize_tabs_on_worker(),
            }

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc), "tabs": []}

    def close_tab(self, tab_id: str) -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            rec = self._tabs.pop(tab_id, None)
            if tab_id in self._tab_order:
                self._tab_order.remove(tab_id)
            if rec is None:
                return {
                    "ok": False,
                    "error": f"Tab not found: {tab_id}",
                    "active_tab_id": self._active_tab_id,
                    "tabs": self._serialize_tabs_on_worker(),
                }
            try:
                rec.page.close()
            except Exception:
                pass
            if self._active_tab_id == tab_id:
                self._active_tab_id = self._tab_order[-1] if self._tab_order else None
            return {
                "ok": True,
                "closed_tab_id": tab_id,
                "active_tab_id": self._active_tab_id,
                "tabs": self._serialize_tabs_on_worker(),
            }

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def switch_tab(self, tab_id: str) -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            rec = self._tabs.get(tab_id)
            if rec is None:
                return {"ok": False, "error": f"Tab not found: {tab_id}"}
            self._active_tab_id = tab_id
            try:
                rec.page.bring_to_front()
            except Exception:
                pass
            return {
                "ok": True,
                "active_tab_id": tab_id,
                "url": self._safe_url(rec.page),
                "title": self._safe_title(rec.page),
                "tabs": self._serialize_tabs_on_worker(),
            }

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def navigate(self, url: str, tab_id: str | None = None) -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            if not self._ensure_browser_on_worker():
                return {
                    "ok": False,
                    "available": False,
                    "error": self._init_error or "Browser unavailable",
                }
            rec = self._resolve_tab_on_worker(tab_id, create_if_missing=True)
            if rec is None:
                return {
                    "ok": False,
                    "available": False,
                    "error": self._init_error or "Could not create browser tab",
                }
            res = self._navigate_record_on_worker(rec, url)
            res["available"] = True
            res["active_tab_id"] = self._active_tab_id
            res["tabs"] = self._serialize_tabs_on_worker()
            return res

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def action(
        self,
        kind: str,
        params: dict[str, Any] | None = None,
        tab_id: str | None = None,
    ) -> dict[str, Any]:
        p = dict(params or {})
        act = str(kind or "").strip().lower()

        if act == "takeover":
            self._takeover = bool(p.get("enabled", p.get("takeover", True)))
            return {"ok": True, "takeover": self._takeover}
        if act == "agent_active":
            self._agent_active = bool(p.get("active", True))
            return {"ok": True, "agent_active": self._agent_active}

        def _op() -> dict[str, Any]:
            if not self._ensure_browser_on_worker():
                return {
                    "ok": False,
                    "available": False,
                    "error": self._init_error or "Browser unavailable",
                }
            rec = self._resolve_tab_on_worker(tab_id, create_if_missing=True)
            if rec is None:
                return {"ok": False, "available": False, "error": "No active tab"}
            page = rec.page

            try:
                if act == "click":
                    x = float(p.get("x", 0))
                    y = float(p.get("y", 0))
                    button = str(p.get("button", "left"))
                    page.mouse.click(x, y, button=button)
                elif act == "dblclick":
                    x = float(p.get("x", 0))
                    y = float(p.get("y", 0))
                    page.mouse.dblclick(x, y)
                elif act == "type":
                    text = str(p.get("text", ""))
                    page.keyboard.type(text)
                elif act == "press":
                    key = str(p.get("key", "Enter"))
                    page.keyboard.press(key)
                elif act == "scroll":
                    dx = float(p.get("dx", 0))
                    dy = float(p.get("dy", 0))
                    page.mouse.wheel(dx, dy)
                elif act == "back":
                    page.go_back(wait_until="domcontentloaded", timeout=15000)
                elif act == "forward":
                    page.go_forward(wait_until="domcontentloaded", timeout=15000)
                elif act == "reload":
                    page.reload(wait_until="domcontentloaded", timeout=20000)
                elif act == "viewport":
                    width = max(320, int(p.get("width", self._default_viewport["width"])))
                    height = max(240, int(p.get("height", self._default_viewport["height"])))
                    page.set_viewport_size({"width": width, "height": height})
                    rec.viewport = {"width": width, "height": height}
                else:
                    return {"ok": False, "error": f"Unsupported browser action: {kind}"}
            except Exception as exc:
                return {
                    "ok": False,
                    "available": True,
                    "action": act,
                    "tab_id": rec.tab_id,
                    "error": str(exc),
                }

            return {
                "ok": True,
                "available": True,
                "action": act,
                "tab_id": rec.tab_id,
                "url": self._safe_url(page),
                "title": self._safe_title(page),
                "viewport": dict(rec.viewport),
            }

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def get_state(self, tab_id: str | None = None) -> dict[str, Any]:
        def _op() -> dict[str, Any]:
            rec = self._resolve_tab_on_worker(tab_id, create_if_missing=False)
            tabs = self._serialize_tabs_on_worker()
            avail = self._available if self._available is not None else True
            if rec is None:
                return {
                    "ok": True,
                    "available": bool(avail),
                    "active_tab_id": self._active_tab_id,
                    "tabs": tabs,
                    "url": "about:blank",
                    "title": "",
                    "loading": False,
                    "viewport": dict(self._default_viewport),
                    "console_logs": [],
                    "agent_active": self._agent_active,
                    "takeover": self._takeover,
                    **({"error": self._init_error} if self._init_error else {}),
                }
            return {
                "ok": True,
                "available": bool(avail),
                "active_tab_id": self._active_tab_id,
                "tabs": tabs,
                "url": self._safe_url(rec.page),
                "title": self._safe_title(rec.page),
                "loading": rec.loading,
                "viewport": dict(rec.viewport),
                "console_logs": list(rec.console_logs),
                "agent_active": self._agent_active,
                "takeover": self._takeover,
            }

        try:
            return self._run_on_worker(_op)
        except Exception as exc:
            return {
                "ok": False,
                "available": False,
                "active_tab_id": None,
                "tabs": [],
                "url": "about:blank",
                "title": "",
                "loading": False,
                "viewport": dict(self._default_viewport),
                "console_logs": [],
                "agent_active": self._agent_active,
                "takeover": self._takeover,
                "error": str(exc),
            }

    def get_frame_jpeg(self, tab_id: str | None = None, quality: int = 72) -> bytes:
        q = max(10, min(100, int(quality)))

        def _op() -> bytes:
            if not self._ensure_browser_on_worker():
                return b""
            rec = self._resolve_tab_on_worker(tab_id, create_if_missing=True)
            if rec is None:
                return b""
            try:
                return bytes(rec.page.screenshot(type="jpeg", quality=q, full_page=False))
            except Exception:
                return b""

        try:
            return self._run_on_worker(_op, timeout=20.0)
        except Exception:
            return b""

    def capture_to_artifact(self, cid: str = "default", tab_id: str | None = None) -> dict[str, Any]:
        safe_cid = _sanitize_cid(cid)
        out_dir = DATA_BRAIN_DIR / safe_cid
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S") + f"_{int((time.time() % 1) * 1000):03d}"
        out_path = out_dir / f"browser_capture_{ts}.png"

        def _op() -> dict[str, Any]:
            if not self._ensure_browser_on_worker():
                return {
                    "ok": False,
                    "available": False,
                    "error": self._init_error or "Browser unavailable",
                }
            rec = self._resolve_tab_on_worker(tab_id, create_if_missing=True)
            if rec is None:
                return {"ok": False, "error": "No active browser tab"}
            try:
                rec.page.screenshot(path=str(out_path), type="png", full_page=False)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            path_str = str(out_path)
            return {
                "ok": True,
                "path": path_str,
                "url": f"/api/artifact/file?path={quote(path_str, safe='')}",
                "tab_id": rec.tab_id,
                "page_url": self._safe_url(rec.page),
                "title": self._safe_title(rec.page),
            }

        try:
            return self._run_on_worker(_op, timeout=25.0)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


_ENGINE_LOCK = threading.Lock()
_ENGINE_INSTANCE: BrowserEngine | None = None


def get_browser_engine() -> BrowserEngine:
    """Return the process-wide singleton ``BrowserEngine``."""
    global _ENGINE_INSTANCE
    with _ENGINE_LOCK:
        if _ENGINE_INSTANCE is None:
            _ENGINE_INSTANCE = BrowserEngine()
            atexit.register(_ENGINE_INSTANCE.close)
        return _ENGINE_INSTANCE
