import urllib.request, zipfile, io, shutil, json
from pathlib import Path

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
agents_skills = Path(r'C:\Users\amr22\.agents\skills')
ag_skills = Path(r'C:\Users\amr22\.gemini\antigravity\skills')
archive_dups = Path(r'C:\Users\amr22\.agents\_archived_duplicate_skills')
for d in (agents_skills, ag_skills, archive_dups):
    d.mkdir(parents=True, exist_ok=True)

repos = [
    ('iart-ai/tiktok-video-skills', ['short-form-video']),
    ('mattypark/Motion-graphics-skill', ['motion-video-director']),
    ('vyralcontent/content-skills', ['viral-instagram-reels', 'viral-hooks']),
    ('VisualxIntelligence/motion-tools-and-skills', ['hyperframes-motion-reel']),
]

installed, errors = [], []
for repo, targets in repos:
    try:
        req = urllib.request.Request(f'https://api.github.com/repos/{repo}/zipball', headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read()
        tmp = Path(r'D:\AI projects\Nix-Agent-2\_tmp_skill_dl')
        if tmp.exists(): shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf.extractall(tmp)
        found = {p.parent.name: p.parent for p in tmp.rglob('SKILL.md')}
        for t in targets:
            src = found.get(t)
            if not src:
                errors.append(f'missing:{repo}/{t}')
                continue
            for root in (agents_skills, ag_skills):
                dst = root / t
                if dst.exists(): shutil.rmtree(dst)
                shutil.copytree(src, dst)
            installed.append(t)
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception as e:
        errors.append(f'{repo}:{e}')

dup_map = [
    'color-grading-cinematic-finishing',
    'sfx-sound-design-audio-post-master',
    'video-commercial-ad-ugc-editor',
    'video-documentary-brand-film-storyteller',
    'video-motion-graphics-kinetic-typo-studio',
    'video-podcast-talking-head-repurposer',
    'video-saas-product-explainer-promo',
    'video-youtube-long-form-retention-editor',
]
archived = []
for d in dup_map:
    src = agents_skills / d
    if src.exists():
        dst = archive_dups / d
        if dst.exists(): shutil.rmtree(dst)
        shutil.move(str(src), str(dst))
        archived.append(d)

catalog_md = r'''# Organized Skills Catalog (Gemini + Antigravity)

All active skills are synced across Gemini and Antigravity (`C:\Users\amr22\.agents\skills` and `C:\Users\amr22\.gemini\antigravity\skills`). Redundant prefixed duplicates were archived to `C:\Users\amr22\.agents\_archived_duplicate_skills`.

## 1. Reel & Short-Form Direction
- **short-form-video**: Primary 9:16 retention director (hook -> retention curve -> pattern interrupts -> seamless loop).
- **viral-hooks**: First 1-3s three-layer hook architect (visual + verbal + on-screen text, creator frameworks).
- **viral-instagram-reels**: Instagram algorithm & distribution strategy (sends per reach, Trial Reels, captions SEO).
- **video-viral-director**: Brand style-memory manager (locks Brand, Target Style, Format, Topic before generation).
- **viral-short-form-reel-editor**: High-retention 9:16 vertical edit assembly & pacing.
- **video-script-storyboard-hook-architect**: Full script, frame-by-frame storyboard, B-roll list, graphic/SFX cue sheet.

## 2. End-to-End Video & Motion Direction
- **video-production-orchestrator**: Executive producer coordinating multi-skill video pipelines in studio order.
- **motion-video-director**: All-in-one local motion director (preflight, VO-first script, fast preview loop, local render).
- **video-shot-director**: Film-director camera language, 22 camera moves, and cinematic prompt direction.
- **video-still-to-film**: Turn still images into 2.5D/WebGL depth-parallax films.
- **video-style-sampling**: Produce a new episode in a proven explainer style.
- **video-lemo-opuscar**: Stylized code-generated short films (oil painting, watercolor, satellite briefing, teardown).

## 3. HyperFrames, Design & Code Video
- **hyperframes**: Core HyperFrames (HTML + GSAP -> video) render contract & work loop.
- **hyperframes-motion-reel**: Studio-grade (Behance/Awwwards) 120BPM/60fps motion graphics reels in HyperFrames.
- **hyperframes-cli**: CLI workflows (scaffold, preview, render, publish, recovery).
- **hyperframes-registry**: 450+ editable HyperFrames blocks, transitions, overlays, captions, charts.
- **remotion-to-hyperframes**: Port Remotion / Motion Canvas / Lottie / Three.js into HyperFrames.
- **video-hyperframes-to-after-effects**: Export HyperFrames projects to editable `.aep` files.
- **video-shotcraft**: Cinematic product/frontend videos with real page captures & Ink Press template.
- **figma**: Bring Figma frames, tokens, and components into HyperFrames.
- **media-use**: Fetch/generate/mix media assets for HyperFrames.
- **slideshow**: Live interactive HyperFrames presentations.
- **motion-graphics-kinetic-typo-studio**: 2D kinetic typography, frameless liquid glass UI cards (LTR & RTL Arabic).

## 4. 3D, Shaders, Physics & Programmatic Animation
- **social-3d-motion-studio**: Agency-grade 3D social loops, CGI product showcases, liquid glass/chrome.
- **video-mcp-for-blender**: Live Blender Python bridge via MCP.
- **video-manim**: Programmatic Python vector/math/explainer animations.
- **video-react-three-rapier**: Deterministic 3D rigid-body physics for R3F/Three.js.
- **video-threejs-*** (12 modules): `fundamentals`, `geometry`, `materials`, `lighting`, `textures`, `shaders`, `postprocessing`, `loaders`, `asset-pipeline`, `interaction`, `performance`, `react-three-fiber`.

## 5. Reverse-Engineering & Reference Analysis
- **video-reverse-any-video**: Rebuild any reference video into an editable HyperFrames project, frame-verified.
- **video-rea**: Shot-by-shot teardown (live vs AI vs 3D vs 2D, overlays, pacing, SFX cues).
- **video-watch**: Download, extract frames, and transcribe any video URL or local file.

## 6. Post-Production, Specialized Formats & AI Generation
- **cinematic-color-grading-finishing**: Scope-driven grading, skin tones, shot matching, glare control.
- **vfx-compositing-3d-integration**: Rotoscoping, keying, particle reveals, 3D plate integration.
- **commercial-ad-ugc-editor**: Paid social / UGC ads & multi-hook A/B packs.
- **documentary-brand-film-storyteller**: Founder stories, case studies, emotional contrast edits.
- **saas-product-explainer-promo**: SaaS demos, app teasers, event sizzle reels.
- **podcast-talking-head-repurposer**: Silence/filler cleanup, punch-ins, viral clip extraction.
- **youtube-long-form-retention-editor**: 16:9 YouTube essays, cold opens, chapter retention.
- **image-to-video-animator** & **text-to-video-director**: AI clip generation and still animation.

## 7. Audio, BGM & Real SFX
- **sound-design-audio-post-master**: Dialogue cleanup, vocal EQ pockets, ducking, LUFS mastering.
- **sfx-real-sfx**: Frame-accurate sound design using real recorded SFX libraries (never synthesized).
- **sfx-bgm-music**: Royalty-free BGM sourcing stored in `D:\Graphic Design\Projects\Assets for Antigravity\BGM`.
- **sfx-librosa**: Beat/onset/RMS extraction for beat-synced cuts and motion.

## 8. QA, Packaging & Delivery
- **video-qa-mastering-delivery-engineer**: Black/frozen frame checks, LUFS/true-peak audit, Rec.709, safe zones, SRT/VTT.
- **video-thumbnail-cover-packaging-studio**: High-CTR 16:9 thumbnails & 9:16 Reel cover frames.

## 9. Automation, Testing & Productivity
- **cua-driver**: Native OS GUI automation (Windows/macOS/Linux).
- **webapp-testing**: Playwright frontend testing and visual verification.
- **find-skills**: Discover and vet new agent skills from `skills.sh`.
- **grill-me**: Relentless design/plan stress-test interview.
- **focus-my-energy**, **generate-fresh-ideas**, **get-more-perspectives**, **match-my-writing-style**, **prep-for-meetings**: Personal productivity & writing voice skills (Gemini).
'''

written = []
for cp in [Path(r'C:\Users\amr22\.gemini\antigravity\SKILLS_CATALOG.md'), Path(r'D:\Graphic Design\Projects\Ektifa\videos\CRM tasks\Antigravity videos\SKILLS_CATALOG.md')]:
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(catalog_md, encoding='utf-8')
    written.append(str(cp))

print(json.dumps({'installed': installed, 'archived_duplicates': archived, 'catalogs_written': written, 'errors': errors}, ensure_ascii=True))
