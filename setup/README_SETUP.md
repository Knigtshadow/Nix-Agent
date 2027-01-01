# Orion.0 — Manual Setup & Old App Uninstaller

This `setup/` folder contains everything needed to **completely remove the old app** (including Termux `~/orion`, old processes on port `8080`, legacy `/sdcard/orion-stage`, and `antigravity_*` files) and **cleanly install & launch the new Orion**.

---

## Contents of `setup/`

- `install.sh` — One-command manual uninstaller + clean installer + launcher (Termux & Linux)
- `uninstall_old.sh` — Removes only the old app (`~/orion`, old processes, legacy files)
- `setup.py` — Cross-platform Python installer & uninstaller engine (zero external dependencies)
- `Orion-Latest-Setup.zip` — Full standalone release package (29 SHA-256 verified files)
- `install_windows.cmd` — Windows one-click manual installer

---

## Option 1: Android Termux / Linux (Recommended — One Command)

Open Termux and run:

```bash
bash "/sdcard/AI Projects/Orion/setup/install.sh"
```

*(If running inside the Linux VM environment, run:)*

```bash
bash "/mnt/shared/AI Projects/Orion/setup/install.sh"
```

### What `install.sh` does automatically:
1. **Stops old processes**: Terminates any running old `server.py` / `orion` process on port `8080`.
2. **Uninstalls the old app**:
   - Deletes `/data/data/com.termux/files/home/orion` (`~/orion`)
   - Deletes `~/.orion-build`, `~/.antigravity-mcp`, `/sdcard/orion-stage`, `/sdcard/orion-src`, `/sdcard/AI Product/Orion`, `/sdcard/AI Product/Orion`
   - Deletes legacy root scripts (`/sdcard/orion-up`, `/sdcard/termux_deploy.sh`, `/sdcard/orion-boot.sh`, etc.) and any `antigravity_*` files
   - Safely backs up your existing Termux conversation database (`~/orion/data/orion.db`) to `data/orion_termux_migrated.db` before removing `~/orion`
3. **Installs the new Orion**:
   - Extracts and verifies all 29 files from `setup/Orion-Latest-Setup.zip` into `/sdcard/AI Projects/Orion`
   - Compiles all 19 Python modules (`py_compile`)
   - Creates the `orion-up` command (`~/.local/bin/orion-up`) and Android home-screen shortcut (`~/.shortcuts/Orion`)
4. **Starts & opens Orion**:
   - Launches the new server on `http://127.0.0.1:8080/` and opens the app window automatically.

---

## Option 2: Uninstall the Old App First, Then Install

If you want to verify the old app is removed before installing:

```bash
# Step 1: Remove the old app
bash "/sdcard/AI Projects/Orion/setup/uninstall_old.sh"

# Step 2: Install and start the new Orion
bash "/sdcard/AI Projects/Orion/setup/install.sh"
```

---

## Starting Orion Anytime After Setup

Once installed, you can start and open Orion at any time with:

```bash
orion-up
```

or directly from the project folder:

```bash
bash "/sdcard/AI Projects/Orion/start_app.sh" --open
```
