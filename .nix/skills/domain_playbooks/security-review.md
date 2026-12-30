---
name: security-review
tags: [security, review, audit, secrets, injection, owasp, auth]
when_to_use: reviewing code for vulnerabilities or hardening an app
description: Practical security checklist (OWASP-aligned) for generated and reviewed code
status: active
---
# Security checklist
- Injection: parameterised SQL only; no shell=True; never eval user input.
- AuthN/Z: check authorisation on every route; constant-time token compare; rate-limit login and expensive endpoints.
- Secrets: env or secret store; never commit keys; rotate on exposure.
- Files: resolve paths and confine to a root; reject symlinks and `..`.
- Output: escape HTML; set CSP and nosniff; limit request sizes and timeouts.
