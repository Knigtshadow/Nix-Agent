# Orion Desktop

An Electron window with a Windows installer for today's Orion interface (`Frontend/`, served by
`tools/server.py`). It is for this PC only: the installer does not contain Orion itself, so the
project folder and Python must stay where they are.

## What it does

1. Looks for the shared Orion server on port 8082 (the page must have `<title>Orion</title>`).
2. If it is not running, starts `tools/server.py` hidden with `pythonw` on that port.
3. Opens that page in its own window.

All Orion windows on this PC share that one server, so the app never stops it: closing the window
leaves it running, even when this app started it. If two apps start it together, one server wins the
port and both use it. `pythonw` must be on `PATH`.

### Settings

The project folder is saved as `projectRoot` in `%APPDATA%\Orion Desktop\settings.json`. It starts as
`D:\AI projects\Orion`, and the app asks for a folder when `tools\server.py` is not there.
`ORION_ROOT` and `ORION_PORT` override the folder and the port.

### Limits on the page

- `contextIsolation` and `sandbox` are on, and there is no preload script or Node access.
- The window stays on the local server's address. Other web links open in the default browser,
  and so does Google sign-in.
- The Orion page may use the microphone, copy to the clipboard and show notifications. Everything
  else, including the camera, is refused, and other sites get no permissions.

## Commands

```
npm install
npm run typecheck
npm test
npm start            # run without packaging
npm run dist         # release/OrionDesktop-Setup-<version>.exe and release/win-unpacked/
```

The installer installs for the current user and is not signed, so Windows SmartScreen may warn:
choose More info, then Run anyway. There is no auto-update; build and run a new installer.
Changes in `Frontend/` or `tools/` need no new installer.

## Files

```
electron/main.ts          window, navigation and permission limits, settings
electron/backend.ts       find or start the shared server
electron/backend.test.ts
src/shell.html            "Starting Orion…" page
```

`electron/approvals.ts`, `electron/preload.ts`, `electron/terminals.ts` and `electron/shared/` are left
from the planned React rewrite. They are not compiled or packaged.
