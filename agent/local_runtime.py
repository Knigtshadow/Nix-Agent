"""Everything around the local model engine: where llama-server is, which model folders
exist on this PC, what Hugging Face offers, and what this PC can run.

Only the search words the user typed are sent to Hugging Face, never anything about them.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_DIR = ROOT / "runtime" / "llama.cpp"
HF = "https://huggingface.co"
RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=12"
UA = {"User-Agent": "orion-local-models/1.0"}
GB = 1024 ** 3
# people and teams who publish careful GGUF builds; the raw trending list is mostly re-uploads
PUBLISHERS = ("unsloth", "bartowski", "lmstudio-community", "ggml-org", "Qwen", "google", "ibm-granite", "mistralai")
_QUANTS = ("Q4_K_M", "Q5_K_M", "Q6_K", "Q4_K_S", "IQ4_XS", "Q3_K_M", "Q8_0")
_SKIP = re.compile(r"(^|[/_.-])(mmproj|imatrix|mtp|draft|dflash|eagle\d?|lora|embed|embedding|reranker|vocab)", re.I)
_PART = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
_REPO = re.compile(r"^[A-Za-z0-9][\w.-]*/[\w.-]+$")


# ------------------------------------------------------------------ runtime
def _lmstudio() -> Path:
    return Path.home() / ".lmstudio" / "extensions" / "backends"


def _version(folder: Path) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", folder.name.rsplit("-", 1)[-1])) or (0,)


def server_candidates() -> list[Path]:
    """llama-server programs already on this PC, best first."""
    found = sorted(RUNTIME_DIR.glob("*/llama-server.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
    builds = [p for p in _lmstudio().glob("llama.cpp-*/llama-server.exe") if vendor_dirs(p)]

    def rank(p: Path) -> tuple:
        name = p.parent.name
        return ("cuda12" in name, "cuda" in name, "vulkan" in name, _version(p.parent))

    return found + sorted(builds, key=rank, reverse=True)


def vendor_dirs(binary: Path) -> list[str]:
    """Folders with the libraries an LM Studio build needs beside its own."""
    manifest = Path(binary).parent / "backend-manifest.json"
    try:
        names = json.loads(manifest.read_text(encoding="utf-8")).get("vendor_lib_package_names") or []
    except (OSError, ValueError):
        return []
    dirs = [_lmstudio() / "vendor" / str(n) for n in names]
    return [str(d) for d in dirs if d.is_dir()]


def environment(binary: str) -> dict[str, str]:
    folder = str(Path(binary).parent)
    return {**os.environ, "PATH": os.pathsep.join([folder, *vendor_dirs(Path(binary)), os.environ.get("PATH", "")])}


def model_dirs() -> list[Path]:
    """Model folders other apps on this PC already use (LM Studio follows links to them)."""
    base = Path.home() / ".lmstudio" / "models"
    return [base] if base.is_dir() else []


def gguf_files(folder: Path, depth: int = 4) -> list[Path]:
    """Chat models below a folder, following links, without projector and draft files."""
    out: list[Path] = []
    seen: set[str] = set()
    stack = [(folder, 0)]
    while stack:
        here, level = stack.pop()
        try:
            real = os.path.normcase(str(here.resolve()))
            entries = sorted(here.iterdir()) if real not in seen else []
        except OSError:
            continue
        seen.add(real)
        for entry in entries:
            if entry.is_dir():
                if level < depth:
                    stack.append((entry, level + 1))
            elif entry.suffix.lower() == ".gguf" and not _SKIP.search(entry.name):
                part = _PART.search(entry.name)
                if not part or int(part.group(1)) == 1:
                    out.append(entry)
    return sorted(out, key=lambda p: p.name.lower())


# ------------------------------------------------------------------ this PC
def ram_bytes() -> int:
    if os.name != "nt":
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ax")]

    s = Status()
    s.length = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return int(s.total)


def fit(size: int, vram: int, ram: int) -> tuple[str, str]:
    """(level, words) for a model file of `size` bytes. The context needs room beside the file."""
    need = size + int(1.1 * GB)
    if vram and need <= vram:
        return "gpu", "Runs fully on your graphics card"
    if vram and need <= vram + ram * 0.45:
        return "split", "Fits, but part of it runs on the processor, so it is slower"
    if not vram and need <= ram * 0.6:
        return "cpu", "Runs on the processor"
    return "no", "Too large for this PC"


# ------------------------------------------------------------------ Hugging Face
_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def _get(url: str, ttl: float = 1800.0) -> Any:
    with _cache_lock:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    with _cache_lock:
        if len(_cache) > 400:
            _cache.clear()
        _cache[url] = (time.time(), data)
    return data


def _query(**extra: str) -> list[dict]:
    params = [("filter", "gguf"), ("sort", "downloads"), ("direction", "-1")] + list(extra.items())
    params += [("expand[]", k) for k in ("downloads", "likes", "gguf", "gated", "lastModified", "pipeline_tag")]
    rows = _get(f"{HF}/api/models?{urllib.parse.urlencode(params)}")
    return [r for r in rows if isinstance(r, dict) and _REPO.match(str(r.get("id") or ""))]


def files(repo: str) -> list[dict]:
    """The single-file GGUF builds in a repository, with size and checksum."""
    if not _REPO.match(repo):
        raise ValueError("That is not a Hugging Face model name")
    out = []
    for f in _get(f"{HF}/api/models/{repo}/tree/main"):
        path = str(f.get("path") or "")
        if path.lower().endswith(".gguf") and "/" not in path and not _SKIP.search(path) and not _PART.search(path):
            lfs = f.get("lfs") or {}
            out.append({"file": path, "size": int(lfs.get("size") or f.get("size") or 0), "sha256": str(lfs.get("oid") or "")})
    return out


def best_file(options: list[dict], vram: int, ram: int) -> dict | None:
    """The build with the best quality that still fits: 4-bit medium first, as most people run."""
    def rank(o: dict) -> tuple:
        level = fit(o["size"], vram, ram)[0]
        quant = next((i for i, q in enumerate(_QUANTS) if re.search(rf"(^|[._-]){q}\b", o["file"], re.I)), len(_QUANTS))
        return ({"gpu": 0, "cpu": 0, "split": 1, "no": 2}[level], quant, o["size"])

    # 1- and 2-bit builds fit almost anywhere but answer badly: a smaller model at 4 bits is better
    usable = [o for o in options if o["size"] > 200 * 1024 ** 2 and not re.search(r"[._-]I?Q[12]_", o["file"], re.I)]
    ranked = sorted(usable, key=rank)
    return ranked[0] if ranked else None


def _describe(row: dict, vram: int, ram: int) -> dict | None:
    try:
        pick = best_file(files(row["id"]), vram, ram)
    except Exception:  # noqa: BLE001 - one unreadable repository must not empty the list
        return None
    if not pick:
        return None
    meta = row.get("gguf") or {}
    level, words = fit(pick["size"], vram, ram)
    owner, name = row["id"].split("/", 1)
    return {
        "repo": row["id"], "publisher": owner, "name": re.sub(r"[-_]?GGUF$", "", name, flags=re.I).replace("_", " "),
        "file": pick["file"], "size": pick["size"], "size_gb": round(pick["size"] / GB, 1),
        "fit": level, "fit_text": words, "tools": "tools" in str(meta.get("chat_template") or ""),
        "context": int(meta.get("context_length") or 0), "downloads": int(row.get("downloads") or 0),
        "likes": int(row.get("likes") or 0), "updated": str(row.get("lastModified") or "")[:10],
        "url": f"{HF}/{row['id']}",
    }


def _family(name: str) -> str:
    """Several publishers build the same model: compare the names without build details."""
    base = re.sub(r"^(google|qwen|nvidia|mistralai|ibm|meta)[ _-]", "", name.lower())
    return re.sub(r"[^a-z0-9.]+", "", re.sub(r"(gguf|qat|ud|it|instruct|chat|q\d[ _]\d|q\d\w*)\b", "", base))


def suggest(vram: int, ram: int, words: str = "", limit: int = 12) -> list[dict]:
    """Models worth downloading. Without words: tool-using ones from known publishers that fit here."""
    words = " ".join(str(words or "").split())[:80]
    if words:
        rows = _query(search=words, limit="24")
    else:
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(_query, author=a, limit="14") for a in PUBLISHERS]
        rows, failed = [], None
        for job in jobs:
            try:
                rows += job.result()
            except Exception as exc:  # noqa: BLE001
                failed = exc
        if not rows and failed:
            raise failed
    rows = [r for r in rows if not r.get("gated") and not _SKIP.search(r["id"])
            and str((r.get("gguf") or {}).get("architecture") or "") not in ("clip", "bert", "nomic-bert")]
    if not words:
        rows = [r for r in rows if "tools" in str((r.get("gguf") or {}).get("chat_template") or "")]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        found = [d for d in pool.map(lambda r: _describe(r, vram, ram), rows) if d]
    if words:
        return sorted(found, key=lambda d: (d["fit"] == "no", -d["downloads"]))[:limit]
    # newest first among what runs well, the larger of two equal ones, each model once
    found = [d for d in found if d["fit"] in ("gpu", "cpu")] or [d for d in found if d["fit"] == "split"]
    newest = max((d["updated"][:4] for d in found), default="")
    found.sort(key=lambda d: (d["updated"][:4] == newest, d["size"] > 2 * GB, d["downloads"]), reverse=True)
    out, seen = [], set()
    for d in found:
        key = _family(d["name"])
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out[:limit]


# ------------------------------------------------------------------ installing the runtime
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def runtime_assets(nvidia: bool) -> dict:
    """The official llama.cpp build for this PC: its version and the files to download."""
    # not every release carries Windows builds: take the newest one that does
    release, assets = {}, {}
    for release in _get(RELEASES, ttl=600):
        assets = {str(a.get("name")): a for a in release.get("assets") or []}
        if any(re.search(r"^llama-.*-bin-win-vulkan-x64\.zip$", n) for n in assets):
            break
    wanted: list[str] = []
    if nvidia:
        cuda = sorted((n for n in assets if re.search(r"^llama-.*-bin-win-cuda-12[\d.]*-x64\.zip$", n)), reverse=True)
        libs = sorted((n for n in assets if re.search(r"^cudart-.*-win-cuda-12[\d.]*-x64\.zip$", n)), reverse=True)
        wanted = cuda[:1] + libs[:1] if cuda and libs else []
    if not wanted:
        wanted = [n for n in assets if re.search(r"^llama-.*-bin-win-vulkan-x64\.zip$", n)][:1]
    if not wanted:
        raise RuntimeError("This llama.cpp release has no build for this PC")
    picked = [{"name": n, "url": assets[n]["browser_download_url"], "size": int(assets[n].get("size") or 0),
               "sha256": str(assets[n].get("digest") or "").removeprefix("sha256:")} for n in wanted]
    if any(not a["sha256"] for a in picked):
        raise RuntimeError("The release lists no checksum, so the download could not be checked")
    return {"version": str(release.get("tag_name") or "latest"), "assets": picked}


def unpack(archive: Path, target: Path) -> None:
    """Unzip flat into `target`; a name that points outside is refused."""
    root = target.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            dest = (root / info.filename).resolve()
            if not dest.is_relative_to(root):
                raise ValueError(f"unsafe name in archive: {info.filename}")
            with z.open(info) as src, open(root / dest.name, "wb") as out:
                shutil.copyfileobj(src, out)


def install(nvidia: bool, fetch: Callable[[dict, Path], None]) -> str:
    """Download, check and unpack the official build. `fetch(asset, path)` does the download."""
    plan = runtime_assets(nvidia)
    version = re.sub(r"[^\w.-]", "", plan["version"]) or "latest"
    work, final = RUNTIME_DIR / f"{version}.part", RUNTIME_DIR / version
    if (final / "llama-server.exe").is_file():
        return str(final / "llama-server.exe")
    work.mkdir(parents=True, exist_ok=True)
    for asset in plan["assets"]:
        archive = RUNTIME_DIR / asset["name"]
        fetch(asset, archive)
        if sha256(archive) != asset["sha256"].lower():
            archive.unlink(missing_ok=True)
            raise RuntimeError(f"{asset['name']} did not match its checksum and was not used")
        unpack(archive, work)
        archive.unlink()
    if not (work / "llama-server.exe").is_file():
        raise RuntimeError("The download holds no llama-server")
    work.rename(final)
    return str(final / "llama-server.exe")


def die_with_orion(proc) -> object | None:
    """Tie a child to this process, so a crash or a forced stop of Orion never leaves a model in video memory.

    Keep the returned handle for as long as the child should live.
    """
    if os.name != "nt":
        return None
    import ctypes
    try:
        try:
            import win_job_sandbox as jobs
        except ImportError:
            from agent import win_job_sandbox as jobs
        kernel = jobs._kernel32
        job = kernel.CreateJobObjectW(None, None)
        info = jobs._JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = jobs.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel.SetInformationJobObject(job, jobs.JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info))
        return job if kernel.AssignProcessToJobObject(job, int(proc._handle)) else None
    except Exception:  # noqa: BLE001 - containment is a safety net, not a requirement
        return None


def clear_port(port: int) -> str:
    """Make sure nothing answers on the model port. Returns "" or the reason it cannot be used.

    Windows lets a second llama-server bind a port that is already taken, and requests then go to
    either one. Only a llama-server whose own parent is gone is stopped; anything else is left alone.
    """
    import socket
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", int(port))) != 0:
            return ""
    try:
        import psutil
    except ImportError:
        return f"Port {port} is already in use by another program."
    owners = {c.pid for c in psutil.net_connections("tcp")
              if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == int(port) and c.pid}
    for pid in owners:
        try:
            owner = psutil.Process(pid)
            name, args = owner.name().lower(), owner.cmdline()
            if not name.startswith("llama-server") or str(port) not in args:
                return f"Port {port} is already in use by {owner.name()}."
            if owner.parent() is not None:
                return "Another copy of Orion is running a local model. Stop that model first."
            owner.terminate()
            owner.wait(10)
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, psutil.TimeoutExpired):
            return f"Port {port} is already in use, and the program using it could not be closed."
    return ""
