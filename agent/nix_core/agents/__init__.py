"""Agent registry + market-oriented catalog (ready agents are implemented; planned agents are roadmap)."""
from .creative import CreativeDirector
from .coder import CoderAgent, DebuggerAgent
from .others import ResearcherAgent, ReviewerAgent
from .atelier import AtelierAgent

REGISTRY = {a.name: a for a in (CreativeDirector(), CoderAgent(), DebuggerAgent(), ResearcherAgent(), ReviewerAgent(), AtelierAgent())}

PLANNED = [
    # (name, domain, description, phase)
    ("script_writer", "creative", "Long-form story/dialogue and multi-scene scripts, tone control, localisation.", 2),
    ("motion_designer", "creative", "2D motion graphics: Lottie/After Effects ExtendScript, kinetic typography, easing curves.", 2),
    ("scene_artist_3d", "creative", "3D asset/scene assembly (Blender/Three.js), camera rigs, lighting presets, render farm hand-off.", 2),
    ("colorist", "creative", "Look development: LUTs, scopes, shot matching with strict subject-preservation.", 3),
    ("sound_designer", "creative", "Music beds, SFX, beat-synced cuts, voice-over (TTS) and loudness mastering.", 2),
    ("caption_agent", "creative", "Word-level subtitles, animated captions, translation.", 2),
    ("trend_scout", "creative", "Finds trending formats/audio/hooks and feeds the visual-learning memory.", 3),
    ("thumbnail_agent", "creative", "Covers/thumbnails with A/B variants.", 3),
    ("publisher", "creative", "Scheduling & posting to Reels/TikTok/Shorts with approval gate.", 4),
    ("brand_keeper", "creative", "Brand kit enforcement: fonts, palette, voice, logo safe-areas.", 3),
    ("architect", "coder", "System design, ADRs, API contracts, threat modelling.", 2),
    ("frontend_engineer", "coder", "React/Vue/Svelte UI build with accessibility and design-system compliance.", 2),
    ("mobile_engineer", "coder", "Flutter/React Native/Android apps.", 3),
    ("qa_engineer", "coder", "Test generation, mutation testing, flaky-test triage, E2E (Playwright).", 2),
    ("security_auditor", "coder", "SAST, dependency audit, secret scanning, OWASP checks.", 2),
    ("devops_agent", "coder", "Dockerfile/CI/CD, IaC, deploy previews, rollbacks.", 3),
    ("db_designer", "coder", "Schema design, migrations, query optimisation.", 3),
    ("docs_writer", "coder", "READMEs, API docs, changelogs from diffs.", 2),
    ("perf_optimizer", "coder", "Profiling-driven optimisation with before/after benchmarks.", 3),
    ("migrator", "coder", "Language/framework migrations with behaviour-preserving tests.", 4),
    ("orchestrator", "general", "Decomposes cross-domain goals into multi-agent DAGs (reel + landing page + ad copy).", 2),
    ("memory_curator", "general", "Deduplicates, scores and expires memory; promotes drafts to skills.", 3),
    ("eval_judge", "general", "Golden-set regression and LLM-judge scoring of every agent release.", 2),
    ("cost_governor", "general", "Budgets, quotas, model-tier routing and cost reports.", 3),
]


def resolve_agent(name: str, intent: dict):
    if name in REGISTRY:
        return REGISTRY[name]
    if name not in ("auto", "", None):
        raise ValueError(f"unknown or not-yet-implemented agent: {name}")
    if intent.get("domain") == "creative":
        return REGISTRY["creative_director"]
    return REGISTRY["debugger"] if intent.get("mode") == "debug" else REGISTRY["coder"]


def catalog() -> list[dict]:
    out = [a.info() for a in REGISTRY.values()]
    out += [{"name": n, "title": n.replace("_", " ").title(), "domain": d, "status": f"planned-phase-{p}", "description": desc, "capabilities": []}
            for n, d, desc, p in PLANNED]
    return out
