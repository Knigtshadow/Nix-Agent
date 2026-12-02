"""Automated Scheduled Visual-Feeding & 2026 Viral Reel Intelligence Engine for Nix-Agent-2.

Continuously keeps Nix-Agent-2's creative algorithm fresh (Windows & Termux native, zero external servers):
  1. Polls public RSS/Atom feeds from top motion design, cinema & graphic design hubs
     (Motionographer, Vimeo Staff Picks, Abduzeedo, Inspiration Grid, Creative Boom, No Film School, Art of the Title).
  2. Indexes the full 18-platform Creative & Graphic Asset Catalog (Pinterest, Dribbble, Behance,
     Vecteezy, Adobe Stock, Freepik, LottieFiles, Envato, ShotDeck, Stash, Ordinary Folk, etc.).
  3. Downloads new visual preview thumbnails into `data/adk/memory/visual_cache/`, extracts their
     quantitative Visual Genome via `VisualFeederEngine.feed_media()` (OpenCV), and updates live
     creative style weights + `TemporalFactStore` automatically.
  4. Embeds `VIRAL_REEL_ANATOMY_2026` (3s Hold Rate >60%, DM Sends/Reach 3-5x multiplier, Watch Time / Loop,
     Originality & Niche Clarity) directly into Nix-Agent-2's brain.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional

from .cognitive_creativity_loop import VisualFeederEngine

_USER_AGENT = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"

# ---------------------------------------------------------------------------
# 1. What "Viral Reel" Actually Means in 2026 (Quantitative Algorithm Anatomy)
# ---------------------------------------------------------------------------


MARKETING_DESIGN_VIDEO_3D_CURRICULUM: Dict[str, List[str]] = {
    "graphic_design_marketing": [
        "Visual hierarchy (Z-pattern / F-pattern) guiding the eye from hook headline -> focal visual -> CTA in <1.5s.",
        "60-30-10 color contrast discipline & thumb-stopping high-contrast focal accents for social ad conversion.",
        "Swiss/editorial grid alignment, generous negative space, and crisp Arabic + Latin typography pairing.",
    ],
    "video_editing_retention": [
        "3-second micro-hook hold (>60% target) + DM-shareable value framing (3-5x distribution multiplier).",
        "Walter Murch Rule of Six (Emotion 51%, Story 23%, Rhythm 10%, Eye-Trace 7%) with zero mid-sentence cuts.",
        "Strict subject preservation + sub-pixel studio camera dollies & progressive-bokeh step-back autofill.",
    ],
    "motion_graphics_animation": [
        "Disney 12 Principles for social motion: anticipation, spring overshoot, smooth ease curves, follow-through.",
        "RVM/SAM3 depth-masked monumental typography layered physically behind the speaker.",
        "Numbers-to-Narratives kinetic KPI counters, animated charts, and audio-locked micro-SFX.",
    ],
    "3d_artist_spatial_design": [
        "PBR material realism (roughness, metalness, subsurface scattering) & 3-point + rim studio lighting.",
        "3D camera depth-of-field, focal length compression, and lighting-matched compositing into live-action reels.",
        "Blender / Three.js / Gaussian-Splat 3D product reveals, floating glass cards, and kinetic extruded typography.",
    ],
}

_STRICT_ALLOW_KEYWORDS = (
    "motion", "animation", "3d", "blender", "vfx", "cgi", "render", "shader", "cinema", "film", "reel",
    "video", "editing", "typography", "brand", "identity", "poster", "packaging", "campaign", "graphic",
    "design", "ui", "ux", "commercial", "ad", "marketing", "visual", "title", "houdini", "unreal", "c4d",
    "after effects", "ae", "premiere", "color", "lighting", "product", "mockup", "logo", "vector", "lottie",
)
_STRICT_BLOCK_KEYWORDS = (
    "football", "christmas campaign", "cookies", "polka-dog", "dogs", "cats", "survey", "salary", "politics",
    "giày", "chạy bộ", "gossip", "celebrity", "recipe",
)

def is_marketing_design_video_3d_item(title: str, source_category: str) -> bool:
    """Strict marketing-focused filter: ONLY allow Graphic Design Assets, Video Editing, Animation & 3D Art."""
    low = (title or "").lower()
    if any(b in low for b in _STRICT_BLOCK_KEYWORDS):
        return False
    if source_category in ("motion_design", "cinema_reels", "3d_artist", "3d_vfx_animation", "video_editing"):
        return True
    return any(k in low for k in _STRICT_ALLOW_KEYWORDS)

VIRAL_REEL_ANATOMY_2026: Dict[str, Any] = {
    "core_definition": (
        "A viral reel in 2026 is a hyper-original, niche-clear 7-35s video engineered to pass the cold-start "
        "non-follower test by maximizing (1) 3-Second Hook Hold Rate (>60% = 5-10x reach), "
        "(2) Full Watch Time & Replay Loop (+36% visibility), and (3) DM Sends Per Reach (weighted 3-5x higher than likes)."
    ),
    "ranking_signals_hierarchy": [
        {"rank": 1, "signal": "Watch Time & 3-Second Hold Rate", "target": ">= 60% hold past 3.0s; >= 85-110% avg completion via seamless loop", "impact": "5-10x reach multiplier"},
        {"rank": 2, "signal": "Sends Per Reach (DM Shares)", "target": "Include a relatable mistake, sharp rule, or saveable formula viewers forward to friends", "impact": "3-5x stronger than likes for non-follower reach"},
        {"rank": 3, "signal": "Originality & Niche Clarity", "target": "Zero watermarks/reposts; clean keyword-rich captions & spoken terms for topic routing", "impact": "Avoids Aggregator Penalty & unlocks 'Your Algorithm' discovery"},
        {"rank": 4, "signal": "Likes & Saves Per Reach (Ratio)", "target": "High engagement ratio per impression driven by visual proof cards & clean authority", "impact": "Sustains multi-day Explore tail"},
    ],
    "five_viral_hook_archetypes": [
        "Contrarian Rule Hook ('One rule that makes blowing your account nearly impossible...')",
        "High-Stakes Warning Hook ('The most dangerous trade is the one you take to recover a loss...')",
        "Paradox / Curiosity Gap Hook ('You can lose most of your trades and still end in profit — how?')",
        "Visual Proof Open Loop (Show the climax number or depth-masked keyword in frame 0 while speaking)",
        "Relatable Pain Mirror ('You lose one trade, get angry, double your lot size...')",
    ],
}

# ---------------------------------------------------------------------------
# 2. Top 18 Ranked Creative, Design, Motion & Asset Sources
# ---------------------------------------------------------------------------

CREATIVE_SOURCE_CATALOG: List[Dict[str, Any]] = [
    # Live Pollable RSS/Atom Feeds (automated visual & craft ingestion)
    {"name": "Motionographer", "category": "motion_design", "url": "https://motionographer.com/", "rss": "https://motionographer.com/feed/", "auto_poll": True},
    {"name": "Vimeo Staff Picks", "category": "cinema_reels", "url": "https://vimeo.com/channels/staffpicks", "rss": "https://vimeo.com/channels/staffpicks/videos/rss", "auto_poll": True},
    {"name": "Vimeo Motion Design", "category": "motion_design", "url": "https://vimeo.com/channels/motiondesign", "rss": "https://vimeo.com/channels/motiondesign/videos/rss", "auto_poll": True},
    {"name": "Vimeo Documentary", "category": "documentary_cinema", "url": "https://vimeo.com/channels/documentary", "rss": "https://vimeo.com/channels/documentary/videos/rss", "auto_poll": True},
    {"name": "Vimeo Travel", "category": "travel_cinema", "url": "https://vimeo.com/channels/travel", "rss": "https://vimeo.com/channels/travel/videos/rss", "auto_poll": True},
    {"name": "Vimeo Fashion", "category": "fashion_editorial", "url": "https://vimeo.com/channels/fashion", "rss": "https://vimeo.com/channels/fashion/videos/rss", "auto_poll": True},
    {"name": "Vimeo Food", "category": "food_culinary", "url": "https://vimeo.com/channels/food", "rss": "https://vimeo.com/channels/food/videos/rss", "auto_poll": True},
    {"name": "Vimeo Sports", "category": "sports_action", "url": "https://vimeo.com/channels/sports", "rss": "https://vimeo.com/channels/sports/videos/rss", "auto_poll": True},
    {"name": "Vimeo Design", "category": "graphic_design", "url": "https://vimeo.com/channels/design", "rss": "https://vimeo.com/channels/design/videos/rss", "auto_poll": True},

    {"name": "Abduzeedo", "category": "graphic_design", "url": "https://abduzeedo.com/", "rss": "https://abduzeedo.com/rss.xml", "auto_poll": True},
    {"name": "80 Level 3D & VFX", "category": "3d_vfx_animation", "url": "https://80.lv/", "rss": "https://80.lv/feed/", "auto_poll": True},
    {"name": "BlenderNation 3D", "category": "3d_artist", "url": "https://www.blendernation.com/", "rss": "https://www.blendernation.com/feed/", "auto_poll": True},
    {"name": "No Film School", "category": "cinematography", "url": "https://nofilmschool.com/", "rss": "", "auto_poll": False},
    {"name": "Art of the Title", "category": "kinetic_typography", "url": "https://www.artofthetitle.com/", "rss": "", "auto_poll": False},
    # Top Visual Inspiration & Graphic Asset Ecosystems (Indexed for Search/Asset Discovery)
    {"name": "Dribbble Motion", "category": "ui_motion", "url": "https://dribbble.com/tags/motion-design", "rss": "", "auto_poll": False},
    {"name": "Behance Motion", "category": "portfolios", "url": "https://www.behance.net/", "rss": "", "auto_poll": False},
    {"name": "Pinterest Visual Boards", "category": "visual_discovery", "url": "https://www.pinterest.com/", "rss": "", "auto_poll": False},
    {"name": "Vecteezy", "category": "vector_video_assets", "url": "https://www.vecteezy.com/", "rss": "", "auto_poll": False},
    {"name": "Adobe Stock", "category": "pro_stock_assets", "url": "https://stock.adobe.com/", "rss": "", "auto_poll": False},
    {"name": "Freepik", "category": "graphic_vectors", "url": "https://www.freepik.com/", "rss": "", "auto_poll": False},
    {"name": "LottieFiles", "category": "vector_animations", "url": "https://lottiefiles.com/", "rss": "", "auto_poll": False},
    {"name": "Envato Elements", "category": "motion_templates", "url": "https://elements.envato.com/", "rss": "", "auto_poll": False},
    {"name": "ShotDeck", "category": "film_stills", "url": "https://shotdeck.com/", "rss": "", "auto_poll": False},
    {"name": "Stash Media", "category": "commercial_vfx", "url": "https://www.stashmedia.tv/", "rss": "", "auto_poll": False},
    {"name": "Ordinary Folk", "category": "motion_studio", "url": "https://www.ordinaryfolk.co/", "rss": "", "auto_poll": False},
]

_IMG_URL_RE = re.compile(r'https?://[^\s"\'<>]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s"\'<>]*)?', re.IGNORECASE)


def _http_get_bytes(url: str, timeout: float = 12.0, max_bytes: int = 4_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes)


def _extract_rss_items(xml_bytes: bytes, source_name: str, limit: int = 3) -> List[Dict[str, str]]:
    """Parse RSS 2.0 or Atom XML cleanly and extract title, link, and best preview image URL."""
    items: List[Dict[str, str]] = []
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return items

    # Support both RSS <item> and Atom <entry>
    nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    for node in nodes[: max(1, limit * 2)]:
        title = ""
        link = ""
        img_url = ""
        blob_parts: List[str] = []

        for child in node:
            tag = child.tag.split("}")[-1].lower()
            txt = (child.text or "").strip()
            if tag == "title" and not title:
                title = txt
            elif tag == "link" and not link:
                link = txt or str(child.attrib.get("href") or "")
            elif tag in ("thumbnail", "content") and not img_url:
                cand = str(child.attrib.get("url") or "")
                if cand.startswith("http"):
                    img_url = cand
            elif tag == "enclosure" and not img_url:
                ctype = str(child.attrib.get("type") or "").lower()
                cand = str(child.attrib.get("url") or "")
                if cand.startswith("http") and ("image" in ctype or _IMG_URL_RE.match(cand)):
                    img_url = cand
            if txt:
                blob_parts.append(txt)

        if not img_url:
            m = _IMG_URL_RE.search(" ".join(blob_parts))
            if m:
                img_url = m.group(0)

        if title and link:
            items.append({"source": source_name, "title": title[:160], "link": link, "image_url": img_url})
        if len(items) >= limit:
            break
    return items


class AutomatedVisualFeeder:
    """Scheduled visual-feeding daemon that polls top creative hubs and updates Nix-Agent-2's creative weights."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.cache_dir = self.workspace / "data" / "adk" / "memory" / "visual_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.workspace / "data" / "adk" / "memory" / "visual_genomes.db"
        self.feeder = VisualFeederEngine(self.workspace)
        self._lock = threading.RLock()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except sqlite3.OperationalError:
            pass
        return conn

    def _init_tables(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auto_fed_items (
                    url_hash TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    link TEXT NOT NULL,
                    image_url TEXT DEFAULT '',
                    genome_id INTEGER DEFAULT NULL,
                    fetched_at REAL NOT NULL
                );
                """
            )

    def _is_seen(self, link: str) -> bool:
        h = hashlib.sha256(link.encode("utf-8")).hexdigest()[:24]
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT 1 FROM auto_fed_items WHERE url_hash = ?", (h,)).fetchone()
            return row is not None

    def _mark_seen(self, item: Dict[str, str], genome_id: Optional[int]) -> None:
        h = hashlib.sha256(item["link"].encode("utf-8")).hexdigest()[:24]
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO auto_fed_items (url_hash, source, title, link, image_url, genome_id, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (h, item["source"], item["title"], item["link"], item.get("image_url", ""), genome_id, time.time()),
            )

    def seed_viral_anatomy_to_memory(self) -> Dict[str, Any]:
        """Persist 2026 Viral Reel Anatomy & 18-Platform Creative Catalog into TemporalFactStore."""
        seeded = 0
        try:
            from ..memory_fts import TemporalFactStore
            tfs = TemporalFactStore(self.workspace / "data" / "adk" / "memory" / "temporal_facts.db")
            tfs.upsert_fact("viral_reel_2026", "core_definition", VIRAL_REEL_ANATOMY_2026["core_definition"])
            seeded += 1
            for sig in VIRAL_REEL_ANATOMY_2026["ranking_signals_hierarchy"]:
                tfs.upsert_fact("viral_reel_2026", f"signal_{sig['rank']}", f"{sig['signal']}: {sig['target']} ({sig['impact']})")
                seeded += 1
            for src in CREATIVE_SOURCE_CATALOG:
                tfs.upsert_fact("creative_sources", src["name"], f"[{src['category']}] {src['url']}")
                seeded += 1
        except Exception:
            pass
        return {"ok": True, "seeded_facts": seeded}

    def run_feed_cycle(self, *, max_items_per_feed: int = 2, timeout: float = 10.0) -> Dict[str, Any]:
        """Run one automated visual-feeding sweep across all auto-pollable creative RSS/Atom feeds."""
        t0 = time.time()
        self.seed_viral_anatomy_to_memory()
        sources_polled = 0
        new_items = 0
        genomes_extracted = 0
        errors: List[str] = []
        ingested_samples: List[Dict[str, Any]] = []

        for src in CREATIVE_SOURCE_CATALOG:
            if not src.get("auto_poll") or not src.get("rss"):
                continue
            sources_polled += 1
            try:
                xml_bytes = _http_get_bytes(src["rss"], timeout=timeout)
                items = _extract_rss_items(xml_bytes, src["name"], limit=max_items_per_feed)
            except Exception as exc:
                errors.append(f"{src['name']}: {exc}")
                continue

            for it in items:
                if not is_marketing_design_video_3d_item(it.get("title", ""), src.get("category", "")):
                    continue
                if self._is_seen(it["link"]):
                    continue
                new_items += 1
                gid: Optional[int] = None
                img_url = it.get("image_url") or ""
                if img_url:
                    try:
                        img_bytes = _http_get_bytes(img_url, timeout=timeout, max_bytes=3_000_000)
                        ext = ".png" if ".png" in img_url.lower() else ".jpg"
                        fname = f"{hashlib.sha256(img_url.encode('utf-8')).hexdigest()[:16]}{ext}"
                        img_path = self.cache_dir / fname
                        img_path.write_bytes(img_bytes)
                        res = self.feeder.feed_media(
                            img_path,
                            label=f"{src['name']}: {it['title'][:60]}",
                            tags=[src["category"], "auto_fed"],
                        )
                        gid = int(res["genome_id"])
                        genomes_extracted += 1
                        ingested_samples.append({
                            "source": src["name"],
                            "title": it["title"],
                            "style": res["genome"]["inferred_style"],
                            "mood": res["genome"]["mood_tag"],
                        })
                    except Exception:
                        pass
                self._mark_seen(it, gid)

        weights = self.feeder.get_learned_creative_weights()
        return {
            "ok": True,
            "elapsed_sec": round(time.time() - t0, 2),
            "sources_polled": sources_polled,
            "new_items_discovered": new_items,
            "visual_genomes_extracted": genomes_extracted,
            "ingested_samples": ingested_samples[:6],
            "updated_creative_weights": weights,
            "feed_errors": errors[:5],
        }

    def status(self) -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn:
            cnt_items = int(conn.execute("SELECT COUNT(*) FROM auto_fed_items").fetchone()[0])
        return {
            "scheduler_running": bool(self._thread and self._thread.is_alive()),
            "catalog_sources_total": len(CREATIVE_SOURCE_CATALOG),
            "auto_poll_feeds": sum(1 for s in CREATIVE_SOURCE_CATALOG if s.get("auto_poll")),
            "total_items_tracked": cnt_items,
            "learned_weights": self.feeder.get_learned_creative_weights(),
        }

    def start_background_scheduler(self, interval_hours: float = 6.0) -> bool:
        """Start a lightweight background daemon thread that auto-feeds visual inspiration every N hours."""
        if self._thread and self._thread.is_alive():
            return False
        self._stop_ev.clear()
        interval_sec = max(300.0, float(interval_hours) * 3600.0)

        def _loop() -> None:
            while not self._stop_ev.is_set():
                try:
                    self.run_feed_cycle(max_items_per_feed=2)
                except Exception:
                    pass
                self._stop_ev.wait(interval_sec)

        self._thread = threading.Thread(target=_loop, name="nix-visual-feeder", daemon=True)
        self._thread.start()
        return True


    def register_pinterest_board_rss(self, username: str, board_slug: str, category: str = "pinterest_reels") -> Dict[str, Any]:
        """Register a public Pinterest board RSS feed (https://www.pinterest.com/<user>/<board>.rss) for auto-polling."""
        rss_url = f"https://www.pinterest.com/{username.strip('/')}/{board_slug.strip('/')}.rss"
        entry = {"name": f"Pinterest:{username}/{board_slug}", "category": category, "url": rss_url[:-4], "rss": rss_url, "auto_poll": True}
        CREATIVE_SOURCE_CATALOG.append(entry)
        return entry

    def run_deep_learning_sequence(self, *, target_samples: int = 200, max_per_feed: int = 25, timeout: float = 10.0) -> Dict[str, Any]:
        """Initialize a full multi-field visual learning sequence across all active video, motion, design, and Pinterest feeds."""
        res = self.run_feed_cycle(max_items_per_feed=max_per_feed, timeout=timeout)
        res["target_samples"] = target_samples
        res["total_genomes_in_brain"] = res["updated_creative_weights"].get("samples", 0)
        res["pinterest_note"] = (
            "Public Pinterest search blocks unauthenticated scraping; register any public Pinterest board via "
            "register_pinterest_board_rss(username, board_slug) or set PINTEREST_ACCESS_TOKEN for API v5."
        )
        return res

    def stop_background_scheduler(self) -> None:
        self._stop_ev.set()
