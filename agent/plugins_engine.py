"""Antigravity Plugins, Skills, Rules, Hooks, MCP & Marketplace Engine.

Discovers workspace & Antigravity plugins, SKILL.md skills, rules (AGENTS.md and
``.orion/rules/*.md``), hooks (``hooks.json``), and MCP servers (``mcp_config.json``),
persists enable/disable state in ``data/plugins_state.json``, and provides a
curated Antigravity marketplace catalog with install/uninstall support.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STATE_FILE = DATA_DIR / "plugins_state.json"
WORKSPACE_PLUGINS_DIR = ROOT / "plugins"
WORKSPACE_RULES_DIR = ROOT / ".orion" / "rules"
WORKSPACE_SKILLS_DIR = ROOT / ".orion" / "skills"

HOME = Path.home()
GEMINI_CONFIG_DIR = HOME / ".gemini" / "config"
GEMINI_BUILTIN_SKILLS_DIR = HOME / ".gemini" / "antigravity" / "builtin" / "skills"
GEMINI_CONFIG_SKILLS_DIR = GEMINI_CONFIG_DIR / "skills"
GEMINI_PLUGINS_DIR = GEMINI_CONFIG_DIR / "plugins"
AGENTS_SKILLS_DIR = HOME / ".agents" / "skills"

_FRONTMATTER_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?", re.DOTALL)


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _parse_frontmatter(text: str) -> dict[str, str]:
    m = _FRONTMATTER_RE.match(text or "")
    if not m:
        return {}
    meta: dict[str, str] = {}
    folded = ""   # the key whose text follows on the indented lines ("description: >-")
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            key, value = k.strip().lower(), v.strip()
            folded = key if re.fullmatch(r"[>|][+-]?", value) else ""
            meta[key] = "" if folded else value.strip("\"'")
        elif folded and line.startswith((" ", "\t")):
            meta[folded] = f"{meta[folded]} {line.strip()}".strip()
    return meta


def _safe_slug(name: str) -> str:
    slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in str(name or "").strip().lower())
    slug = re.sub(r"-{2,}", "-", slug).strip("-_")
    return slug or "custom"


# Curated Antigravity Agent Marketplace Catalog
MARKETPLACE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "antigravity-plugins-official/plugin/gdocs",
        "slug": "gdocs",
        "name": "Google Docs",
        "kind": "plugin",
        "category": "Google Workspace",
        "author": "Google",
        "version": "1.2.0",
        "description": "Read, draft, comment, and edit Google Docs directly from Antigravity.",
        "tags": ["google", "docs", "workspace", "documents"],
    },
    {
        "id": "antigravity-plugins-official/plugin/gsheets",
        "slug": "gsheets",
        "name": "Google Sheets",
        "kind": "plugin",
        "category": "Google Workspace",
        "author": "Google",
        "version": "1.2.0",
        "description": "Read, write, analyze, and format Google Sheets spreadsheets.",
        "tags": ["google", "sheets", "spreadsheets", "data"],
    },
    {
        "id": "antigravity-plugins-official/plugin/gslides",
        "slug": "gslides",
        "name": "Google Slides",
        "kind": "plugin",
        "category": "Google Workspace",
        "author": "Google",
        "version": "1.1.0",
        "description": "Read, edit, and export Google Slides presentations.",
        "tags": ["google", "slides", "presentations"],
    },
    {
        "id": "antigravity-plugins-official/plugin/gemini-api",
        "slug": "gemini-api",
        "name": "Gemini API",
        "kind": "plugin",
        "category": "Build with Google",
        "author": "Google",
        "version": "2.0.0",
        "description": "Build applications and shell workflows with the Gemini Interactions API, Live API, and CLI.",
        "tags": ["gemini", "ai", "google", "sdk"],
    },
    {
        "id": "antigravity-plugins-official/plugin/chrome-devtools-plugin",
        "slug": "chrome-devtools-plugin",
        "name": "Chrome DevTools",
        "kind": "plugin",
        "category": "Build with Google",
        "author": "Google",
        "version": "1.4.0",
        "description": "Reliable browser automation, in-depth debugging, and performance profiling in Chrome.",
        "tags": ["chrome", "devtools", "browser", "debug", "puppeteer"],
    },
    {
        "id": "antigravity-plugins-official/plugin/firebase",
        "slug": "firebase",
        "name": "Firebase",
        "kind": "plugin",
        "category": "Build with Google",
        "author": "Google",
        "version": "1.3.0",
        "description": "Manage Firestore, Auth, Hosting, and Cloud Functions from Antigravity.",
        "tags": ["firebase", "gcp", "hosting", "firestore"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/figma",
        "slug": "figma",
        "name": "Figma",
        "kind": "plugin",
        "category": "Design, Creative & Media",
        "author": "Figma",
        "version": "1.5.0",
        "description": "Turn Figma designs into production code, map Code Connect components, and inspect frames.",
        "tags": ["figma", "design", "ui", "tokens"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/canva",
        "slug": "canva",
        "name": "Canva",
        "kind": "plugin",
        "category": "Design, Creative & Media",
        "author": "Canva",
        "version": "1.1.0",
        "description": "Create, edit, resize, and brand-check Canva designs via the Canva MCP server.",
        "tags": ["canva", "design", "graphics"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/github",
        "slug": "github",
        "name": "GitHub",
        "kind": "plugin",
        "category": "Developer Tools",
        "author": "GitHub",
        "version": "1.6.0",
        "description": "Inspect repositories, PRs, issues, Actions workflows, and code reviews.",
        "tags": ["github", "git", "pr", "issues", "ci"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/cloudflare",
        "slug": "cloudflare",
        "name": "Cloudflare",
        "kind": "plugin",
        "category": "Cloud Hosting & Deployment",
        "author": "Cloudflare",
        "version": "1.3.0",
        "description": "Build and deploy Cloudflare Workers, KV, R2, D1, and AI Gateway apps.",
        "tags": ["cloudflare", "workers", "deploy", "edge"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/netlify",
        "slug": "netlify",
        "name": "Netlify",
        "kind": "plugin",
        "category": "Cloud Hosting & Deployment",
        "author": "Netlify",
        "version": "1.2.0",
        "description": "Deploy sites, edge functions, blobs, and environment variables on Netlify.",
        "tags": ["netlify", "deploy", "hosting", "serverless"],
    },
    {
        "id": "antigravity-plugins-partners/plugin/atlassian-twg-cli",
        "slug": "atlassian-twg-cli",
        "name": "Atlassian Jira & Confluence",
        "kind": "plugin",
        "category": "Productivity & Project Management",
        "author": "Atlassian",
        "version": "1.1.0",
        "description": "Query Jira issues, Confluence pages, and Bitbucket PRs via Teamwork Graph CLI.",
        "tags": ["jira", "confluence", "atlassian", "tickets"],
    },
    {
        "id": "antigravity-plugins-official/skill/webapp-testing",
        "slug": "webapp-testing",
        "name": "Webapp Testing",
        "kind": "skill",
        "category": "Developer Tools",
        "author": "Antigravity",
        "version": "1.0.0",
        "description": "Automated Playwright UI verification, console error checks, and screenshot audits.",
        "tags": ["playwright", "testing", "qa", "browser"],
    },
    {
        "id": "antigravity-plugins-official/skill/generative-ui",
        "slug": "generative-ui",
        "name": "Generative UI Widgets",
        "kind": "skill",
        "category": "Design, Creative & Media",
        "author": "Antigravity",
        "version": "1.0.0",
        "description": "Render interactive HTML/SVG/Chart widgets inline via <agent-embed> frames.",
        "tags": ["ui", "charts", "diagrams", "html", "embed"],
    },
    {
        "id": "antigravity-plugins-official/skill/security-audit",
        "slug": "security-audit",
        "name": "Security Audit",
        "kind": "skill",
        "category": "Developer Tools",
        "author": "Antigravity",
        "version": "1.0.0",
        "description": "Static security review, secret scanning, and dependency vulnerability checks.",
        "tags": ["security", "audit", "owasp", "secrets"],
    },
]


class PluginsEngine:
    """Unified discovery, persistence, marketplace, and account manager."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._root = Path(workspace_root or ROOT)
        self._state_file = self._root / "data" / "plugins_state.json"
        self._lock = threading.RLock()
        self._state: dict[str, Any] = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        raw = _read_json(self._state_file, {})
        if not isinstance(raw, dict):
            raw = {}
        raw.setdefault("disabled", {})
        for k in ("plugin", "skill", "rule", "mcp", "hook"):
            raw["disabled"].setdefault(k, [])
        return raw

    def _save_state(self) -> None:
        _atomic_write_json(self._state_file, self._state)

    def _is_enabled(self, kind: str, item_id: str) -> bool:
        disabled = self._state.get("disabled", {}).get(kind, [])
        return item_id not in disabled

    # ------------------------------------------------------------------
    # Discovery helpers
    # ------------------------------------------------------------------
    def _discover_plugins(self) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}

        # 1. Workspace plugins: plugins/*/plugin.json or Python subpackages
        ws_plugins = self._root / "plugins"
        if ws_plugins.is_dir():
            for child in sorted(ws_plugins.iterdir()):
                if not child.is_dir() or child.name.startswith(("__", ".")):
                    continue
                manifest_path = child / "plugin.json"
                has_init = (child / "__init__.py").is_file()
                if not manifest_path.is_file() and not has_init:
                    continue
                meta = _read_json(manifest_path, {}) if manifest_path.is_file() else {}
                pid = str(meta.get("id") or child.name)
                found[pid] = {
                    "id": pid,
                    "slug": child.name,
                    "name": str(meta.get("name") or child.name.replace("_", " ").title()),
                    "kind": "plugin",
                    "version": str(meta.get("version") or "1.0.0"),
                    "description": str(meta.get("description") or f"Workspace plugin '{child.name}'"),
                    "source": "workspace",
                    "path": str(child),
                    "has_python_package": has_init,
                    "has_manifest": manifest_path.is_file(),
                    "enabled": self._is_enabled("plugin", pid),
                    "removable": manifest_path.is_file() and not has_init,
                }

        # 2. Installed Antigravity plugins: ~/.gemini/config/plugins/*
        if GEMINI_PLUGINS_DIR.is_dir():
            for child in sorted(GEMINI_PLUGINS_DIR.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                manifest_path = child / "plugin.json"
                meta = _read_json(manifest_path, {}) if manifest_path.is_file() else {}
                pid = str(meta.get("id") or f"antigravity/{child.name}")
                if pid in found:
                    continue
                found[pid] = {
                    "id": pid,
                    "slug": child.name,
                    "name": str(meta.get("name") or child.name),
                    "kind": "plugin",
                    "version": str(meta.get("version") or "1.0.0"),
                    "description": str(meta.get("description") or f"Antigravity plugin '{child.name}'"),
                    "source": "antigravity",
                    "path": str(child),
                    "has_python_package": False,
                    "has_manifest": manifest_path.is_file(),
                    "enabled": self._is_enabled("plugin", pid),
                    "removable": False,
                }

        return list(found.values())

    def _discover_skills(self) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        search_roots = [
            ("workspace", self._root / ".orion" / "skills"),
            ("workspace", self._root / ".agents" / "skills"),
            ("workspace", self._root / "skills"),
            ("builtin", GEMINI_BUILTIN_SKILLS_DIR),
            ("user", GEMINI_CONFIG_SKILLS_DIR),
            ("user", AGENTS_SKILLS_DIR),
            ("user", Path.home() / ".claude" / "skills"),   # the user's CLAUDE.md names skills kept here
        ]
        for scope, base in search_roots:
            if not base.is_dir():
                continue
            for child in sorted(base.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                skill_md = child / "SKILL.md"
                if not skill_md.is_file():
                    continue
                try:
                    head_text = skill_md.read_text(encoding="utf-8", errors="replace")[:2048]
                except Exception:
                    head_text = ""
                fm = _parse_frontmatter(head_text)
                sid = str(fm.get("name") or child.name)
                if sid in found:
                    continue
                found[sid] = {
                    "id": sid,
                    "slug": child.name,
                    "name": str(fm.get("name") or child.name),
                    "kind": "skill",
                    "description": str(fm.get("description") or f"Skill from {scope}"),
                    "source": scope,
                    "path": str(skill_md),
                    "enabled": self._is_enabled("skill", sid),
                    "removable": scope == "workspace" and str(base) == str(self._root / ".orion" / "skills"),
                }
        return list(found.values())

    def _discover_hooks(self) -> list[dict[str, Any]]:
        hooks: list[dict[str, Any]] = []
        candidates = [
            ("workspace", self._root / "hooks.json"),
            ("workspace", self._root / ".orion" / "hooks.json"),
            ("user", GEMINI_CONFIG_DIR / "hooks.json"),
        ]
        for scope, path in candidates:
            if not path.is_file():
                continue
            raw = _read_json(path, {})
            if isinstance(raw, dict):
                items = raw.get("hooks", raw)
                if isinstance(items, dict):
                    for event_name, cfg in items.items():
                        hid = f"{scope}:{event_name}"
                        hooks.append(
                            {
                                "id": hid,
                                "name": str(event_name),
                                "kind": "hook",
                                "source": scope,
                                "path": str(path),
                                "config": cfg,
                                "enabled": self._is_enabled("hook", hid),
                            }
                        )
                elif isinstance(items, list):
                    for idx, cfg in enumerate(items):
                        hname = str(cfg.get("name") or cfg.get("event") or f"hook_{idx}") if isinstance(cfg, dict) else f"hook_{idx}"
                        hid = f"{scope}:{hname}"
                        hooks.append(
                            {
                                "id": hid,
                                "name": hname,
                                "kind": "hook",
                                "source": scope,
                                "path": str(path),
                                "config": cfg,
                                "enabled": self._is_enabled("hook", hid),
                            }
                        )
        return hooks

    def _discover_mcp_servers(self) -> list[dict[str, Any]]:
        servers: dict[str, dict[str, Any]] = {}
        candidates = [
            ("workspace", self._root / "mcp_config.json"),
            ("user", GEMINI_CONFIG_DIR / "mcp_config.json"),
        ]
        for scope, path in candidates:
            if not path.is_file():
                continue
            raw = _read_json(path, {})
            mcp_map = raw.get("mcpServers") if isinstance(raw, dict) else None
            if not isinstance(mcp_map, dict):
                continue
            for name, entry in mcp_map.items():
                if name in servers or not isinstance(entry, dict):
                    continue
                servers[name] = {
                    "id": name,
                    "name": name,
                    "kind": "mcp",
                    "command": str(entry.get("command") or ""),
                    "args": list(entry.get("args") or []),
                    "description": str(entry.get("description") or f"MCP server ({scope})"),
                    "source": scope,
                    "path": str(path),
                    "enabled": self._is_enabled("mcp", name) and not bool(entry.get("disabled", False)),
                }
        return list(servers.values())

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def list_rules(self) -> list[dict[str, Any]]:
        rules: list[dict[str, Any]] = []
        agents_md = self._root / "AGENTS.md"
        if agents_md.is_file():
            try:
                content = agents_md.read_text(encoding="utf-8", errors="replace")
            except Exception:
                content = ""
            rid = "AGENTS.md"
            rules.append(
                {
                    "id": rid,
                    "name": "AGENTS.md",
                    "kind": "rule",
                    "scope": "workspace",
                    "path": str(agents_md),
                    "content": content,
                    "preview": content[:240],
                    "enabled": self._is_enabled("rule", rid),
                }
            )

        rules_dir = self._root / ".orion" / "rules"
        if rules_dir.is_dir():
            for md in sorted(rules_dir.glob("*.md")):
                try:
                    content = md.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    content = ""
                rid = f"rule:{md.stem}"
                rules.append(
                    {
                        "id": rid,
                        "name": md.name,
                        "kind": "rule",
                        "scope": "workspace",
                        "path": str(md),
                        "content": content,
                        "preview": content[:240],
                        "enabled": self._is_enabled("rule", rid),
                    }
                )
        return rules

    def save_rule(self, name: str, content: str) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            return {"ok": False, "error": "Rule name is required"}
        if clean_name.upper() == "AGENTS.MD":
            target = self._root / "AGENTS.md"
            rid = "AGENTS.md"
        else:
            stem = _safe_slug(clean_name[:-3] if clean_name.lower().endswith(".md") else clean_name)
            rules_dir = self._root / ".orion" / "rules"
            rules_dir.mkdir(parents=True, exist_ok=True)
            target = rules_dir / f"{stem}.md"
            rid = f"rule:{stem}"
        target.write_text(str(content or ""), encoding="utf-8", newline="\n")
        return {
            "ok": True,
            "id": rid,
            "name": target.name,
            "path": str(target),
        }

    def list_accounts(self) -> list[dict[str, Any]]:
        """Report connected auth providers without exposing raw credentials."""
        gemini_oauth = (HOME / ".gemini" / "oauth_creds.json").is_file() or (
            HOME / ".gemini" / "google_accounts.json"
        ).is_file()
        gemini_api_key = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        firebase_cfg = (HOME / ".config" / "configstore" / "firebase-tools.json").is_file() or bool(
            os.environ.get("FIREBASE_TOKEN")
        )
        gh_hosts = (HOME / ".config" / "gh" / "hosts.yml").is_file() or (
            Path(os.environ.get("APPDATA", "")) / "GitHub CLI" / "hosts.yml"
        ).is_file()
        gh_token = bool(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))

        return [
            {
                "id": "antigravity-gemini-cli",
                "provider": "Antigravity / Gemini CLI",
                "signed_in": bool(gemini_oauth),
                "identity": "Connected via ~/.gemini" if gemini_oauth else "",
                "clis": ["agy", "gemini"],
            },
            {
                "id": "google-gemini",
                "provider": "Google Gemini API",
                "signed_in": bool(gemini_api_key),
                "identity": "API Key configured" if gemini_api_key else "",
                "clis": ["gemini-api"],
            },
            {
                "id": "firebase",
                "provider": "Firebase",
                "signed_in": bool(firebase_cfg),
                "identity": "Firebase CLI authenticated" if firebase_cfg else "",
                "clis": ["firebase"],
            },
            {
                "id": "github",
                "provider": "GitHub",
                "signed_in": bool(gh_hosts or gh_token),
                "identity": "GitHub CLI / Token active" if (gh_hosts or gh_token) else "",
                "clis": ["gh"],
            },
        ]

    def list_all(self) -> dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "plugins": self._discover_plugins(),
                "skills": self._discover_skills(),
                "rules": self.list_rules(),
                "hooks": self._discover_hooks(),
                "mcp_servers": self._discover_mcp_servers(),
                "accounts": self.list_accounts(),
            }

    def toggle(self, item_id: str, kind: str, enabled: bool) -> dict[str, Any]:
        norm_kind = str(kind or "plugin").strip().lower()
        if norm_kind == "mcp_server":
            norm_kind = "mcp"
        with self._lock:
            disabled_map = self._state.setdefault("disabled", {})
            bucket = list(disabled_map.get(norm_kind, []))
            if enabled:
                bucket = [x for x in bucket if x != item_id]
            else:
                if item_id not in bucket:
                    bucket.append(item_id)
            disabled_map[norm_kind] = bucket
            self._save_state()
        return {"ok": True, "id": item_id, "kind": norm_kind, "enabled": bool(enabled)}

    def _installed_ids_and_slugs(self) -> set[str]:
        ids: set[str] = set()
        for item in self._discover_plugins():
            ids.add(item["id"].lower())
            ids.add(item["slug"].lower())
        for item in self._discover_skills():
            ids.add(item["id"].lower())
            ids.add(item["slug"].lower())
        return ids

    def search_marketplace(
        self,
        query: str = "",
        kind: str = "all",
        limit: int = 15,
    ) -> dict[str, Any]:
        q = str(query or "").strip().lower()
        k = str(kind or "all").strip().lower()
        lim = max(1, min(50, int(limit or 15)))
        installed_set = self._installed_ids_and_slugs()

        results: list[dict[str, Any]] = []
        for entry in MARKETPLACE_CATALOG:
            if k not in ("all", "") and entry["kind"] != k:
                continue
            haystack = " ".join(
                [
                    entry["id"],
                    entry["slug"],
                    entry["name"],
                    entry["category"],
                    entry["description"],
                    " ".join(entry.get("tags") or []),
                ]
            ).lower()
            if q and q not in haystack:
                continue
            item = dict(entry)
            item["installed"] = (
                entry["id"].lower() in installed_set or entry["slug"].lower() in installed_set
            )
            results.append(item)
            if len(results) >= lim:
                break

        return {
            "ok": True,
            "query": query,
            "kind": k,
            "total": len(results),
            "items": results,
        }

    def install_plugin(self, catalog_id: str) -> dict[str, Any]:
        cid = str(catalog_id or "").strip()
        if not cid:
            return {"ok": False, "error": "catalog_id is required"}

        entry = next(
            (e for e in MARKETPLACE_CATALOG if e["id"] == cid or e["slug"] == cid),
            None,
        )
        if entry is None:
            slug = _safe_slug(cid.split("/")[-1])
            entry = {
                "id": cid,
                "slug": slug,
                "name": slug.replace("-", " ").title(),
                "kind": "plugin",
                "version": "1.0.0",
                "description": f"Installed marketplace item '{cid}'",
            }

        slug = _safe_slug(entry["slug"])
        kind = entry.get("kind", "plugin")

        if kind == "skill":
            skill_dir = self._root / ".orion" / "skills" / slug
            skill_dir.mkdir(parents=True, exist_ok=True)
            skill_file = skill_dir / "SKILL.md"
            skill_file.write_text(
                f"---\nname: {slug}\ndescription: {entry.get('description', '')}\n---\n\n"
                f"# {entry.get('name', slug)}\n\n"
                f"{entry.get('description', '')}\n",
                encoding="utf-8",
                newline="\n",
            )
            self.toggle(slug, "skill", True)
            return {
                "ok": True,
                "id": slug,
                "kind": "skill",
                "path": str(skill_file),
                "item": entry,
            }

        plugin_dir = self._root / "plugins" / slug
        plugin_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = plugin_dir / "plugin.json"
        manifest = {
            "id": entry["id"],
            "slug": slug,
            "name": entry["name"],
            "version": entry.get("version", "1.0.0"),
            "description": entry.get("description", ""),
            "category": entry.get("category", "Custom"),
            "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _atomic_write_json(manifest_path, manifest)
        self.toggle(entry["id"], "plugin", True)
        return {
            "ok": True,
            "id": entry["id"],
            "slug": slug,
            "kind": "plugin",
            "path": str(manifest_path),
            "item": manifest,
        }

    def uninstall_plugin(self, item_id: str) -> dict[str, Any]:
        target = str(item_id or "").strip()
        if not target:
            return {"ok": False, "error": "item_id is required"}

        slug = _safe_slug(target.split("/")[-1])

        # Check workspace plugins/<slug>
        plugin_dir = self._root / "plugins" / slug
        if plugin_dir.is_dir():
            if (plugin_dir / "__init__.py").is_file() and not (plugin_dir / "plugin.json").is_file():
                # Built-in python plugin package: disable rather than deleting source code
                self.toggle(target, "plugin", False)
                return {
                    "ok": True,
                    "id": target,
                    "disabled_only": True,
                    "message": "Built-in Python plugin disabled.",
                }
            shutil.rmtree(plugin_dir, ignore_errors=True)
            self.toggle(target, "plugin", True)
            return {"ok": True, "id": target, "removed": str(plugin_dir)}

        # Check workspace .orion/skills/<slug>
        skill_dir = self._root / ".orion" / "skills" / slug
        if skill_dir.is_dir():
            shutil.rmtree(skill_dir, ignore_errors=True)
            self.toggle(slug, "skill", True)
            return {"ok": True, "id": target, "removed": str(skill_dir)}

        # Also search plugins/*/plugin.json by exact id
        ws_plugins = self._root / "plugins"
        if ws_plugins.is_dir():
            for child in ws_plugins.iterdir():
                mf = child / "plugin.json"
                if mf.is_file():
                    data = _read_json(mf, {})
                    if isinstance(data, dict) and data.get("id") == target:
                        shutil.rmtree(child, ignore_errors=True)
                        return {"ok": True, "id": target, "removed": str(child)}

        return {"ok": False, "error": f"Plugin or skill not found in workspace: {target}"}


_PLUGINS_LOCK = threading.Lock()
_PLUGINS_INSTANCE: PluginsEngine | None = None


def get_plugins_engine() -> PluginsEngine:
    """Return the process-wide singleton ``PluginsEngine``."""
    global _PLUGINS_INSTANCE
    with _PLUGINS_LOCK:
        if _PLUGINS_INSTANCE is None:
            _PLUGINS_INSTANCE = PluginsEngine()
        return _PLUGINS_INSTANCE
