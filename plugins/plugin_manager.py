"""Plugin manager for dynamic discovery of plugins.

Upgraded to delegate plugin/skill/rule/MCP discovery and enable/disable state to
``agent.plugins_engine.PluginsEngine`` while preserving full backward
compatibility for ``discover_plugins()``, ``load_plugins()``, and
``PluginManager``.
"""
from __future__ import annotations

import importlib
from pathlib import Path
import pkgutil
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent / "plugins"


def _get_engine():
    try:
        from agent.plugins_engine import get_plugins_engine

        return get_plugins_engine()
    except Exception:
        return None


def _disabled_plugin_ids() -> set[str]:
    engine = _get_engine()
    if engine is None:
        return set()
    try:
        data = engine.list_all()
        return {
            str(p.get("slug") or p.get("id"))
            for p in data.get("plugins", [])
            if not p.get("enabled", True)
        }
    except Exception:
        return set()


def discover_plugins() -> list[Any]:
    """Discover enabled Python plugin subpackages under ``plugins/``."""
    plugins: list[Any] = []
    if not PLUGIN_ROOT.is_dir():
        return plugins
    disabled = _disabled_plugin_ids()
    for _, name, is_pkg in pkgutil.iter_modules([str(PLUGIN_ROOT)]):
        if is_pkg and name not in disabled:
            full_name = f"plugins.{name}"
            try:
                module = importlib.import_module(full_name)
                plugins.append(module)
            except Exception as e:
                print(f"Failed to import plugin {full_name}: {e}")
    return plugins


def load_plugins(agent_engine: Any) -> None:
    """Import and register all enabled Python plugins with *agent_engine*."""
    for plugin in discover_plugins():
        if hasattr(plugin, "register"):
            try:
                plugin.register(agent_engine)
                print(f"Loaded plugin {plugin.__name__}")
            except Exception as e:
                print(f"Error registering plugin {plugin.__name__}: {e}")


class PluginManager:
    """Backward-compatible manager delegating metadata/state to ``PluginsEngine``."""

    def __init__(self) -> None:
        self.plugins: dict[str, Any] = {}
        self.engine = _get_engine()

    def load_all(self, agent_engine: Any = None) -> dict[str, Any]:
        for mod in discover_plugins():
            name = mod.__name__.split(".")[-1]
            self.plugins[name] = mod
            if agent_engine is not None and hasattr(mod, "register"):
                try:
                    mod.register(agent_engine)
                except Exception as e:
                    print(f"Error registering plugin {mod.__name__}: {e}")
        return self.plugins

    def list_all(self) -> dict[str, Any]:
        if self.engine is None:
            self.engine = _get_engine()
        if self.engine is not None:
            return self.engine.list_all()
        return {"ok": True, "plugins": [], "skills": [], "rules": [], "mcp_servers": [], "accounts": []}

    def toggle(self, item_id: str, kind: str, enabled: bool) -> dict[str, Any]:
        if self.engine is None:
            self.engine = _get_engine()
        if self.engine is not None:
            return self.engine.toggle(item_id, kind, enabled)
        return {"ok": False, "error": "PluginsEngine unavailable"}

    def search_marketplace(self, query: str = "", kind: str = "all", limit: int = 15) -> dict[str, Any]:
        if self.engine is None:
            self.engine = _get_engine()
        if self.engine is not None:
            return self.engine.search_marketplace(query=query, kind=kind, limit=limit)
        return {"ok": False, "items": []}

    def install_plugin(self, catalog_id: str) -> dict[str, Any]:
        if self.engine is None:
            self.engine = _get_engine()
        if self.engine is not None:
            return self.engine.install_plugin(catalog_id)
        return {"ok": False, "error": "PluginsEngine unavailable"}

    def uninstall_plugin(self, item_id: str) -> dict[str, Any]:
        if self.engine is None:
            self.engine = _get_engine()
        if self.engine is not None:
            return self.engine.uninstall_plugin(item_id)
        return {"ok": False, "error": "PluginsEngine unavailable"}
