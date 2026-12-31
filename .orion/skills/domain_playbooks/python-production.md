---
name: python-production
tags: [python, backend, api, server, service, cli, code, production, refactor]
when_to_use: building or hardening Python services, CLIs and libraries
description: Production checklist for Python - structure, validation, errors, tests, security
status: active
---
# Python production checklist
- Separate pure logic from I/O; type-hint public functions; small modules.
- Validate every external input; bound sizes; return precise HTTP status codes (400/404/422).
- No bare `except`, no `eval`/`exec`, no secrets in code; read config from env/files.
- Tests: unit for logic, integration for HTTP/DB; assert error paths, not only happy paths.
- Log structured messages; never log secrets; handle timeouts and retries on every network call.
