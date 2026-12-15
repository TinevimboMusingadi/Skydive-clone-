# Relay Dock

An always-on-top X11 control for the official Excalidraw React component. Chromium hosts the drawing locally. The native tab stays at the bottom of the desktop, separate from the canvas. Relay can edit the connected drawing only. It cannot operate other windows or see the rest of the screen.

## Run

Use Linux with X11, a 1280 × 800 or larger screen, Python 3.11+, Tk, Node 22+, npm, Chromium, FFmpeg with PulseAudio support and ffplay. On a fresh checkout from the repository root run

```sh
python -m pip install -r requirements.txt
cd dock
npm ci
npm run build
python dock.py
```

Set GEMINI_API_KEY in the process environment before launching. The key stays in Python. The client uses a loopback server with a random session token. Each submitted request sends the audio or typed message plus a compact description of the drawing (labels, colors and geometry) to Gemini 3.5 Flash-Lite. Spoken clarifications and answers use Charon via Gemini TTS. These calls can incur charges. The microphone records on the Linux machine running the app. Running on a cloud VM does not connect a phone microphone.

## Controls

- **Microphone** starts a recording. Press again to submit, or wait for the 20-second cutoff. The app processes a complete recording.
- **T** opens a one-line input. Return submits. Escape cancels.
- **☰** or the body of the tab opens recent actions. Click the voice setting in the panel to toggle text-only replies. Routine drawing updates are always text.
- **×** closes the tab. Save first. The standalone editor uses a temporary Chromium profile.

Start on an empty board. Try “Make a diagram called Launch with three boxes, Plan, Test, Release.” Ask for arrows, a branch under the second box, a label change, a footer, or an editable export. Files go to dock/output with unique names. The diagram tool uses a fixed three-column layout. It expects the first three boxes in left-to-right order. It does not automatically rearrange arbitrary existing drawings. Excalidraw's own tools remain available for manual edits. Use one change at a time.

## Evidence and tests

Run `python check.py` with Playwright installed and Chromium at /usr/bin/chromium. The offline test uses the real editor and verifies the saved element types and text. The older five-minute Studio recording is a separate scripted experiment.

The Dock recording uses prepared Kore WAV requests, with a real Gemini request for each complete clip. The recording loop knows the order of clips but receives no action list. It uses the script text for subtitles. The model chooses a bounded command and supplies labels. The editor applies it through its scene API. This is not mouse automation. Only two conversational replies use speech. The short status texts and animation are part of the native tab. The audio and request captions are mixed at their logged times after capture.

For a new recording, on an isolated 1360 × 840 X11 display only, use `python dock.py --record /path/to/session` with a prepared script.txt (one numbered, pipe-delimited request per line) and matching voice/00q.wav, voice/01q.wav, etc. Use WAV PCM16 mono. This records the whole display, including other visible windows. Then use `python movie.py /path/to/session` with NumPy and FFmpeg with libass installed. This writes Relay-Dock.mp4 in the session directory.

[Watch the run](demo/Relay-Dock.mp4) · [Open the editable drawing](demo/Inside-Relay.excalidraw) · [Inspect the event timings](demo/events.json)

![Relay on the desktop with the finished flow diagram](demo/Relay-Dock.png)

For an offline check of typing, recent actions and the voice toggle, run `xvfb-run -a python check_tab.py`. To record another run using the included audio, copy `demo/script.txt` and `demo/voice` into a new session directory and follow the recording steps above. Model outputs and timings can vary.

Run `python check_demo.py` to inspect the bundled recording's event order, labels and geometry. All ten action types matched the requests. Three of four final box labels matched ignoring case. Gemini shortened “Ask me” to “ask” and the recording and original export preserve that mistake. The median time from end of input to acknowledgement was 1.46 seconds for this run, excluding speech synthesis. This single run has no baseline for a speedup comparison.
