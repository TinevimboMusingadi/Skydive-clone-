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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import Agent, Stopped  # noqa: E402

KEY = os.environ.get("GEMINI_API_KEY", "")
LIVE_MODEL = os.environ.get("RELAY_LIVE_MODEL", "gemini-4-live")
LIVE_URL = ("wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
VOICE_PROMPT = (
    "You are Relay, a quick voice assistant that controls the user's computer. "
    "When the user asks for anything that happens on screen, call do_on_screen with a "
    "precise goal right away, then say one very short phrase like 'On it'. "
    "When the tool returns, tell the user the result in one short sentence. "
    "Answer plain questions directly and briefly."
)

out_lock = threading.Lock()


def emit(event):
    with out_lock:
        sys.stdout.write(json.dumps(event) + "\n")
        sys.stdout.flush()


class Runner:
    """Runs one desktop task at a time in a worker thread."""

    def __init__(self):
        self.stop = threading.Event()
        self.answers = queue.Queue()
        self.thread = None
        self.screen = None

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
            self.screen = DesktopScreen()
        return self.screen

    def run(self, goal, mode="fast", done=None):
        """Start a task. done(text) is called with the outcome (used by voice)."""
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
                              mode=mode, confirm=self.confirm, labels=self.make_labels())
                text = agent.run(goal)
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
    """Gemini Live session: streams mic audio in, spoken audio out, calls do_on_screen."""

    def __init__(self, runner):
        self.runner = runner
        self.loop = None
        self.inbox = None
        self.thread = None

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self):
        if self.active():
            return
        self.thread = threading.Thread(target=lambda: asyncio.run(self.session()), daemon=True)
        self.thread.start()

    def send(self, message):
        if self.loop and self.inbox:
            self.loop.call_soon_threadsafe(self.inbox.put_nowait, message)

    async def session(self):
        import websockets

        self.loop = asyncio.get_running_loop()
        self.inbox = asyncio.Queue()
        setup = {"setup": {
            "model": f"models/{LIVE_MODEL}",
            "generationConfig": {"responseModalities": ["AUDIO"]},
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "systemInstruction": {"parts": [{"text": VOICE_PROMPT}]},
            "tools": [{"functionDeclarations": [{
                "name": "do_on_screen",
                "description": "Operate the user's computer (mouse, keyboard, apps) to achieve a goal.",
                "parameters": {"type": "OBJECT", "properties": {
                    "goal": {"type": "STRING", "description": "The precise task to perform on screen."}},
                    "required": ["goal"]},
            }]}],
        }}
        try:
            async with websockets.connect(f"{LIVE_URL}?key={KEY}", max_size=None) as ws:
                await ws.send(json.dumps(setup))
                await ws.recv()  # setupComplete
                emit({"type": "voice", "state": "listening"})
                await asyncio.gather(self.pump_out(ws), self.pump_in(ws))
        except Exception as error:  # noqa: BLE001
            emit({"type": "error", "text": f"Voice: {error}"})
        finally:
            self.inbox = None
            emit({"type": "voice", "state": "off"})

    async def pump_out(self, ws):
        while True:
            message = await self.inbox.get()
            if message is None:
                await ws.close()
                return
            await ws.send(json.dumps(message))

    async def pump_in(self, ws):
        async for raw in ws:
            msg = json.loads(raw)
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
            for call in msg.get("toolCall", {}).get("functionCalls", []):
                self.tool(call)

    def tool(self, call):
        goal = (call.get("args") or {}).get("goal", "")

        def reply(text):
            self.send({"toolResponse": {"functionResponses": [
                {"id": call.get("id"), "name": call.get("name"), "response": {"result": text}}]}})

        if call.get("name") != "do_on_screen" or not goal:
            reply("Unknown tool.")
            return
        self.runner.run(goal, os.environ.get("RELAY_MODE", "fast"), done=reply)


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
        elif name == "stop":
            runner.stop.set()
            runner.answers.put(False)
        elif name == "confirm":
            runner.answers.put(bool(cmd.get("ok")))
        elif name == "voice_start":
            voice.start()
        elif name == "audio":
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
