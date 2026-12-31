"""Run one Gemini desktop app *Task* on the Neon model, attached to a project folder.

Runs under the gemini-app-mcp virtualenv (it needs `uiautomation`):
    <venv>/python tools/gemini_task.py <gemini-app-mcp dir> <project folder>   (prompt on stdin)
Prints the reply. Exits non-zero rather than sending to the wrong mode, model or folder.
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

MODEL = "Neon"
READ_ONLY = ("Work in the attached folder. Read what you need, but do not create, change or delete "
             "any file and do not run anything that changes it.\n\n")
# For storyboard images only (tools/storyboard_images.py): new files, one folder, nothing else.
NEW_IMAGES = ("Work in the attached folder. You may create new image files in the one output folder named below. "
              "Do not change, move or delete any existing file.\n\n")


def once_more_unless_sent(run, sent: list, pause: float = 3.0):
    """Windows UI automation sometimes fails once (COMError) while the app is still drawing."""
    try:
        return run()
    except Exception as exc:  # noqa: BLE001
        if sent or type(exc).__name__ != "COMError":
            raise
        time.sleep(pause)
        return run()


def main() -> int:
    app_dir, folder, timeout = sys.argv[1], Path(sys.argv[2]).resolve(), 240.0
    preamble = READ_ONLY
    if "--new-images" in sys.argv[3:]:
        preamble, timeout = NEW_IMAGES, 600.0
    sys.path.insert(0, app_dir)
    sys.stdout.reconfigure(encoding="utf-8")
    from src import gemini_desktop as g

    prompt = sys.stdin.buffer.read().decode("utf-8", "replace").strip()
    if not prompt:
        print("empty prompt", file=sys.stderr)
        return 2

    sent = []  # once the prompt is out, a retry would send it twice

    def work(auto):
        hwnd = g.ensure_gemini_running()

        def document():
            return g._get_main_document(auto, hwnd)[0]

        def find(test):
            return g._find_control_recursive(document(), test, max_depth=40)

        def button(name):
            return find(lambda c: c.ControlTypeName == "ButtonControl" and (c.Name or "") == name)

        def expand(ctrl):
            pattern = ctrl.GetPattern(auto.PatternId.ExpandCollapsePattern)
            pattern.Expand() if pattern else ctrl.Click(simulateMove=False)
            time.sleep(1.2)

        def to_front():
            # a real click lands on whatever window is on top
            auto.ShowWindow(hwnd, 9)
            auto.SetForegroundWindow(hwnd)
            time.sleep(0.4)

        to_front()
        # the Task button exists only on the new-chat screen, which can be slow to appear
        task = None
        for _attempt in range(2):
            new_chat = g._find_new_chat_button(document())
            if new_chat:
                g._invoke_or_click(auto, new_chat)
            appear_by = time.time() + 6.0
            while not task and time.time() < appear_by:
                time.sleep(1.0)
                task = button("Task")
            if task:
                break
        if not task:
            raise RuntimeError("the Gemini app has no Task mode here")
        toggle = task.GetPattern(auto.PatternId.TogglePattern)
        if not toggle or toggle.ToggleState != 1:
            to_front()
            task.Click(simulateMove=False)  # invoking this toggle does not switch the mode
            time.sleep(1.0)

        picker = find(lambda c: (c.Name or "").startswith("Open mode picker"))
        if not picker:
            raise RuntimeError("model picker not found")
        if MODEL not in picker.Name:
            expand(picker)
            item = find(lambda c: c.ControlTypeName != "GroupControl" and MODEL in (c.Name or ""))
            if not item:
                raise RuntimeError(f"model {MODEL} is not offered")
            g._invoke_or_click(auto, item)
            time.sleep(0.8)

        def attached():
            return button(folder.name) is not None and button("Remove attached folders") is not None

        appear_by = time.time() + 8.0  # the folder controls render after the Task switch
        while not (attached() or button("Folder")) and time.time() < appear_by:
            time.sleep(1.0)
        if not attached():
            remove = button("Remove attached folders")
            if remove:  # a different folder is attached
                g._invoke_or_click(auto, remove)
                time.sleep(0.8)
            opener = button("Folder")
            if not opener:
                raise RuntimeError("folder menu not found")
            expand(opener)
            item = find(lambda c: c.ControlTypeName != "GroupControl" and str(folder).lower() in (c.Name or "").lower())
            item = item or find(lambda c: c.ControlTypeName != "GroupControl" and (c.Name or "").startswith(folder.name))
            if not item:
                raise RuntimeError(f"add {folder} once in the Gemini app (Task > Folder > Add new folder)")
            g._invoke_or_click(auto, item)
            time.sleep(1.0)
        if not attached():
            raise RuntimeError(f"could not attach {folder.name}")

        edit = g._find_edit_control(document())
        if not edit or not edit.Exists(2, 0.5):
            raise RuntimeError("prompt box not found")
        edit.Click(simulateMove=False)
        time.sleep(0.2)
        with g._preserve_clipboard(auto):
            auto.SetClipboardText(preamble + prompt)
            auto.SendKeys("{Ctrl}v")
            time.sleep(0.3)
            sent.append(True)
            auto.SendKeys("{Enter}")
            deadline = time.time() + timeout
            time.sleep(3.0)
            last, still = "", 0
            while time.time() < deadline:
                doc = document()
                if not g._is_generating(doc):
                    copies = g._find_copy_buttons(doc)
                    if copies:
                        reply = g._copy_with_button(auto, copies[-1])
                        if reply and preamble[:30] not in reply:
                            still = still + 1 if reply == last else 0
                            last = reply
                            if still >= 2:  # a task pauses between steps; wait for it to settle
                                return reply
                time.sleep(2.0)
        raise TimeoutError("the task did not finish in time; check it in the Gemini app "
                           "(it may be waiting for your approval)")

    try:
        print(once_more_unless_sent(lambda: g._run_in_default_desktop(work), sent).strip())
        return 0
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc(limit=-4)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
