# Relay

[Relay Dock for Excalidraw](dock/) · [Watch the desktop recording](dock/demo/Relay-Dock.mp4) · [Five-minute Relay Studio demo](studio/)

A small, reproducible test of whether Gemini Decisions can shorten a screenshot-driven interaction loop. Both strategies use the same three-step poster selection tasks and the same success check. No local inference or model training.

## Run on Linux

Use Python 3.11+, Tk, Xvfb, xauth and Chromium. On Debian the system packages are python3-tk, xvfb, xauth and chromium.

```sh
python -m pip install -r requirements.txt
# If system Chromium is absent
python -m playwright install chromium
xvfb-run -a python server.py
```

Visit http://localhost:3000. The server now binds 127.0.0.1 by default. For private cloud previews set RELAY_HOST=0.0.0.0 and keep it behind private access. There is no application login and anyone with access can spend configured API quota. Always start with a dedicated virtual display. Desktop captures the top left 960 × 560 pixels of that display.

Without a key, Scripted mode clicks the known targets with a 450 ms pause per step to make the transitions visible. For live runs configure GEMINI_API_KEY in the server environment before startup. Never put it in the page, repository or chat. COMPUTER_MODEL defaults to gemini-4-hydrogen. Both Google endpoints must be available to the project. Live runs transmit task text and labels to Google and Computer Use also receives screenshots. No external navigation, keyboard input or general desktop control is implemented.

## Desktop app

`desktop/` wraps the dashboard in a frameless, always-on-top Electron window with a liquid-glass UI. Drag it by the header. The pin button toggles always-on-top. Windows 11 uses acrylic and macOS uses vibrancy to blur whatever is behind the window. Linux draws the glass over its own gradient.

```sh
cd desktop
npm install
npm start   # runs ../server.py; set RELAY_PYTHON to choose the interpreter
```

The app starts the server on a random loopback port and stops it on quit. The browser target uses system Chromium, then Edge or Chrome, then Playwright's own Chromium. The Tk desktop target needs a dedicated X display, so the app hides it unless you start it on Linux with `RELAY_DESKTOP=1` inside `xvfb-run`.

Installers for Windows (NSIS and portable .exe), macOS (.dmg) and Linux (AppImage) come from the **Desktop builds** workflow. Run it from the Actions tab or push a `v*` tag. It freezes `server.py` with PyInstaller and packages it with electron-builder. The builds are unsigned, so Windows SmartScreen and macOS Gatekeeper will warn on first launch.

## Compare strategies

* Computer Use sends a fresh screenshot, goal and selected values to the Interactions endpoint each step. It accepts one normalized click inside a visible option. Safety reviews halt the trial.
* Hybrid sends labels from the DOM or Tk widgets and the same task context to gemini-decision-1. One request asks for a choice and whether exactly one option matches. The choice confidence, winning probability and yes probability must all meet the threshold. Ambiguity or API errors trigger Computer Use. Inspect fallback reasons to catch unavailable Decisions access.
* The controller checks the application state after every action and stops on a mismatch. Stop prevents subsequent clicks once observed. It cannot undo a click or cancel a request already billed.

```sh
python -m unittest
# In another terminal with the scripted server running
python check_ui.py
# Live, billable, up to 27 requests per repeat per environment
xvfb-run -a python benchmark.py --env browser --repeat 1 > browser.jsonl
xvfb-run -a python benchmark.py --env desktop --repeat 1 > desktop.jsonl
```

The benchmark alternates strategy order by task. JSON lines include step routes, fallback reasons, elapsed milliseconds and success. The summary reports success counts and successful-task median and nearest-rank p95. Time includes initial observation, requests, fallback, clicks and screen capture. It excludes app launch, dashboard streaming and client rendering. Three tasks are a smoke test. Use more repetitions for latency estimates and compare success rates before claiming a speedup.

This compares two systems with different observations. Hybrid benefits from structured labels. The test cannot isolate model latency or establish performance on arbitrary sites. For a follow-up add unseen tasks, ambiguous labels and a label-only deterministic baseline.

[Computer Use](https://aistudio.google.com/docs/computer-use) · [Decisions](https://aistudio.google.com/docs/decisions-api)
