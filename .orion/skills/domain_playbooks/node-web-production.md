---
name: node-web-production
tags: [node, javascript, react, html, css, website, web, frontend, ui, app]
when_to_use: building web frontends and Node services that must be fast, accessible and safe
description: Production checklist for JS/Node/web - XSS safety, accessibility, performance, testing
status: active
---
# JS / web checklist
- Never assign untrusted text to innerHTML; use textContent. Escape on output.
- Semantic HTML, labels for inputs, visible focus states, contrast >= 4.5:1, touch targets >= 44px.
- Keep logic in pure functions (testable with node:test); keep DOM code thin.
- Mobile first; no horizontal scroll; respect prefers-color-scheme and reduced motion.
- Node: validate bodies, cap sizes, handle errors centrally, graceful shutdown.
