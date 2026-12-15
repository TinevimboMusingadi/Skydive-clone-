"""Relay agent sidecar. Speaks NDJSON over stdin/stdout with the Electron app.

Commands in:  {"cmd": "run", "goal": str, "mode": "fast"|"smart"}
              {"cmd": "stop"} | {"cmd": "confirm", "ok": bool}
              {"cmd": "voice_start"} | {"cmd": "audio", "data": b64 PCM16 16 kHz}
              {"cmd": "voice_text", "text": str} | {"cmd": "voice_stop"} | {"cmd": "quit"}
Events out:   {"type": "ready"|"start"|"action"|"turn"|"done"|"error"|"stopped"|
               "confirm"|"voice"|"audio"|"transcript"|"interrupted", ...}
The Gemini key comes only from the GEMINI_API_KEY environment variable.
"""

import asyncio
import base64
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import Agent, Stopped  # noqa: E402

KEY = os.environ.get("GEMINI_API_KEY", "")
LIVE_MODEL = os.environ.get("RELAY_LIVE_MODEL", "gemini-4-live")
LIVE_URL = ("wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
VOICE_PROMPT = (
    "You are Relay, a fast desktop voice assistant that can both control the computer and draw on the screen overlay. "
    "Call do_on_screen to open apps or websites, click buttons or taskbar items, type, scroll, press shortcuts, or complete multi-step tasks. "
    "Call draw_on_screen whenever the user asks to circle, point out, highlight, label, underline, box, or annotate anything visible on screen. "
    "Call clear_overlay to remove drawings from the screen. "
    "After a tool returns, reply in one short sentence. Answer plain questions directly and briefly."
)

out_lock = threading.Lock()


EVENT_LOG = os.environ.get("RELAY_EVENT_LOG")  # optional: append every event as JSON lines (debugging)


def emit(event):
    line = json.dumps(event) + "\n"
    with out_lock:
        sys.stdout.write(line)
        sys.stdout.flush()
        if EVENT_LOG:
            with open(EVENT_LOG, "a", encoding="utf-8") as log:
                log.write(f'{{"at": {time.time():.2f}, "event": {line.rstrip()}}}\n')


class Runner:
    """Runs one desktop task at a time in a worker thread."""

    def __init__(self):
        self.stop = threading.Event()
        self.answers = queue.Queue()
        self.captures = {}
        self._cap_lock = threading.Lock()
        self._cap_seq = 0
        self.thread = None
        self.screen = None
        self.last = ("", 0.0, "")  # (goal, finished_at, text): Live sometimes repeats a call
        # Reuse one HTTP/2 pool across tasks to skip repeated TLS handshakes on slow links.
        self.client = httpx.Client(http2=True, timeout=httpx.Timeout(45.0, connect=15.0))

    def host_capture(self, width, quality):
        """Ask Electron's desktopCapturer (WGC/DXGI) for a JPEG screenshot — bypasses GDI BitBlt."""
        if os.environ.get("RELAY_HOST_CAPTURE") != "1":
            return None
        q = queue.Queue(maxsize=1)
        with self._cap_lock:
            self._cap_seq += 1
            cid = self._cap_seq
            self.captures[cid] = q
        emit({"type": "capture", "id": cid, "width": int(width), "quality": int(quality)})
        try:
            for _ in range(80):  # up to 8s, checking stop every 100ms
                if self.stop.is_set():
                    return None
                try:
                    data = q.get(timeout=0.1)
                    return base64.b64decode(data) if data else None
                except queue.Empty:
                    continue
            return None
        finally:
            with self._cap_lock:
                self.captures.pop(cid, None)

    def deliver_capture(self, cid, data):
        with self._cap_lock:
            q = self.captures.get(cid)
        if q is not None:
            try:
                q.put_nowait(data or "")
            except queue.Full:
                pass

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def confirm(self, explanation):
        emit({"type": "confirm", "text": explanation})
        try:
            return bool(self.answers.get(timeout=120))
        except queue.Empty:
            return False

    def make_labels(self):
        if not hasattr(self, "_labels"):
            from labels import provider
            self._labels = None if os.environ.get("RELAY_DECISIONS") == "0" else provider()
        return self._labels

    def make_screen(self):
        if self.screen is None:
            from desktop import DesktopScreen
            self.screen = DesktopScreen(host_capture=self.host_capture)
        return self.screen

    def run(self, goal, mode="fast", done=None):
        """Start a desktop task. done(text) is called with the outcome (used by voice)."""
        key = " ".join(goal.lower().split()).rstrip(".!?")
        prev, at, text = self.last
        if key == prev and time.time() - at < 8 and not self.busy():
            if done:  # the same request just finished: don't do it twice (two windows, two searches)
                done(text)
            return

        def task(agent):
            out = agent.run(goal)
            self.last = (key, time.time(), out)
            return out
        self._launch(task, mode, done)

    def draw(self, request, mode="fast", done=None):
        """Draw annotations directly onto the transparent screen overlay."""
        self._launch(lambda agent: agent.draw_overlay(request), mode, done)

    def _launch(self, fn, mode="fast", done=None):
        if self.busy():
            emit({"type": "error", "text": "Already working on a task."})
            if done:
                done("Busy with another task.")
            return
        self.stop.clear()

        def work():
            text = ""
            try:
                agent = Agent(KEY, self.make_screen(), emit, self.stop.is_set,
                              client=self.client, mode=mode, confirm=self.confirm,
                              labels=self.make_labels(), speculate=True)
                text = fn(agent)
            except Stopped:
                text = "Stopped."
                emit({"type": "stopped"})
            except Exception as error:  # noqa: BLE001 - report every failure to the UI
                text = f"Failed: {error}"
                emit({"type": "error", "text": str(error)})
            if done:
                done(text)

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()


class Voice:
    """Gemini Live session: streams mic audio in, spoken audio out, handles tools & reconnects."""

    def __init__(self, runner):
        self.runner = runner
        self.loop = None
        self.inbox = None
        self.thread = None
        self.ready = False
        self.pending = set()
        self.resume_handle = None
        self._want_stop = False
        self._lock = threading.Lock()

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def has_pending(self):
        with self._lock:
            return bool(self.pending)

    def start(self):
        if self.active():
            return
        self.ready = False
        self._want_stop = False
        with self._lock:
            self.pending.clear()
        self.thread = threading.Thread(target=lambda: asyncio.run(self.session()), daemon=True)
        self.thread.start()

    def _drain_audio(self):
        """Drop queued mic chunks before/during a toolCall so Gemini Live never gets WS 1011."""
        if not self.inbox:
            return
        kept = []
        while True:
            try:
                item = self.inbox.get_nowait()
            except asyncio.QueueEmpty:
                break
            if item is None or (isinstance(item, dict) and "realtimeInput" not in item):
                kept.append(item)
        for item in kept:
            self.inbox.put_nowait(item)

    def send(self, message):
        if message is None:
            self._want_stop = True
            if self.loop and self.inbox:
                self.loop.call_soon_threadsafe(self.inbox.put_nowait, None)
            return
        if not self.ready:
            return
        if isinstance(message, dict) and "realtimeInput" in message:
            if self.has_pending() or self.runner.busy():
                return
        if self.loop and self.inbox:
            self.loop.call_soon_threadsafe(self.inbox.put_nowait, message)

    def _setup_payload(self):
        resumption = {"handle": self.resume_handle} if self.resume_handle else {}
        return {"setup": {
            "model": f"models/{LIVE_MODEL}",
            "generationConfig": {"responseModalities": ["AUDIO"]},
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "sessionResumption": resumption,
            "systemInstruction": {"parts": [{"text": VOICE_PROMPT}]},
            "tools": [{"functionDeclarations": [
                {
                    "name": "do_on_screen",
                    "description": "Control the computer: open apps or websites, click buttons or taskbar items, type, scroll, press shortcuts, or do multi-step UI tasks.",
                    "parameters": {"type": "OBJECT", "properties": {
                        "goal": {"type": "STRING", "description": "Precise task to perform on the computer."}},
                        "required": ["goal"]},
                },
                {
                    "name": "draw_on_screen",
                    "description": "Draw glowing circles, arrows, labels, boxes, or highlight strokes on the transparent screen overlay to point out or annotate anything visible on screen.",
                    "parameters": {"type": "OBJECT", "properties": {
                        "request": {"type": "STRING", "description": "What to circle, highlight, point to, or label on screen."}},
                        "required": ["request"]},
                },
                {
                    "name": "clear_overlay",
                    "description": "Clear all drawings and annotations from the screen overlay.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                },
            ]}],
        }}

    async def session(self):
        import websockets

        self.loop = asyncio.get_running_loop()
        attempt = 0
        backoffs = (0.5, 1.2, 2.5, 4.0)
        try:
            while not self._want_stop:
                self.inbox = asyncio.Queue()
                self.ready = False
                with self._lock:
                    self.pending.clear()
                connected_at = None
                go_away = False
                try:
                    async with websockets.connect(
                        f"{LIVE_URL}?key={KEY}",
                        max_size=None,
                        open_timeout=30,
                        ping_interval=20,
                        ping_timeout=40,
                        close_timeout=5,
                    ) as ws:
                        await ws.send(json.dumps(self._setup_payload()))
                        await ws.recv()  # setupComplete
                        self.ready = True
                        connected_at = time.monotonic()
                        emit({"type": "voice", "state": "listening"})
                        out_task = asyncio.create_task(self.pump_out(ws))
                        in_task = asyncio.create_task(self.pump_in(ws))
                        done, pending = await asyncio.wait(
                            {out_task, in_task}, return_when=asyncio.FIRST_COMPLETED
                        )
                        for task in pending:
                            task.cancel()
                        for task in pending:
                            try:
                                await task
                            except asyncio.CancelledError:
                                pass
                        for task in done:
                            exc = task.exception()
                            if exc is not None:
                                raise exc
                            if task is in_task and task.result() == "go_away":
                                go_away = True
                except Exception as error:  # noqa: BLE001
                    self.ready = False
                    if self._want_stop:
                        break
                    if connected_at and (time.monotonic() - connected_at) > 15:
                        attempt = 0
                    code = getattr(getattr(error, "rcvd", None), "code", None)
                    if code in (1008, 1011):
                        self.resume_handle = None
                    transient = (
                        code in (1000, 1001, 1006, 1011, 1012, 1013)
                        or isinstance(error, (OSError, TimeoutError, asyncio.TimeoutError))
                        or "1011" in str(error)
                        or "keepalive" in str(error).lower()
                    )
                    if transient and attempt < len(backoffs):
                        emit({"type": "voice", "state": "reconnecting"})
                        await asyncio.sleep(backoffs[attempt])
                        attempt += 1
                        continue
                    emit({"type": "error", "text": f"Voice: {error}"})
                    break
                finally:
                    self.ready = False
                    with self._lock:
                        self.pending.clear()

                if self._want_stop:
                    break
                if go_away:
                    emit({"type": "voice", "state": "reconnecting"})
                    await asyncio.sleep(0.25)
                    continue
                if attempt < len(backoffs):
                    emit({"type": "voice", "state": "reconnecting"})
                    await asyncio.sleep(backoffs[attempt])
                    attempt += 1
                    continue
                break
        finally:
            self.ready = False
            with self._lock:
                self.pending.clear()
            self.inbox = None
            emit({"type": "voice", "state": "off"})

    async def pump_out(self, ws):
        while True:
            message = await self.inbox.get()
            if message is None:
                await ws.close()
                return "stopped"
            if isinstance(message, dict) and "realtimeInput" in message and self.has_pending():
                continue
            await ws.send(json.dumps(message))

    async def pump_in(self, ws):
        async for raw in ws:
            msg = json.loads(raw)
            if "goAway" in msg:
                return "go_away"
            resumption = msg.get("sessionResumptionUpdate")
            if resumption:
                if resumption.get("resumable") and resumption.get("newHandle"):
                    self.resume_handle = resumption["newHandle"]
                elif resumption.get("resumable") is False:
                    self.resume_handle = None
            cancelled = msg.get("toolCallCancellation", {}).get("ids") or []
            if cancelled:
                with self._lock:
                    for cid in cancelled:
                        self.pending.discard(cid)
                self.runner.stop.set()
            content = msg.get("serverContent", {})
            for part in content.get("modelTurn", {}).get("parts", []):
                data = part.get("inlineData", {}).get("data")
                if data:
                    emit({"type": "audio", "data": data})
            if "inputTranscription" in content:
                emit({"type": "transcript", "who": "user", "text": content["inputTranscription"].get("text", "")})
            if "outputTranscription" in content:
                emit({"type": "transcript", "who": "relay", "text": content["outputTranscription"].get("text", "")})
            if content.get("interrupted"):
                emit({"type": "interrupted"})
            fcalls = msg.get("toolCall", {}).get("functionCalls") or []
            if fcalls:
                self._drain_audio()
                self.handle_calls(fcalls)
        return "closed"

    def handle_calls(self, fcalls):
        """Register all calls in the batch first, execute them, and reply with one toolResponse."""
        with self._lock:
            for call in fcalls:
                cid = call.get("id")
                if cid is not None:
                    self.pending.add(cid)

        batch_lock = threading.Lock()
        remaining = [len(fcalls)]
        responses = []

        def finish_one(cid, cname, text):
            clean = " ".join(str(text or "Done.").split())[:300] or "Done."
            to_send = None
            with self._lock:
                alive = cid is None or cid in self.pending
                if cid is not None:
                    self.pending.discard(cid)
            with batch_lock:
                if alive:
                    responses.append({"id": cid, "name": cname, "response": {"result": clean}})
                remaining[0] -= 1
                if remaining[0] == 0 and responses:
                    to_send = list(responses)
            if to_send:
                if self.loop and self.inbox:
                    self.loop.call_soon_threadsafe(self._drain_audio)
                self.send({"toolResponse": {"functionResponses": to_send}})

        for call in fcalls:
            cid = call.get("id")
            cname = call.get("name")
            args = call.get("args") or {}
            mode = os.environ.get("RELAY_MODE", "fast")
            if cname == "clear_overlay":
                emit({"type": "overlay", "op": "clear"})
                finish_one(cid, cname, "Cleared the screen overlay.")
            elif cname == "draw_on_screen":
                req = str(args.get("request") or args.get("goal") or "").strip()
                if not req:
                    finish_one(cid, cname, "Tell me what to highlight or draw.")
                else:
                    self.runner.draw(req, mode, done=lambda t, i=cid, n=cname: finish_one(i, n, t))
            elif cname == "do_on_screen":
                goal = str(args.get("goal") or "").strip()
                if not goal:
                    finish_one(cid, cname, "Tell me what to do on screen.")
                else:
                    self.runner.run(goal, mode, done=lambda t, i=cid, n=cname: finish_one(i, n, t))
            else:
                finish_one(cid, cname, "Unknown tool.")


def main():
    runner = Runner()
    voice = Voice(runner)
    emit({"type": "ready", "key": bool(KEY)})
    for line in sys.stdin:
        try:
            cmd = json.loads(line)
        except ValueError:
            continue
        name = cmd.get("cmd")
        if name == "run":
            runner.run(str(cmd.get("goal", ""))[:2000], cmd.get("mode", "fast"))
        elif name == "draw":
            runner.draw(str(cmd.get("goal", ""))[:2000], cmd.get("mode", "fast"))
        elif name == "stop":
            runner.stop.set()
            runner.answers.put(False)
        elif name == "confirm":
            runner.answers.put(bool(cmd.get("ok")))
        elif name == "captured":
            runner.deliver_capture(cmd.get("id"), cmd.get("data"))
        elif name == "voice_start":
            voice.start()
        elif name == "audio":
            # Never stream mic audio during a pending toolCall or active task (prevents WS 1011).
            if not runner.busy() and not voice.has_pending():
                voice.send({"realtimeInput": {"audio": {"data": cmd.get("data", ""), "mimeType": "audio/pcm;rate=16000"}}})
        elif name == "voice_text":
            voice.send({"realtimeInput": {"text": str(cmd.get("text", ""))[:2000]}})
        elif name == "voice_stop":
            voice.send(None)
        elif name == "quit":
            runner.stop.set()
            break


if __name__ == "__main__":
    main()
