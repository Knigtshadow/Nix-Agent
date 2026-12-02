# Nix Agent 2.0 — Manual Setup & Old App Uninstaller

This `setup/` folder contains everything needed to **completely remove the old app** (including Termux `~/nix-agent`, old processes on port `8080`, legacy `/sdcard/nix-stage`, and `antigravity_*` files) and **cleanly install & launch the new Nix Agent**.

---

## Contents of `setup/`

- `install.sh` — One-command manual uninstaller + clean installer + launcher (Termux & Linux)
- `uninstall_old.sh` — Removes only the old app (`~/nix-agent`, old processes, legacy files)
- `setup.py` — Cross-platform Python installer & uninstaller engine (zero external dependencies)
- `Nix-Agent-Latest-Setup.zip` — Full standalone release package (29 SHA-256 verified files)
- `install_windows.cmd` — Windows one-click manual installer

---

## Option 1: Android Termux / Linux (Recommended — One Command)

Open Termux and run:

```bash
bash "/sdcard/AI Projects/Nix Agent/setup/install.sh"
```

*(If running inside the Linux VM environment, run:)*

```bash
bash "/mnt/shared/AI Projects/Nix Agent/setup/install.sh"
```

### What `install.sh` does automatically:
1. **Stops old processes**: Terminates any running old `server.py` / `nix-agent` process on port `8080`.
2. **Uninstalls the old app**:
   - Deletes `/data/data/com.termux/files/home/nix-agent` (`~/nix-agent`)
   - Deletes `~/.nix-build`, `~/.antigravity-mcp`, `/sdcard/nix-stage`, `/sdcard/nix-agent-src`, `/sdcard/AI Product/Nix Agent`, `/sdcard/AI Product/Cosmic_Nix`
   - Deletes legacy root scripts (`/sdcard/nix-up`, `/sdcard/termux_deploy.sh`, `/sdcard/nix-boot.sh`, etc.) and any `antigravity_*` files
   - Safely backs up your existing Termux conversation database (`~/nix-agent/data/nix.db`) to `data/nix_termux_migrated.db` before removing `~/nix-agent`
3. **Installs the new Nix Agent**:
   - Extracts and verifies all 29 files from `setup/Nix-Agent-Latest-Setup.zip` into `/sdcard/AI Projects/Nix Agent`
   - Compiles all 19 Python modules (`py_compile`)
   - Creates the `nix-up` command (`~/.local/bin/nix-up`) and Android home-screen shortcut (`~/.shortcuts/Nix Agent`)
4. **Starts & opens Nix Agent**:
   - Launches the new server on `http://127.0.0.1:8080/` and opens the app window automatically.

---

## Option 2: Uninstall the Old App First, Then Install

If you want to verify the old app is removed before installing:

```bash
# Step 1: Remove the old app
bash "/sdcard/AI Projects/Nix Agent/setup/uninstall_old.sh"

# Step 2: Install and start the new Nix Agent
bash "/sdcard/AI Projects/Nix Agent/setup/install.sh"
```

---

## Starting Nix Agent Anytime After Setup

Once installed, you can start and open Nix Agent at any time with:

```bash
nix-up
```

or directly from the project folder:

```bash
bash "/sdcard/AI Projects/Nix Agent/start_app.sh" --open
```
