"""Orion backend client: model discovery, auth status, and inference."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .auth import (
    DaemonEndpoint,
    DaemonManager,
    LS_CLOUD_CODE_ENDPOINT,
    OAuthCredentialStore,
    ls_sign_in_browser,
    mask_token,
    oauth_pkce_sign_in,
)

CLOUD_CODE_BASES = (
    LS_CLOUD_CODE_ENDPOINT,
    "https://cloudcode-pa.googleapis.com",
)

MODEL_ALIASES = {
    "gemini-neon": "gemini-4-neon-high",
    "gemini-4-neon": "gemini-4-neon-high",
    "gemini-argon": "gemini-4-argon-high",
    "gemini-4-argon": "gemini-4-argon-high",
    "gemini-hydrogen": "gemini-4-hydrogen-high",
    "gemini-4-hydrogen": "gemini-4-hydrogen-high",
    "gemini-3.8-flash": "gemini-3.8-flash-high",
    "claude-opus-5.5": "claude-opus-5-5-high",
    "claude-opus-5-5": "claude-opus-5-5-high",
    "claude-sonnet-5.5": "claude-sonnet-5-5-high",
    "claude-sonnet-5-5": "claude-sonnet-5-5-high",
    "gpt-oss-120b": "gpt-oss-120b-medium",
    "orchestrator-neon": "gemini-pro-orchestrator-neon",
}


class OrionClientError(RuntimeError):
    """Raised when Orion auth or inference fails."""


@dataclass
class OrionModel:
    id: str
    enum_id: str
    display_name: str
    provider: str = "google"
    max_tokens: int = 1048576
    max_output_tokens: int = 65536
    supports_images: bool = False
    supports_thinking: bool = False
    recommended: bool = False
    quota_remaining: float | None = None
    reset_time: str = ""
    tag_title: str = ""
    tag_description: str = ""
    is_internal: bool = False
    disabled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "enum_id": self.enum_id,
            "name": self.display_name or self.id,
            "display_name": self.display_name or self.id,
            "provider": self.provider,
            "max_tokens": self.max_tokens,
            "max_output_tokens": self.max_output_tokens,
            "supports_images": self.supports_images,
            "supports_thinking": self.supports_thinking,
            "recommended": self.recommended,
            "quota_remaining": self.quota_remaining,
            "reset_time": self.reset_time,
            "tag_title": self.tag_title,
            "tag_description": self.tag_description,
            "is_internal": self.is_internal,
            "disabled": self.disabled,
        }


def _infer_provider(model_id: str, model_provider: str = "") -> str:
    mp = model_provider.upper()
    if "ANTHROPIC" in mp or model_id.startswith("claude"):
        return "anthropic"
    if "OPENAI" in mp or "gpt" in model_id:
        return "openai"
    return "google"


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def _flatten_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                t = item.get("type")
                if t == "text":
                    parts.append(str(item.get("text") or ""))
                elif t == "image_url":
                    url = (item.get("image_url") or {}).get("url") or ""
                    if url.startswith("data:"):
                        parts.append("[image: inline data URI]")
                    elif url:
                        parts.append(f"[image: {url}]")
        return "\n".join(p for p in parts if p)
    return str(content)


def _format_tools_instruction(tools: list[dict[str, Any]]) -> str:
    lines = [
        "## Tool Calling Protocol",
        "You have access to the following tools. When you need to call one or more tools, "
        "output ONLY `<tool_call>` XML tags containing valid JSON with `name` and `arguments`:",
        "<tool_call>",
        '{"name": "tool_name", "arguments": {"arg": "value"}}',
        "</tool_call>",
        "Do not wrap the tool call in prose when calling a tool. Only reply with normal text "
        "when you are ready to give your final answer or do not need a tool.",
        "",
        "### Available Tools",
    ]
    for t in tools:
        fn = t.get("function") if t.get("type") == "function" else t
        if not isinstance(fn, dict):
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        desc = str(fn.get("description") or "").strip()
        params = fn.get("parameters") or {}
        lines.append(f"- **{name}**: {desc}")
        lines.append(f"  parameters: {json.dumps(params, separators=(',', ':'))}")
    return "\n".join(lines)


def format_messages_prompt(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> str:
    sys_parts: list[str] = []
    turns: list[str] = []

    for msg in messages:
        role = str(msg.get("role") or "user").lower()
        text = _flatten_content(msg.get("content"))

        if role in ("system", "developer"):
            if text:
                sys_parts.append(text)
        elif role == "user":
            turns.append(f"[USER]\n{text}")
        elif role == "assistant":
            segs: list[str] = []
            if text:
                segs.append(text)
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except ValueError:
                    parsed_args = raw_args
                call_obj = {"name": fn.get("name", ""), "arguments": parsed_args}
                segs.append(f"<tool_call>\n{json.dumps(call_obj)}\n</tool_call>")
            turns.append("[ASSISTANT]\n" + "\n".join(segs))
        elif role == "tool":
            tname = msg.get("name") or msg.get("tool_call_id") or "tool"
            turns.append(f'[TOOL_RESULT name="{tname}"]\n{text}')
        else:
            turns.append(f"[{role.upper()}]\n{text}")

    if tools:
        sys_parts.append(_format_tools_instruction(tools))

    sections: list[str] = []
    if sys_parts:
        sections.append("[SYSTEM]\n" + "\n\n".join(sys_parts))
    sections.extend(turns)
    sections.append("[ASSISTANT]")
    return "\n\n".join(sections)


_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S | re.I)


def parse_tool_calls(raw_text: str) -> tuple[str, list[dict[str, Any]]]:
    if not raw_text or "<tool_call" not in raw_text.lower():
        return raw_text, []
    calls: list[dict[str, Any]] = []

    def _parse_json_obj(blob: str) -> dict[str, Any] | None:
        s = blob.strip()
        if s.startswith("```"):
            s = re.sub(r"^```(?:json)?\s*", "", s)
            s = re.sub(r"\s*```$", "", s)
        for cand in (s, re.sub(r",\s*([}\]])", r"\1", s)):
            try:
                obj = json.loads(cand)
                if isinstance(obj, dict) and obj.get("name"):
                    return obj
            except ValueError:
                continue
        return None

    for idx, match in enumerate(_TOOL_CALL_RE.finditer(raw_text)):
        obj = _parse_json_obj(match.group(1))
        if not obj:
            continue
        args = obj.get("arguments")
        if args is None:
            args = {}
        args_str = args if isinstance(args, str) else json.dumps(args)
        calls.append(
            {
                "id": f"call_{uuid.uuid4().hex[:12]}_{idx}",
                "type": "function",
                "function": {"name": str(obj["name"]), "arguments": args_str},
            }
        )

    if not calls:
        return raw_text, []
    cleaned = _TOOL_CALL_RE.sub("", raw_text).strip()
    return cleaned, calls


class OrionClient:
    """Client for Orion account auth, model discovery, and inference."""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.timeout = float(cfg.get("timeout", 120.0))
        self.daemon_mgr = DaemonManager(cfg)
        self.oauth_store = OAuthCredentialStore(cfg.get("credential_path", "~/.orion-mcp/auth.json"))
        self._models_cache: list[OrionModel] = []
        self._models_cached_at: float = 0.0

    def _daemon(self, *, allow_launch: bool = True) -> DaemonEndpoint | None:
        return self.daemon_mgr.get_daemon(allow_launch=allow_launch)

    def _find_agy_cli(self) -> str:
        env_bin = (os.environ.get("ORION_AGY_BIN") or os.environ.get("ANTIGRAVITY_CLI_BIN") or "").strip()
        if env_bin and Path(env_bin).is_file():
            return env_bin
        found = shutil.which("agy")
        if found:
            return found
        home = Path.home()
        for cand in (
            home / ".local" / "bin" / "agy",
            Path("/data/data/com.termux/files/usr/bin/agy"),
            Path("/data/data/com.termux/files/home/.local/bin/agy"),
            Path("/usr/local/bin/agy"),
        ):
            if cand.is_file():
                return str(cand)
        return ""

    def _agy_cli_has_token(self) -> bool:
        tok = Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        try:
            return tok.is_file() and tok.stat().st_size > 0
        except OSError:
            return False

    def _fetch_models_from_agy_cli(self) -> list[OrionModel]:
        agy_bin = self._find_agy_cli()
        if not agy_bin:
            return []
        env = dict(os.environ)
        env.setdefault("NO_COLOR", "1")
        env.setdefault("TERM", "dumb")
        proc = subprocess.run(
            [agy_bin, "models"],
            capture_output=True,
            text=True,
            timeout=15.0,
            env=env,
        )
        raw = proc.stdout or ""
        ansi = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\r")
        out: list[OrionModel] = []
        seen: set[str] = set()
        for ln in raw.splitlines():
            line = ansi.sub("", ln).strip()
            if not line or "\t" not in line:
                continue
            mid, display = line.split("\t", 1)
            mid, display = mid.strip(), display.strip()
            if not mid or mid in seen or " " in mid:
                continue
            seen.add(mid)
            out.append(
                OrionModel(
                    id=mid,
                    enum_id=mid,
                    display_name=display or mid,
                    provider=_infer_provider(mid),
                    supports_thinking=True,
                    recommended=mid in ("gemini-4-hydrogen-high", "gemini-4-neon-high", "claude-sonnet-5-5-high"),
                )
            )
        return out

    def _call_agy_cli(self, prompt: str, model: OrionModel) -> str:
        agy_bin = self._find_agy_cli()
        if not agy_bin:
            raise OrionClientError("Orion CLI backend binary not found.")
        env = dict(os.environ)
        env.setdefault("NO_COLOR", "1")
        env.setdefault("TERM", "dumb")
        cmd = [
            agy_bin,
            "--output-format", "stream-json",
            "--model", model.id,
            "--mode", "plan",
            "--disable-slash-commands",
            f"--print={prompt}",
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            env=env,
        )
        parts: list[str] = []
        final_res = ""
        err = ""
        for ln in (proc.stdout or "").splitlines():
            s = ln.strip()
            if not s.startswith("{"):
                continue
            try:
                ev = json.loads(s)
            except ValueError:
                continue
            et = ev.get("event")
            if et == "step_update":
                su = ev.get("step_update") or {}
                if su.get("text_delta"):
                    parts.append(str(su["text_delta"]))
            elif et == "result":
                res = ev.get("result") or {}
                final_res = str(res.get("response") or "")
                if str(res.get("status") or "").upper() not in ("", "SUCCESS"):
                    err = str(res.get("error") or f"status={res.get('status')}")
            elif et == "error":
                err = str(ev.get("error") or ev.get("message") or "agy error")
        text = (final_res or "".join(parts)).strip()
        if err or (proc.returncode != 0 and not text):
            raise OrionClientError(err or (proc.stderr or "").strip()[:300] or f"agy exited {proc.returncode}")
        return text

    def auth_status(self) -> dict[str, Any]:
        ep = self._daemon(allow_launch=False)
        if ep is not None:
            try:
                auth_data = ep.rpc("GetAuthStatus", {}, timeout=5.0)
                auth_res = auth_data.get("authResult", {})
                has_valid = bool(auth_res.get("hasValidAuth"))
                user_data = ep.rpc("GetUserStatus", {}, timeout=5.0) if has_valid else {}
                us = user_data.get("userStatus", {})
                plan_st = us.get("planStatus", {})
                plan_info = plan_st.get("planInfo", {})
                return {
                    "authenticated": has_valid,
                    "mode": "language_server",
                    "email": us.get("email") or "",
                    "name": us.get("name") or "",
                    "plan": plan_info.get("planName") or "",
                    "teams_tier": plan_info.get("teamsTier") or "",
                    "prompt_credits": plan_st.get("availablePromptCredits"),
                    "flow_credits": plan_st.get("availableFlowCredits"),
                    "granted_scopes": auth_res.get("grantedScopes") or [],
                    "daemon": {
                        "pid": ep.pid,
                        "http_port": ep.http_port,
                        "ls_version": ep.ls_version,
                        "csrf_masked": mask_token(ep.csrf_token),
                    },
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "authenticated": False,
                    "mode": "language_server",
                    "error": str(exc),
                    "daemon": {"pid": ep.pid, "http_port": ep.http_port},
                }

        agy_bin = self._find_agy_cli()
        if agy_bin and self._agy_cli_has_token():
            return {
                "authenticated": True,
                "mode": "orion_cli",
                "email": "",
                "name": "Orion CLI",
                "plan": "Orion CLI",
                "binary": agy_bin,
                "credential_path": str(Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"),
            }

        oauth = self.oauth_store.refresh_if_needed()
        if oauth.get("access_token"):
            return {
                "authenticated": True,
                "mode": "oauth_pkce",
                "email": oauth.get("email") or "",
                "name": oauth.get("name") or "",
                "plan": "OAuth",
                "granted_scopes": (oauth.get("scope") or "").split(),
                "masked_token": mask_token(oauth.get("access_token")),
                "credential_path": str(self.oauth_store.path),
            }

        return {
            "authenticated": False,
            "mode": "orion_cli" if agy_bin else "none",
            "binary": agy_bin,
            "message": (
                f"Orion CLI found at {agy_bin}, run sign-in to authenticate."
                if agy_bin
                else "No running Orion daemon, CLI token, or saved OAuth token found. Run sign-in to connect your account."
            ),
        }

    def sign_in(
        self,
        *,
        force: bool = False,
        mode: str = "auto",
        is_gcp_tos: bool = False,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        if force:
            self.oauth_store.clear()
            self._models_cache = []
            self._models_cached_at = 0.0
            self.daemon_mgr.reset_cache(logout_rpc=True)
        else:
            cur = self.auth_status()
            if cur.get("authenticated"):
                models = self.get_available_models(force_refresh=True)
                cur["already_signed_in"] = True
                cur["models_count"] = len(models)
                return cur

        if mode in ("auto", "language_server"):
            ep = self._daemon(allow_launch=True)
            if ep is not None:
                res = ls_sign_in_browser(ep, is_gcp_tos=is_gcp_tos, timeout=timeout)
                self._models_cache = []
                self._models_cached_at = 0.0
                models = self.get_available_models(force_refresh=True)
                res["models_count"] = len(models)
                return res
            if mode == "language_server":
                raise OrionClientError("Orion Language Server binary not found or failed to launch.")

        res = oauth_pkce_sign_in(self.oauth_store, timeout=timeout, select_account=True)
        self._models_cache = []
        self._models_cached_at = 0.0
        models = self.get_available_models(force_refresh=True)
        res["models_count"] = len(models)
        return res

    def sign_out(self, *, clear_cli_token: bool = False) -> dict[str, Any]:
        cleared_oauth = self.oauth_store.clear()
        self.daemon_mgr.reset_cache(logout_rpc=True)
        cleared_cli = False
        if clear_cli_token:
            tok = Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
            try:
                if tok.is_file():
                    tok.unlink()
                    cleared_cli = True
            except OSError:
                pass
        self._models_cache = []
        self._models_cached_at = 0.0
        return {"ok": True, "cleared_oauth_file": cleared_oauth, "cleared_cli_token": cleared_cli}

    def get_available_models(
        self,
        *,
        force_refresh: bool = False,
        include_internal: bool = False,
        only_with_quota: bool = False,
    ) -> list[OrionModel]:
        now = time.time()
        if not force_refresh and self._models_cache and (now - self._models_cached_at) < 120.0:
            models = self._models_cache
        else:
            models = self._fetch_models_uncached(force_refresh=force_refresh)
            if models:
                self._models_cache = models
                self._models_cached_at = now

        out: list[OrionModel] = []
        for m in models:
            if not include_internal and m.is_internal:
                continue
            if only_with_quota and (m.disabled or (m.quota_remaining is not None and m.quota_remaining <= 0)):
                continue
            out.append(m)
        return out

    def _fetch_models_uncached(self, *, force_refresh: bool = False) -> list[OrionModel]:
        ep = self._daemon(allow_launch=True)
        if ep is not None:
            return self._fetch_models_from_ls(ep, force_refresh=force_refresh)

        agy_models = self._fetch_models_from_agy_cli()
        if agy_models:
            return agy_models

        oauth = self.oauth_store.refresh_if_needed()
        if oauth.get("access_token"):
            return self._fetch_models_from_cloudcode(oauth["access_token"])

        raise OrionClientError("Not signed in to Orion. Call sign_in() first.")

    def _fetch_models_from_ls(self, ep: DaemonEndpoint, *, force_refresh: bool) -> list[OrionModel]:
        raw_avail = ep.rpc("GetAvailableModels", {"forceRefresh": bool(force_refresh)}, timeout=15.0)
        models_map = (raw_avail.get("response") or {}).get("models") or {}

        order_meta: dict[str, dict[str, Any]] = {}
        try:
            ust = ep.rpc("GetUserStatus", {}, timeout=10.0)
            cfgs = (
                ust.get("userStatus", {})
                .get("cascadeModelConfigData", {})
                .get("clientModelConfigs", [])
            )
            for idx, c in enumerate(cfgs):
                enum_id = (c.get("modelOrAlias") or {}).get("model") or ""
                if enum_id:
                    order_meta[enum_id] = {
                        "order": idx,
                        "label": c.get("label") or "",
                        "tagTitle": c.get("tagTitle") or "",
                        "tagDescription": c.get("tagDescription") or "",
                        "quotaInfo": c.get("quotaInfo") or {},
                    }
        except Exception:  # noqa: BLE001
            pass

        items: list[tuple[int, str, OrionModel]] = []
        for slug, info in models_map.items():
            if not isinstance(info, dict):
                continue
            enum_id = str(info.get("model") or "")
            meta = order_meta.get(enum_id, {})
            display = str(info.get("displayName") or meta.get("label") or "").strip()
            quota = info.get("quotaInfo") or meta.get("quotaInfo") or {}
            rem = quota.get("remainingFraction")
            rem_f = float(rem) if rem is not None else None
            is_internal = (
                slug.startswith("tab_")
                or not display
                or "-image" in slug
                or slug.endswith("-sonar")
                or slug.endswith("-tiered")
            )
            disabled = "disabled" in slug.lower() or (
                not is_internal and enum_id in order_meta and rem_f is None
            )
            m = OrionModel(
                id=slug,
                enum_id=enum_id,
                display_name=display or slug,
                provider=_infer_provider(slug, str(info.get("modelProvider") or "")),
                max_tokens=int(info.get("maxTokens") or 1048576),
                max_output_tokens=int(info.get("maxOutputTokens") or 65536),
                supports_images=bool(info.get("supportsImages")),
                supports_thinking=bool(info.get("supportsThinking")),
                recommended=bool(info.get("recommended")),
                quota_remaining=rem_f,
                reset_time=str(quota.get("resetTime") or ""),
                tag_title=str(info.get("tagTitle") or meta.get("tagTitle") or ""),
                tag_description=str(meta.get("tagDescription") or ""),
                is_internal=is_internal,
                disabled=disabled,
            )
            order = meta.get("order", 999)
            items.append((order, slug, m))

        items.sort(key=lambda x: (x[0], x[1]))
        return [x[2] for x in items]

    def _fetch_models_from_cloudcode(self, access_token: str) -> list[OrionModel]:
        last_err: Exception | None = None
        for base in CLOUD_CODE_BASES:
            url = f"{base}/v1internal:fetchAvailableModels"
            req = urllib.request.Request(
                url,
                data=b"{}",
                method="POST",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                    "User-Agent": "antigravity/2.33.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=15.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                models_map = data.get("models") or {}
                out: list[OrionModel] = []
                for slug, info in sorted(models_map.items()):
                    if not isinstance(info, dict):
                        continue
                    display = str(info.get("displayName") or "").strip()
                    quota = info.get("quotaInfo") or {}
                    rem = quota.get("remainingFraction")
                    out.append(
                        OrionModel(
                            id=slug,
                            enum_id=str(info.get("model") or slug),
                            display_name=display or slug,
                            provider=_infer_provider(slug, str(info.get("modelProvider") or "")),
                            max_tokens=int(info.get("maxTokens") or 1048576),
                            max_output_tokens=int(info.get("maxOutputTokens") or 65536),
                            supports_images=bool(info.get("supportsImages")),
                            supports_thinking=bool(info.get("supportsThinking")),
                            recommended=bool(info.get("recommended")),
                            quota_remaining=float(rem) if rem is not None else None,
                            reset_time=str(quota.get("resetTime") or ""),
                            is_internal=slug.startswith("tab_") or not display,
                            disabled="disabled" in slug.lower(),
                        )
                    )
                return out
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        raise OrionClientError(f"Cloud Code fetchAvailableModels failed: {last_err}")

    def resolve_model(self, model_name: str | None) -> OrionModel:
        models = self.get_available_models(include_internal=True)
        if not models:
            raise OrionClientError("No Orion models available. Ensure you are signed in.")

        raw = (model_name or self.cfg.get("default_model") or "").strip()
        if raw:
            low = raw.lower()
            if low in MODEL_ALIASES:
                raw = MODEL_ALIASES[low]
                low = raw.lower()
            for m in models:
                if m.id.lower() == low or m.enum_id.lower() == low or m.display_name.lower() == low:
                    return m
            norm = low.replace(".", "-")
            for m in models:
                if norm in m.id.lower() or low in m.display_name.lower():
                    return m

        preferred_order = (
            "claude-sonnet-5-5-high",
            "gemini-4-hydrogen-high",
            "gemini-4-neon-high",
            "gpt-oss-120b-medium",
            "gemini-3.8-flash-high",
        )
        non_int = [m for m in models if not m.is_internal and not m.disabled]
        with_quota = [m for m in non_int if m.quota_remaining is None or m.quota_remaining > 0]
        pool = with_quota or non_int or models
        for pref in preferred_order:
            for m in pool:
                if m.id == pref:
                    return m
        return pool[0]

    def chat_completions(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        del max_tokens, temperature
        resolved = self.resolve_model(model)
        prompt = format_messages_prompt(messages, tools=tools)

        ep = self._daemon(allow_launch=True)
        if ep is not None:
            raw_text = self._call_ls_model(ep, prompt, resolved)
        elif self._find_agy_cli() and self._agy_cli_has_token():
            raw_text = self._call_agy_cli(prompt, resolved)
        else:
            oauth = self.oauth_store.refresh_if_needed()
            if not oauth.get("access_token"):
                raise OrionClientError("Not signed in to Orion.")
            raw_text = self._call_cloudcode_generate(oauth["access_token"], prompt, resolved)

        if tools:
            clean_text, tool_calls = parse_tool_calls(raw_text)
        else:
            clean_text, tool_calls = raw_text, []

        message: dict[str, Any] = {"role": "assistant", "content": clean_text or None}
        if tool_calls:
            message["tool_calls"] = tool_calls
            finish_reason = "tool_calls"
        else:
            message["content"] = clean_text
            finish_reason = "stop"

        p_toks = _est_tokens(prompt)
        c_toks = _est_tokens(raw_text)
        return {
            "id": f"chatcmpl-agy-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": resolved.id,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": p_toks,
                "completion_tokens": c_toks,
                "total_tokens": p_toks + c_toks,
            },
        }

    def stream_chat_completions(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Iterator[dict[str, Any]]:
        resp = self.chat_completions(
            messages=messages,
            model=model,
            tools=tools,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        cid = resp["id"]
        created = resp["created"]
        used_model = resp["model"]
        choice = resp["choices"][0]
        msg = choice["message"]
        text = msg.get("content") or ""
        tool_calls = msg.get("tool_calls") or []

        if text:
            step = 48
            for i in range(0, len(text), step):
                yield {
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": used_model,
                    "choices": [{"index": 0, "delta": {"content": text[i:i + step]}, "finish_reason": None}],
                }

        if tool_calls:
            delta_calls = []
            for idx, tc in enumerate(tool_calls):
                delta_calls.append(
                    {
                        "index": idx,
                        "id": tc["id"],
                        "type": "function",
                        "function": tc["function"],
                    }
                )
            yield {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": created,
                "model": used_model,
                "choices": [{"index": 0, "delta": {"tool_calls": delta_calls}, "finish_reason": None}],
            }

        yield {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": used_model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}],
            "usage": resp["usage"],
        }

    def _call_ls_model(self, ep: DaemonEndpoint, prompt: str, model: OrionModel) -> str:
        model_ref = model.enum_id or model.id
        try:
            res = ep.rpc(
                "GetModelResponse",
                {"prompt": prompt, "model": model_ref},
                timeout=self.timeout,
            )
            return str(res.get("response") or "")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400]
            raise OrionClientError(f"Orion model call failed (HTTP {e.code}): {detail}") from e
        except Exception as exc:  # noqa: BLE001
            raise OrionClientError(f"Orion model call failed: {exc}") from exc

    def _call_cloudcode_generate(self, access_token: str, prompt: str, model: OrionModel) -> str:
        last_err: Exception | None = None
        payload = {
            "model": model.id,
            "request": {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        for base in CLOUD_CODE_BASES:
            url = f"{base}/v1internal:generateContent"
            req = urllib.request.Request(
                url,
                data=raw,
                method="POST",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                    "User-Agent": "antigravity/2.33.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                r = data.get("response") or data
                cands = r.get("candidates") or []
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    return "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
                return ""
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        raise OrionClientError(f"Cloud Code generateContent failed: {last_err}")

    def health(self) -> dict[str, Any]:
        started = time.time()
        st = self.auth_status()
        latency_ms = int((time.time() - started) * 1000)
        models_count = 0
        if st.get("authenticated"):
            try:
                models_count = len(self.get_available_models())
            except Exception:  # noqa: BLE001
                models_count = 0
        return {
            "status": "ok" if st.get("authenticated") else "unauthenticated",
            "service": "orion-mcp",
            "authenticated": bool(st.get("authenticated")),
            "mode": st.get("mode"),
            "account": {
                "email": st.get("email", ""),
                "name": st.get("name", ""),
                "plan": st.get("plan", ""),
            },
            "models_count": models_count,
            "latency_ms": latency_ms,
        }
