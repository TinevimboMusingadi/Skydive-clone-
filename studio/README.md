# Relay Studio

Five separate, normal-speed Linux desktop captures with a scripted Kore and Charon conversation. No personal voice model is required. Audio is generated ahead of time with Gemini TTS and mixed into the recording at the logged cue times. The captions and dispatch times are added after recording. Annotations inside the desktop are drawn during capture using a transparent GTK window with an empty input shape.

## What is measured

Vosk processes a prerecorded request at its playback rate in 50 ms chunks. Its vocabulary is constrained to the demo lines. Each step waits for a cue in the partial transcript before calling its assigned handler. Dispatch time starts at the request clip onset and ends at the handler call. It includes time spent speaking the cue. It excludes app startup, any later mouse or keyboard actions and reply generation. This is a scripted integration demo, not a general-purpose planning benchmark or live microphone session.

The image and calendar callouts and Inkscape gestures use known positions for a 1280 × 720 display. The flower comparison estimates the largest connected red region from the paused X11 screen pixels and draws its convex hull. Color counts describe pixels, not physical size. The native file save check compares the contents written by Mousepad with the expected checklist. The Inkscape file contains three paths and an ellipse.

The target chapter is a custom Tk window. A separate loop reads the X11 framebuffer, locates a known mint color and sends a pointer event to its center. The dot relocates after each hit. The paced phase adds 285 ms before each click. tracker.json contains the total duration, misses and per-hit rows of elapsed seconds, mode, interval milliseconds, x and y. The first interval includes startup. This is a local pixel test without model inference. The recording samples the desktop at 20 fps, so it cannot show every individual click.

## Files and reproduction

The MP4 has five chapter markers. timings.csv records voice dispatches and log0.json through log4.json contain original chapter timings. The generated voice clips are included. To rerun, use an isolated Linux machine with Python 3, Tk, Xvfb, xauth, dbus-run-session, XFCE, ImageMagick display, gsimplecal, Mousepad, Thunar, FFmpeg with ffplay and libass, Inkscape 1.4, GTK 3, python3-gi-cairo and python3-cairo. Install python-xlib, numpy, scipy, Pillow and vosk. Extract https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip into model. The Debian 13 recording used gsimplecal 2.5.1 and a temporary home. Other themes, calendar months, versions and screen layouts will require recalibrating the fixed coordinates.

Place these public samples beside the scripts.
- lake.jpg from https://images.unsplash.com/photo-1470770841072-f978cf4d019e?w=1200&q=85
- flower.mp4 from https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4

Use a fresh directory as scripts replace local recordings and outputs. Run bash env.sh python live.py 0, repeating with 1 through 4. Run python edit.py 0 1 2 3 4 and python pack.py. No API calls are needed to use the included clips. Optional regeneration via voices.py uses billable Gemini calls with GEMINI_API_KEY if the clips are missing.
