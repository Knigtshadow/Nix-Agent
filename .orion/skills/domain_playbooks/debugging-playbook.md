---
name: debugging-playbook
tags: [debug, bug, fix, error, crash, traceback, failing, broken, test]
when_to_use: any request to diagnose or fix broken code
description: Reproduce -> isolate -> root cause -> minimal fix -> regression test
status: active
---
# Debugging playbook
1. Reproduce first; capture the exact error and the smallest failing input.
2. Read the traceback bottom-up; check the line, then the data that reached it.
3. Form ONE hypothesis, test it, repeat. Do not shotgun-edit.
4. Fix the root cause with the smallest diff; add a regression test that fails before and passes after.
5. Record Symptom -> Root cause -> Fix so the same failure is never re-investigated.
