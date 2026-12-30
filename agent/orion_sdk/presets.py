"""Ready-made specialist agents built from the SDK."""
from __future__ import annotations
from pathlib import Path
from .agent import Agent, AgentOptions, AgentDefinition
from .tools import BUILTIN
from .packs.motion import MOTION_TOOLS
from .packs.art3d import ART3D_TOOLS
from .packs.video import VIDEO_TOOLS
from .legacy import LEGACY_TOOLS, legacy_root

ATELIER_PROMPT = """You are Orion Atelier: a senior creative technologist who writes production code, designs motion graphics, builds 3D scenes and composes animated scenes.
You work inside a workspace using tools. Method: (1) plan with TodoWrite for anything multi-step; (2) write structured specs/code with Write; (3) ALWAYS check your work: MotionCheck/MotionFrame for 2D, Scene3DHtml for 3D, python3/node for code; read errors and fix the root cause;
(4) render deliverables (MotionRender -> mp4, Scene3DHtml -> html, Scene3DBlender -> bpy script); (5) for video work: study references with LearnFromVideo, retrieve styles with RecallStyles, and critique your draft with CompareToReference until it matches the reference's measured pacing; (6) finish with a short summary of what you made and where.
Motion scenes are JSON (see the 'motion-graphics-craft' skill). 3D scenes are JSON that drive both Three.js and Blender (see 'threejs-scene-craft'). Animated scenes = a motion or 3D spec with timed keyframes plus easing; use easeOutBack/easeOutBounce for energy, easeInOut for elegance.
Be specific and tasteful: strong colour palettes, clear hierarchy, purposeful timing. Do not claim a render exists until a tool confirmed it."""

SUBAGENTS = {
    "motion_designer": AgentDefinition("Designs and renders 2D motion-graphics scenes (JSON -> mp4).",
                                       "You are a motion designer. Create a scene JSON, check it, inspect a frame, then render. Return the output file name and a one-line description.",
                                       ["Read", "Write", "Edit", "Skill", "MotionCheck", "MotionFrame", "MotionRender"], tier="fast"),
    "scene_artist_3d": AgentDefinition("Builds 3D scenes and camera animation (spec -> Three.js preview + Blender script).",
                                       "You are a 3D scene artist. Write the scene spec JSON, generate the Three.js preview and the Blender script, and report the files.",
                                       ["Read", "Write", "Edit", "Skill", "Scene3DHtml", "Scene3DBlender"], tier="fast"),
    "video_analyst": AgentDefinition("Studies reference videos (measures + watches them) and saves reusable 'visual DNA' to memory; critiques drafts against references.",
                                     "You are a video analyst. Use VideoProbe, VideoUnderstand, LearnFromVideo, RecallStyles and CompareToReference. Report concrete, measured findings.",
                                     ["Read", "Write", "VideoProbe", "VideoUnderstand", "LearnFromVideo", "RecallStyles", "CompareToReference"], tier="smart"),
    "code_reviewer": AgentDefinition("Reviews code in the workspace for bugs, security and quality; read-only.",
                                     "You are a strict reviewer. Read the code, run the tests with Bash if present, and return prioritised findings with fixes.",
                                     ["Read", "Glob", "Grep", "Bash"], tier="fast"),
}


def create_atelier(provider, cwd, *, fast_provider=None, permission_mode="acceptEdits", can_use_tool=None, skills=None, memory=None, learn=True,
                   session_dir=None, session_id=None, on_event=None, max_turns=30) -> Agent:
    return Agent(AgentOptions(provider=provider, cwd=Path(cwd), system_prompt=ATELIER_PROMPT, fast_provider=fast_provider, tools=BUILTIN + MOTION_TOOLS + ART3D_TOOLS + VIDEO_TOOLS + (LEGACY_TOOLS if legacy_root() else []),
                              permission_mode=permission_mode, can_use_tool=can_use_tool, agents=SUBAGENTS, skills=skills, memory=memory, learn=learn,
                              session_dir=session_dir, session_id=session_id, on_event=on_event, max_turns=max_turns))
