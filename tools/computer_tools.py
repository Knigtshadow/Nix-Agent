"""Agent tools for full Claude-app-style live desktop Computer Use.

Provides 14 coordinated perception + action tools:
  - computer_screenshot (full desktop or zoomed crop region, returns inline vision PNG)
  - computer_click (left/right/middle, single/double/triple, optional auto-screenshot)
  - computer_double_click
  - computer_move
  - computer_drag (smooth press-move-release drag-and-drop)
  - computer_type
  - computer_press
  - computer_hotkey
  - computer_scroll
  - computer_wait (pause for UI load + optional fresh screenshot)
  - computer_cursor_position
  - computer_list_windows
  - computer_focus_window
  - computer_launch_app

Every call enforces the user's Security Center desktop-control policy first
(off by default; never self-enabled by the agent) and respects the top-left
(0, 0) human-takeover corner failsafe.
"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any, Callable

COMPUTER_TOOL_NAMES = {
    "computer_screenshot",
    "computer_move",
    "computer_click",
    "computer_double_click",
    "computer_drag",
    "computer_type",
    "computer_press",
    "computer_hotkey",
    "computer_scroll",
    "computer_wait",
    "computer_cursor_position",
    "computer_list_windows",
    "computer_focus_window",
    "computer_launch_app",
    "computer_ui_tree",
    "computer_click_element",
    "computer_clipboard",
}

MAX_TYPE_CHARS = 2000
MAX_HOTKEY_KEYS = 4
MAX_SCROLL = 20
MAX_WAIT_SECONDS = 10.0

_DENIED = (
    "Desktop control is off. Turn on Computer Use in the top bar or Security Center "
    "and ask again. Orion will not change this setting itself."
)
_FAILSAFE_MSG = (
    "Paused: the mouse was moved to the top-left emergency corner (0,0). "
    "Human takeover detected — stopping desktop actions."
)


def _int(args: dict, key: str) -> int | None:
    v = args.get(key)
    if v is None or v == "":
        return None
    return int(v)


def _map_xy(actuator: Any, x: int | None, y: int | None) -> tuple[int | None, int | None]:
    if x is None or y is None:
        return x, y
    if hasattr(actuator, "to_real_coords"):
        return actuator.to_real_coords(x, y)
    return x, y


def _capture_payload(
    actuator: Any,
    shots_dir: Path,
    *,
    region: tuple[int, int, int, int] | None = None,
    crosshair: tuple[int, int] | None = None,
    note: str = "",
) -> dict[str, Any]:
    shots_dir.mkdir(parents=True, exist_ok=True)
    path = shots_dir / f"screen-{int(time.time() * 1000)}.png"
    try:
        png = actuator.screenshot(path, region=region, scaled=(region is None), crosshair=crosshair)
    except TypeError:
        png = actuator.screenshot(path)
    if not png:
        return {"ok": False, "error": "Screenshot failed: no screen capture backend is available."}
    if hasattr(actuator, "scaled_dimensions"):
        vw, vh, sx, sy = actuator.scaled_dimensions()
        sz = actuator.screen_size()
        screen_meta = {"width": vw, "height": vh, "real_width": sz.width, "real_height": sz.height, "scale": round(sx, 3)}
    else:
        sz = actuator.screen_size()
        screen_meta = {"width": sz.width, "height": sz.height}
    payload: dict[str, Any] = {
        "ok": True,
        "file": str(path),
        "bytes": len(png),
        "screen": screen_meta,
    }
    if region is not None:
        payload["region"] = {"x": region[0], "y": region[1], "width": region[2], "height": region[3]}
    if note:
        payload["action"] = note
    return payload


def extract_image_block(result_text: str) -> dict[str, str] | None:
    """If a computer_tools JSON result contains a valid PNG `file`, return an MCP image block."""
    if not result_text or not result_text.lstrip().startswith("{"):
        return None
    try:
        data = json.loads(result_text)
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("ok") or not data.get("file"):
        return None
    p = Path(str(data["file"]))
    if not p.is_file():
        return None
    try:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return {"type": "image", "data": b64, "mimeType": "image/png"}
    except Exception:
        return None


def run(
    name: str,
    args: dict,
    *,
    allowed: Callable[[], bool],
    actuator: Any,
    shots_dir: Path,
    audit: Callable[..., Any] | None = None,
) -> str:
    """Run one computer-use tool and return JSON/text result for the model."""
    args = args or {}
    if name not in COMPUTER_TOOL_NAMES:
        return f"Unknown computer tool: {name}"
    if not allowed():
        if audit:
            audit("desktop_control_blocked", tool=name, decision="deny", rule_id="desktop_gate")
        return _DENIED
    if not actuator.available:
        return "Desktop control is not available on this machine (no input backend)."
    if name != "computer_screenshot" and hasattr(actuator, "is_corner_failsafe_tripped"):
        try:
            if actuator.is_corner_failsafe_tripped():
                if audit:
                    audit("desktop_failsafe_triggered", tool=name, decision="deny", rule_id="corner_failsafe")
                return _FAILSAFE_MSG
        except Exception:
            pass

    try:
        if name == "computer_screenshot":
            rx = _int(args, "x")
            ry = _int(args, "y")
            rw = _int(args, "width")
            rh = _int(args, "height")
            region = None
            if rx is not None and ry is not None and rw and rh:
                real_x, real_y = _map_xy(actuator, rx, ry)
                real_x2, real_y2 = _map_xy(actuator, rx + rw, ry + rh)
                if real_x is not None and real_y is not None and real_x2 is not None and real_y2 is not None:
                    region = (real_x, real_y, max(16, real_x2 - real_x), max(16, real_y2 - real_y))
            return json.dumps(_capture_payload(actuator, shots_dir, region=region))

        if name == "computer_cursor_position":
            rx, ry = actuator.cursor_position() if hasattr(actuator, "cursor_position") else (0, 0)
            vx, vy = actuator.to_view_coords(rx, ry) if hasattr(actuator, "to_view_coords") else (rx, ry)
            return json.dumps({"ok": True, "x": vx, "y": vy, "real_x": rx, "real_y": ry})

        if name == "computer_list_windows":
            wins = actuator.list_windows(limit=int(args.get("limit") or 25)) if hasattr(actuator, "list_windows") else []
            return json.dumps({"ok": True, "windows": wins})

        if name == "computer_focus_window":
            title = str(args.get("title") or "").strip()
            if not title:
                return "computer_focus_window needs title."
            res = actuator.focus_window(title) if hasattr(actuator, "focus_window") else {"ok": False, "error": "unsupported"}
            return json.dumps(res)

        if name == "computer_launch_app":
            app = str(args.get("app") or "").strip()
            if not app:
                return "computer_launch_app needs app."
            res = actuator.launch_app(app) if hasattr(actuator, "launch_app") else {"ok": False, "error": "unsupported"}
            return json.dumps(res)

        if name == "computer_ui_tree":
            query = str(args.get("query") or "").strip()
            limit = int(args.get("limit") or 40)
            elems = actuator.get_ui_elements(max_elements=limit, query=query) if hasattr(actuator, "get_ui_elements") else []
            return json.dumps({"ok": True, "count": len(elems), "elements": elems})

        if name == "computer_click_element":
            target = str(args.get("name") or "").strip()
            if not target:
                return "computer_click_element needs name."
            ctype = str(args.get("control_type") or "").strip().lower()
            elems = actuator.get_ui_elements(max_elements=60, query=target) if hasattr(actuator, "get_ui_elements") else []
            if ctype:
                elems = [e for e in elems if ctype in str(e.get("type") or "").lower()] or elems
            if not elems:
                return json.dumps({"ok": False, "error": f"No visible UI element matching '{target}' in the active window."})
            # Prefer exact case-insensitive name match, else first substring match
            hit = next((e for e in elems if str(e.get("name") or "").lower() == target.lower()), elems[0])
            vx, vy = int(hit["x"]), int(hit["y"])
            rx, ry = _map_xy(actuator, vx, vy)
            clicks = max(1, min(2, int(args.get("clicks") or 1)))
            try:
                actuator.click(x=rx, y=ry, button="left", clicks=clicks)
            except TypeError:
                actuator.click(x=rx, y=ry, button="left")
            note = f"Clicked UI element '{hit['name']}' ({hit['type']}) at {vx},{vy}."
            if args.get("screenshot"):
                time.sleep(0.25)
                return json.dumps(_capture_payload(actuator, shots_dir, crosshair=(vx, vy), note=note))
            return json.dumps({"ok": True, "clicked": hit, "note": note})

        if name == "computer_clipboard":
            action = str(args.get("action") or "read").strip().lower()
            if action == "read":
                val = actuator.clipboard_read() if hasattr(actuator, "clipboard_read") else ""
                return json.dumps({"ok": True, "text": val[:4000], "chars": len(val)})
            if action in ("write", "paste"):
                text = str(args.get("text") or "")
                if not text:
                    return f"computer_clipboard ({action}) needs text."
                if len(text) > MAX_TYPE_CHARS * 4:
                    return f"text is too long (max {MAX_TYPE_CHARS * 4} characters)."
                ok = actuator.clipboard_write(text) if hasattr(actuator, "clipboard_write") else False
                if not ok:
                    return "computer_clipboard failed to write to clipboard."
                if action == "paste":
                    time.sleep(0.05)
                    actuator.hotkey("Control", "v")
                    note = f"Pasted {len(text)} characters via clipboard."
                    if args.get("screenshot"):
                        time.sleep(0.25)
                        return json.dumps(_capture_payload(actuator, shots_dir, note=note))
                    return note
                return f"Copied {len(text)} characters to clipboard."
            return "action must be read, write, or paste."

        if name == "computer_wait":
            secs = max(0.1, min(MAX_WAIT_SECONDS, float(args.get("seconds") or 1.0)))
            time.sleep(secs)
            if args.get("screenshot"):
                return json.dumps(_capture_payload(actuator, shots_dir, note=f"Waited {secs:.1f}s."))
            return f"Waited {secs:.1f}s."

        if name == "computer_move":
            x, y = _int(args, "x"), _int(args, "y")
            if x is None or y is None:
                return "computer_move needs x and y."
            rx, ry = _map_xy(actuator, x, y)
            actuator.move_to(rx, ry, duration=float(args.get("duration") or 0.15))
            return f"Moved pointer to {x},{y}."

        if name in ("computer_click", "computer_double_click"):
            x, y = _int(args, "x"), _int(args, "y")
            button = str(args.get("button") or "left")
            if button not in ("left", "right", "middle"):
                return "button must be left, right, or middle."
            clicks = 2 if name == "computer_double_click" else max(1, min(3, int(args.get("clicks") or 1)))
            rx, ry = _map_xy(actuator, x, y)
            try:
                actuator.click(x=rx, y=ry, button=button, clicks=clicks)
            except TypeError:
                actuator.click(x=rx, y=ry, button=button)
            note = (
                f"{'Double-clicked' if clicks == 2 else 'Triple-clicked' if clicks == 3 else 'Clicked'} "
                f"{button}" + (f" at {x},{y}." if x is not None else ".")
            )
            if args.get("screenshot"):
                time.sleep(0.25)
                cross = (x, y) if (x is not None and y is not None) else None
                return json.dumps(_capture_payload(actuator, shots_dir, crosshair=cross, note=note))
            return note

        if name == "computer_drag":
            fx, fy = _int(args, "from_x"), _int(args, "from_y")
            tx, ty = _int(args, "x"), _int(args, "y")
            if tx is None or ty is None:
                return "computer_drag needs x and y."
            rfx, rfy = _map_xy(actuator, fx, fy)
            rtx, rty = _map_xy(actuator, tx, ty)
            actuator.drag_to(rtx, rty, from_x=rfx, from_y=rfy, duration=float(args.get("duration") or 0.3))
            note = f"Dragged from {fx},{fy} to {tx},{ty}." if fx is not None else f"Dragged to {tx},{ty}."
            if args.get("screenshot"):
                time.sleep(0.2)
                return json.dumps(_capture_payload(actuator, shots_dir, crosshair=(tx, ty), note=note))
            return note

        if name == "computer_type":
            text = str(args.get("text") or "")
            if not text:
                return "computer_type needs text."
            if len(text) > MAX_TYPE_CHARS:
                return f"text is too long (max {MAX_TYPE_CHARS} characters)."
            actuator.typewrite(text, interval=float(args.get("interval") or 0.01))
            note = f"Typed {len(text)} characters."
            if args.get("screenshot"):
                time.sleep(0.2)
                return json.dumps(_capture_payload(actuator, shots_dir, note=note))
            return note

        if name == "computer_press":
            key = str(args.get("key") or "")
            if not key:
                return "computer_press needs key."
            actuator.press(key)
            note = f"Pressed {key}."
            if args.get("screenshot"):
                time.sleep(0.2)
                return json.dumps(_capture_payload(actuator, shots_dir, note=note))
            return note

        if name == "computer_hotkey":
            keys = [str(k) for k in (args.get("keys") or [])][:MAX_HOTKEY_KEYS]
            if len(keys) < 2:
                return "computer_hotkey needs at least two keys, for example Control and c."
            actuator.hotkey(*keys)
            note = f"Sent hotkey {'+'.join(keys)}."
            if args.get("screenshot"):
                time.sleep(0.25)
                return json.dumps(_capture_payload(actuator, shots_dir, note=note))
            return note

        if name == "computer_scroll":
            clicks = max(-MAX_SCROLL, min(MAX_SCROLL, int(args.get("clicks") or 0)))
            rx, ry = _map_xy(actuator, _int(args, "x"), _int(args, "y"))
            actuator.scroll(clicks, x=rx, y=ry)
            note = f"Scrolled {clicks}."
            if args.get("screenshot"):
                time.sleep(0.2)
                return json.dumps(_capture_payload(actuator, shots_dir, note=note))
            return note

    except Exception as e:  # keep the agent loop alive; report the failure
        return f"{name} failed: {type(e).__name__}: {e}"
    return f"Unhandled computer tool: {name}"


def schemas() -> list[dict]:
    """OpenAI-style tool schemas for both Claude SDK and native agent loops."""
    def fn(name: str, desc: str, props: dict, req: list[str]) -> dict:
        return {"type": "function", "function": {"name": name, "description": desc,
                "parameters": {"type": "object", "properties": props, "required": req}}}

    xy = {"x": {"type": "integer"}, "y": {"type": "integer"}}
    shot_opt = {"screenshot": {"type": "boolean", "description": "If true, immediately capture and return an updated screenshot after the action."}}
    return [
        fn(
            "computer_screenshot",
            "Capture the desktop (or an optional zoomed crop region x,y,width,height) and return it as a live image. Use coordinates directly from this image.",
            {"x": {"type": "integer"}, "y": {"type": "integer"}, "width": {"type": "integer"}, "height": {"type": "integer"}},
            [],
        ),
        fn("computer_move", "Move the mouse pointer to screenshot coordinates x,y.", dict(xy, duration={"type": "number"}), ["x", "y"]),
        fn(
            "computer_click",
            "Click at screenshot coordinates x,y (or current pointer). Supports left/right/middle and clicks=1..3.",
            dict(xy, button={"type": "string", "enum": ["left", "right", "middle"]}, clicks={"type": "integer"}, **shot_opt),
            [],
        ),
        fn("computer_double_click", "Double-click at screenshot coordinates x,y.", dict(xy, **shot_opt), ["x", "y"]),
        fn(
            "computer_drag",
            "Press and drag from (from_x, from_y) to (x, y) in screenshot coordinates.",
            dict(xy, from_x={"type": "integer"}, from_y={"type": "integer"}, duration={"type": "number"}, **shot_opt),
            ["x", "y"],
        ),
        fn("computer_type", "Type text into the currently focused window.", dict(text={"type": "string"}, interval={"type": "number"}, **shot_opt), ["text"]),
        fn("computer_press", "Press one key (Enter, Tab, Escape, Backspace, Delete, Up, Down, Left, Right, Win, F1..F12).", dict(key={"type": "string"}, **shot_opt), ["key"]),
        fn("computer_hotkey", "Send a key combination such as [\"Control\", \"s\"] or [\"Alt\", \"Tab\"].", dict(keys={"type": "array", "items": {"type": "string"}}, **shot_opt), ["keys"]),
        fn("computer_scroll", "Scroll the mouse wheel. Positive scrolls up, negative scrolls down.", dict(xy, clicks={"type": "integer"}, **shot_opt), ["clicks"]),
        fn("computer_wait", "Wait for UI/app to load (0.1-10s), optionally returning a fresh screenshot.", dict(seconds={"type": "number"}, **shot_opt), ["seconds"]),
        fn("computer_cursor_position", "Return the current mouse pointer x,y in screenshot coordinates.", {}, []),
        fn("computer_list_windows", "List visible desktop windows (title, active flag, bounds) to know what apps are open.", {"limit": {"type": "integer"}}, []),
        fn("computer_focus_window", "Bring an open window matching `title` (case-insensitive substring) to the foreground.", {"title": {"type": "string"}}, ["title"]),
        fn("computer_launch_app", "Launch a desktop application safely (e.g. notepad, calc, chrome, edge, code, explorer, terminal).", {"app": {"type": "string"}}, ["app"]),
        fn(
            "computer_ui_tree",
            "Read the active window's live Windows UI Automation accessibility tree (buttons, inputs, tabs, menus with exact names and coordinates). Faster and more accurate than guessing pixels.",
            {"query": {"type": "string", "description": "Optional case-insensitive filter by element name or type."}, "limit": {"type": "integer"}},
            [],
        ),
        fn(
            "computer_click_element",
            "Find a clickable UI element by its visible label/name in the active window (via Windows UI Automation) and click its exact center.",
            dict(name={"type": "string"}, control_type={"type": "string"}, clicks={"type": "integer"}, **shot_opt),
            ["name"],
        ),
        fn(
            "computer_clipboard",
            "Read, write, or instantly paste Unicode/Arabic/long text via the Windows clipboard (paste writes and sends Ctrl+V).",
            dict(action={"type": "string", "enum": ["read", "write", "paste"]}, text={"type": "string"}, **shot_opt),
            ["action"],
        ),
    ]
