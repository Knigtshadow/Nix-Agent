"""Orion Coder's vocabulary, file formats, and validator. Knowledge lives in .orion/brain/coder/.

    python tools/coder_brain_schema.py            check every file that exists
    python tools/coder_brain_schema.py briefs_a   check one file (name without .json)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".orion" / "brain" / "coder"

JOBS = {
    "build_feature": "create new functionality, modules, endpoints, UI, or tools from scratch",
    "fix_bug": "reproduce, isolate root cause, patch minimally, and verify a defect or crash",
    "refactor": "restructure code, clean architecture, or extract modules without breaking behavior",
    "optimize": "improve speed, memory, bundle size, GPU/CPU throughput, or query latency",
    "test_verify": "write unit/integration tests, benchmarks, or schema validators",
    "review_audit": "inspect code for bugs, security issues, missing edge cases, or dependency risks",
    "integrate_tool": "wire APIs, MCP servers, CLI wrappers, or multi-agent tool calls",
}

KINDS = {
    "feature_build": "new module, workflow, or end-to-end feature",
    "bug_fix": "crash, wrong output, race condition, or regression repair",
    "refactor": "clean architecture split, deduplication, or typing upgrade",
    "perf_optimize": "latency, memory, quantization, or GPU acceleration optimization",
    "test_suite": "automated unit, integration, or regression test coverage",
    "api_integration": "HTTP/REST/GraphQL/SDK client or webhook wiring",
    "cli_tool": "command-line utility, automation script, or build runner",
    "ui_component": "interactive frontend view, desktop panel, or canvas widget",
    "db_schema": "SQLite/SQL/JSON schema, indexing, or safe migration",
    "security_audit": "input validation, secret redaction, checksum pinning, or sandbox safety",
    "dependency_upgrade": "package graph resolution, lockfile sync, or environment repair",
    "devops_ci": "packaging, Docker/Electron build, release pipeline, or sync manifest",
    "video_to_code": "programmatic motion graphics (HyperFrames, Remotion, AE JSX, Blender Python)",
    "mcp_server": "Model Context Protocol server, tool schema, or agent bridge",
    "ml_pipeline": "dataset prep, PyTorch training, ONNX export, quantization, or eval harness",
    "code_review": "diff audit, architecture critique, or dependency-node impact analysis",
}

STACKS = {
    "python_backend": "Python 3.11+ services, CLIs, async workers, data pipelines",
    "typescript_node": "TypeScript/Node.js backend, tooling, and MCP servers",
    "react_nextjs": "React, Next.js, Tailwind, Canvas/SVG interactive UI",
    "electron_desktop": "Electron main/preload/renderer IPC and native Windows packaging",
    "cpp_native": "C++20 performance-critical engines and native bindings",
    "rust_systems": "Rust safe systems CLIs, parsers, and high-throughput workers",
    "sql_data": "SQLite/Postgres/Parquet schemas, migrations, and analytical queries",
    "shell_powershell": "PowerShell/Bash automation, env setup, and process orchestration",
    "hyperframes_remotion": "HTML/CSS/GSAP/React programmatic video rendering engines",
    "after_effects_jsx": "After Effects ExtendScript (.jsx) layer/keyframe/effect automation",
    "blender_python": "Blender bpy 3D scenes, keyframes, materials, lighting, and renders",
    "onnx_pytorch": "PyTorch training, safetensors, ONNX export, quantization, and inference",
}

PATTERNS = {
    "dependency_graph_first": "map callers, callees, schemas, and side effects before editing any file",
    "repro_before_patch": "write a failing repro command or test before touching production code",
    "minimal_diff_patch": "change only the exact root-cause lines; preserve public APIs and style",
    "test_driven_fix": "add unit + regression tests covering the bug and edge cases before closing",
    "typed_contract_first": "define strict input/output JSON or dataclass contracts before implementation",
    "schema_validated_tool": "validate tool arguments, enums, and return envelopes against a strict schema",
    "atomic_io_swap": "write temp files + fsync + os.replace so crashes never corrupt state",
    "streaming_chunked_io": "stream large datasets/files in bounded chunks to keep RAM flat",
    "zero_trust_weights": "use safetensors + pinned SHA-256 manifests; never unpickle untrusted files",
    "parallel_subagent_fanout": "split independent read/verify/search facets in parallel, merge cleanly",
    "sandbox_safe_exec": "quote paths, bound timeouts, capture stdout/stderr, never leak secrets",
    "benchmark_vs_baseline": "measure latency/memory/accuracy against a saved baseline before merging",
    "idempotent_sync": "make sync, CI, and deployment steps repeatable without duplicating or corrupting state",
}

RISKS = ("low", "medium", "high")
VERIFIES = ("py_compile_and_unit", "repro_and_regression", "schema_and_contract", "benchmark_and_eval", "build_and_smoke")
TOOLS = ("read_grep_map", "edit_patch_test", "shell_repro_debug", "ml_train_eval_export", "mcp_schema_wire", "video_code_render")
AREAS = ("architecture", "debugging", "tool_calling", "testing", "performance", "security", "ml_ops", "video_code")


def load(name: str) -> dict:
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def check(only: str | None = None) -> list[str]:
    problems: list[str] = []
    files = [FOLDER / f"{only}.json"] if only else sorted(FOLDER.glob("*.json"))
    for path in files:
        if not path.is_file():
            problems.append(f"{path.name}: missing")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{path.name}: invalid json ({exc})")
            continue
        if path.stem.startswith("briefs_"):
            for i, b in enumerate(data.get("briefs", [])):
                for key, allowed in (("job", JOBS), ("kind", KINDS), ("stack", STACKS), ("pattern", PATTERNS), ("risk", RISKS), ("verify", VERIFIES), ("tool", TOOLS)):
                    val = b.get(key)
                    if val and val not in allowed:
                        problems.append(f"{path.name}[{i}].{key}: unknown '{val}'")
                if b.get("code") is False and any(b.get(h) for h in ("job", "kind", "stack", "pattern", "risk", "verify", "tool")):
                    problems.append(f"{path.name}[{i}]: marked as not code, but it has coding labels")
                if not b.get("text"):
                    problems.append(f"{path.name}[{i}]: missing text")
    return problems


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else None
    errs = check(only)
    if errs:
        print("\n".join(errs))
        sys.exit(1)
    print("coder_brain_schema: OK")
