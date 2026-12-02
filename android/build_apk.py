#!/usr/bin/env python3
"""Build and sign the native Nix Agent Android APK (Nix-Agent.apk)."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import urllib.request
import zipfile

ANDROID_DIR = pathlib.Path(__file__).resolve().parent
APP_ROOT = ANDROID_DIR.parent
CACHE_DIR = pathlib.Path.home() / ".cache" / "nix-android-sdk"
BUILD_DIR = pathlib.Path("/tmp/nix_apk_build")

# Official Google Android SDK Platform 34 (for android.jar) and R8/D8 (pure Java DEX compiler)
PLATFORM_34_URL = "https://dl.google.com/android/repository/platform-34-ext7_r02.zip"
R8_JAR_URL = "https://dl.google.com/dl/android/maven2/com/android/tools/r8/8.5.35/r8-8.5.35.jar"


def ensure_sdk_jars() -> tuple[pathlib.Path, pathlib.Path]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    android_jar = CACHE_DIR / "android-34.jar"
    r8_jar = CACHE_DIR / "r8.jar"

    if not r8_jar.is_file() or r8_jar.stat().st_size < 1_000_000:
        print(f"Downloading D8/R8 compiler -> {r8_jar} ...")
        urllib.request.urlretrieve(R8_JAR_URL, r8_jar)
        print(f"  r8.jar ready ({r8_jar.stat().st_size // 1024} KB)")

    if not android_jar.is_file() or android_jar.stat().st_size < 1_000_000:
        plat_zip = CACHE_DIR / "platform-34.zip"
        print(f"Downloading Android API 34 platform (for android.jar) -> {plat_zip} ...")
        urllib.request.urlretrieve(PLATFORM_34_URL, plat_zip)
        with zipfile.ZipFile(plat_zip, "r") as zf:
            jar_entry = next(n for n in zf.namelist() if n.endswith("/android.jar") or n == "android.jar")
            with zf.open(jar_entry) as src, open(android_jar, "wb") as dst:
                shutil.copyfileobj(src, dst)
        plat_zip.unlink(missing_ok=True)
        print(f"  android-34.jar ready ({android_jar.stat().st_size // 1024} KB)")

    return android_jar, r8_jar


def run(cmd: list[str], cwd: pathlib.Path | None = None) -> None:
    print("+", " ".join(cmd))
    # Windows batch entry points (apksigner.bat) cannot be spawned directly
    # by CreateProcess; route them through cmd.exe.
    if os.name == "nt" and cmd:
        exe = shutil.which(str(cmd[0])) or ""
        if exe.lower().endswith((".bat", ".cmd")):
            subprocess.run(["cmd", "/c", subprocess.list2cmdline(cmd)],
                           cwd=str(cwd) if cwd else None, check=True)
            return
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def main() -> None:
    android_jar, r8_jar = ensure_sdk_jars()

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    gen_dir = BUILD_DIR / "gen"
    obj_dir = BUILD_DIR / "obj"
    dex_dir = BUILD_DIR / "dex"
    res_dir = BUILD_DIR / "res"
    assets_dir = BUILD_DIR / "assets"
    for d in (gen_dir, obj_dir, dex_dir, res_dir / "drawable", res_dir / "values", assets_dir / "assets" / "vendor", assets_dir / "assets" / "fonts"):
        d.mkdir(parents=True, exist_ok=True)

    # Copy resources & embedded UI assets
    shutil.copy2(ANDROID_DIR / "res" / "values" / "styles.xml", res_dir / "values" / "styles.xml")
    shutil.copy2(APP_ROOT / "assets" / "nix-logo-mark.png", res_dir / "drawable" / "ic_launcher.png")
    shutil.copy2(APP_ROOT / "nix_ui.html", assets_dir / "nix_ui.html")
    shutil.copy2(APP_ROOT / "assets" / "vendor" / "three.min.js", assets_dir / "assets" / "vendor" / "three.min.js")
    for fn in (APP_ROOT / "assets" / "fonts").glob("*.woff"):
        shutil.copy2(fn, assets_dir / "assets" / "fonts" / fn.name)

    manifest = ANDROID_DIR / "AndroidManifest.xml"
    # Auto-bump android:versionCode on every build so Android upgrades smoothly
    import re as _re
    man_txt = manifest.read_text(encoding="utf-8")
    m_vc = _re.search(r'android:versionCode="(\d+)"', man_txt)
    if m_vc:
        new_vc = int(m_vc.group(1)) + 1
        man_txt = _re.sub(r'android:versionCode="\d+"', f'android:versionCode="{new_vc}"', man_txt, count=1)
        man_txt = _re.sub(r'android:versionName="[^"]+"', f'android:versionName="2.9.{new_vc}"', man_txt, count=1)
        manifest.write_text(man_txt, encoding="utf-8")
        print(f"Bumped AndroidManifest versionCode -> {new_vc} (2.9.{new_vc})")

    # 1. Generate R.java
    run([
        "aapt", "package", "-f", "-m",
        "-J", str(gen_dir),
        "-M", str(manifest),
        "-S", str(res_dir),
        "-I", str(android_jar),
    ])

    # 2. Compile Java sources
    java_sources = [str(p) for p in (ANDROID_DIR / "src").rglob("*.java")] + [str(p) for p in gen_dir.rglob("*.java")]
    run([
        "javac", "--release", "11",
        "-classpath", str(android_jar),
        "-d", str(obj_dir),
        *java_sources,
    ])

    # 3. Convert .class files to Dalvik classes.dex via D8
    class_files = [str(p) for p in obj_dir.rglob("*.class")]
    run([
        "java", "-cp", str(r8_jar), "com.android.tools.r8.D8",
        "--min-api", "24",
        "--lib", str(android_jar),
        "--output", str(dex_dir),
        *class_files,
    ])

    # 4. Package resources + assets into unaligned APK, then add classes.dex
    unaligned_apk = BUILD_DIR / "nix-unaligned.apk"
    run([
        "aapt", "package", "-f",
        "-M", str(manifest),
        "-S", str(res_dir),
        "-A", str(assets_dir),
        "-I", str(android_jar),
        "-F", str(unaligned_apk),
    ])
    run(["aapt", "add", str(unaligned_apk), "classes.dex"], cwd=dex_dir)

    # 5. Zipalign
    aligned_apk = BUILD_DIR / "nix-aligned.apk"
    run(["zipalign", "-f", "4", str(unaligned_apk), str(aligned_apk)])

    # 6. Generate persistent signing keystore if needed, sign with apksigner, and verify
    keystore = CACHE_DIR / "nix-agent-release.jks"
    if not keystore.is_file():
        run([
            "keytool", "-genkeypair", "-v",
            "-keystore", str(keystore),
            "-alias", "nixagent",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-storepass", "nixagent2026", "-keypass", "nixagent2026",
            "-dname", "CN=Nix Agent, OU=Nix, O=Nix Agent, L=Local, ST=Local, C=US",
        ])

    signed_apk = BUILD_DIR / "Nix-Agent.apk"
    run([
        "apksigner", "sign",
        "--ks", str(keystore),
        "--ks-key-alias", "nixagent",
        "--ks-pass", "pass:nixagent2026",
        "--key-pass", "pass:nixagent2026",
        "--out", str(signed_apk),
        str(aligned_apk),
    ])
    run(["apksigner", "verify", "--verbose", str(signed_apk)])

    # 7. Publish Nix-Agent.apk to all convenient locations on the tablet
    targets = [
        APP_ROOT / "Nix-Agent.apk",
        APP_ROOT / "setup" / "Nix-Agent.apk",
        APP_ROOT / "updates" / "latest" / "Nix-Agent.apk",
        pathlib.Path("/mnt/shared/Nix-Agent.apk"),
        pathlib.Path("/mnt/shared/AI Built Apps/Nix Agent.apk"),
    ]
    for dst in targets:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(signed_apk, dst)
            print(f"Published signed APK -> {dst} ({dst.stat().st_size // 1024} KB)")
        except OSError as e:
            print(f"Skipped optional APK target {dst}: {e}")

    print("\nNIX_AGENT_APK_BUILD_OK")


if __name__ == "__main__":
    main()
