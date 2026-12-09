'''Monitor Subagent

This subagent schedules a background task that fires every minute.
When the timer triggers it sends a "monitor_tick" prompt to this
subagent. The subagent then lists completed tasks and reports a summary
to the parent agent.
''' 

import json
import datetime
from typing import List, Dict, Any

# Nix Agent tooling functions are injected by the runtime.
# They are available as top‑level callables: schedule, manage_task, send_message

# Schedule a cron that fires every minute.
# The prompt string "monitor_tick" will be delivered as a high‑priority message
# to this subagent when the timer fires.

schedule({
    "CronExpression": "* * * * *",  # every minute
    "Prompt": "monitor_tick",
    "IsDaemon": True,
    "MaxIterations": 0,  # unlimited
    "ExactTiming": False,
    "toolSummary": "Schedule monitor tick"
})

def handle_monitor_tick() -> None:
    """Called when the timer fires.

    It lists all background tasks, filters those that have completed,
    and sends a concise report back to the parent agent.
    """
    # List all tasks
    task_list = manage_task({"Action": "list"})
    # The tool returns a JSON string; parse it.
    try:
        tasks = json.loads(task_list)
    except Exception:
        tasks = []
    completed: List[Dict[str, Any]] = []
    for t in tasks:
        # Expected fields: TaskId, Status, CreatedAt, CompletedAt, ExitCode, CommandLine
        if t.get("Status") == "Completed":
            completed.append({
                "TaskId": t.get("TaskId"),
                "Command": t.get("CommandLine"),
                "ExitCode": t.get("ExitCode"),
                "Duration": t.get("CompletedAt") - t.get("CreatedAt") if isinstance(t.get("CreatedAt"), (int, float)) and isinstance(t.get("CompletedAt"), (int, float)) else None,
            })
    # Build a short report
    if completed:
        lines = ["✅ Completed tasks in the last minute:"]
        for c in completed[:10]:  # limit to first 10 for brevity
            lines.append(f"- {c['TaskId']}: {c['Command']} (exit {c['ExitCode']})")
        if len(completed) > 10:
            lines.append(f"... and {len(completed) - 10} more")
    else:
        lines = ["✅ No completed tasks in the last minute."]
    report = "\n".join(lines)
    # Send the report to the parent agent (the caller specified in the system message)
    send_message({
        "Message": report,
        "Recipient": "66c7155d-5ffd-4c36-bc0d-2214ee05f6e8"
    })

# The runtime will invoke the appropriate function based on the incoming prompt.
# We expose a dispatcher dictionary that the agent framework can use.
DISPATCH = {
    "monitor_tick": handle_monitor_tick,
}
