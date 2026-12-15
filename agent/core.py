"""Fast computer-use loop for the whole desktop (Gemini Interactions API).

One interaction per goal: the first request carries the goal and a screenshot,
every later request only carries function results plus one fresh screenshot via
previous_interaction_id. All function calls of a turn are executed before the
next screenshot is taken.
"""

import base64
import io
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from runner import decide  # noqa: E402 - Codex's Decisions shortcut, used unchanged

BASE = "https://generativelanguage.googleapis.com/"
API = BASE + "v1beta/interactions"
MAX_FAST = 12  # Decisions clicks before handing over to Computer Use
MODEL = "gemini-3.5-flash-lite"  # fastest computer-use model; FAST/SMART modes override
MODELS = {"fast": ("gemini-3.5-flash-lite", "minimal"), "smart": ("gemini-4-hydrogen", "low")}
POINT = {"click", "double_click", "triple_click", "middle_click", "right_click",
         "mouse_down", "mouse_up", "move", "scroll"}
ACTIONS = POINT | {"type", "drag_and_drop", "wait", "press_key", "key_down",
                   "key_up", "hotkey", "take_screenshot", "open_app"}
SYSTEM = (
    "You are Relay, a fast desktop agent. Act immediately with the fewest steps. "
    "Prefer keyboard shortcuts when they are faster than clicking. Return several "
    "actions in one turn when you are confident about the outcome. Never use wait "
    "unless something is visibly loading. As soon as the screenshot shows the goal "
    "is complete, stop and reply with one short sentence describing what you did."
)


class Stopped(Exception):
    pass


def scale(v, size):
    """Model coordinates are 0-999 on each axis."""
    if type(v) not in (int, float) or not 0 <= v <= 1000:
        raise ValueError(f"Invalid coordinate {v!r}")
    return min(size - 1, int(v / 1000 * size))


def jpeg(image, width=1280, quality=72):
    """PIL image -> downscaled JPEG bytes (smaller upload, faster turn)."""
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)))
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def calls(interaction):
    return [s for s in interaction.get("steps", []) if s.get("type") == "function_call"]


def final_text(interaction):
    out = []
    for s in interaction.get("steps", []):
        if s.get("type") == "model_output":
            out += [c.get("text", "") for c in s.get("content", []) if c.get("type") == "text"]
    return " ".join(t for t in out if t).strip()


class Agent:
    """screen must offer size(), capture() -> JPEG bytes, and do(name, args, px)."""

    def __init__(self, key, screen, emit, stopped=lambda: False, *, client=None,
                 post=None, environment="desktop", mode="fast", max_turns=30,
                 confirm=None, labels=None, threshold=0.9, decide_post=None):
        self.key, self.screen, self.emit, self.stopped = key, screen, emit, stopped
        self.labels, self.threshold = labels, threshold
        self._decide_post = decide_post
        self.environment, self.max_turns = environment, max_turns
        self.model, self.thinking = MODELS[mode]
        self.confirm = confirm or (lambda explanation: False)
        self.client = client or httpx.Client(http2=True, timeout=60)
        self._post = post

    def post(self, body):
        if self._post:
            return self._post(body)
        r = self.client.post(API, json=body, headers={"x-goog-api-key": self.key})
        if not r.is_success:
            try:
                msg = r.json()["error"]["message"]
            except Exception:  # noqa: BLE001
                msg = r.text[:200]
            raise ValueError(f"Gemini HTTP {r.status_code}: {msg}")
        return r.json()

    def decide_post(self, endpoint, payload):
        if self._decide_post:
            return self._decide_post(endpoint, payload)
        r = self.client.post(BASE + endpoint, json=payload, headers={"x-goog-api-key": self.key})
        if not r.is_success:
            raise ValueError(f"{endpoint} returned HTTP {r.status_code}")
        return r.json()

    def monitor(self):
        w, h = self.screen.size()
        return getattr(self.screen, "mon", None) or {"left": 0, "top": 0, "width": w, "height": h}

    def complete(self, goal, done, buttons):
        """One extra Decisions question: is the goal already finished? Skips a slow screenshot turn."""
        answers = self.decide_post("v1beta/decisions", {
            "model": "gemini-decision-1",
            "input": f"Goal: {goal}. Already clicked, in order: {done}. Visible buttons now: {[b[0] for b in buttons]}",
            "questions": {"done": {"type": "noul", "instructions": "Is the goal fully complete with no clicks left to do?"}},
        }).get("answers", {})
        yes = answers.get("done", {}).get("noul")
        return type(yes) in (int, float) and yes >= self.threshold

    def fast_clicks(self, goal):
        """Codex's Decisions route on accessibility labels. Returns (clicked labels, finished)."""
        done = []
        if not self.labels:
            return done, False
        for _ in range(MAX_FAST):
            self.check()
            start = time.perf_counter()
            buttons = self.labels(self.monitor())
            point = None
            if len(buttons) >= 2:
                try:
                    point = decide(self.decide_post, goal, {"picks": done, "buttons": buttons}, self.threshold)
                except (ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
                    point = None
            if point is None:
                try:
                    finished = bool(done) and self.complete(goal, done, buttons)
                except (ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
                    finished = False
                return done, finished
            x, y = point
            label = next((b[0] for b in buttons if b[1] <= x < b[1] + b[3] and b[2] <= y < b[2] + b[4]), None)
            if label is None or (done and label == done[-1]):
                return done, False
            px = {"x": int(x), "y": int(y)}
            self.emit({"type": "action", "name": "click", "intent": f"Click {label}", "route": "Decisions",
                       "ms": round((time.perf_counter() - start) * 1000), **px, "text": None})
            self.check()
            self.screen.do("click", {}, px)
            done.append(label)
            time.sleep(0.15)  # let the app redraw before reading labels again
        return done, False

    def request(self, input_, previous=None):
        body = {
            "model": self.model,
            "input": input_,
            "tools": [{"type": "computer_use", "environment": self.environment}],
            "generation_config": {"thinking_level": self.thinking},
        }
        if previous:
            body["previous_interaction_id"] = previous
        else:
            body["system_instruction"] = SYSTEM
        return self.post(body)

    def check(self):
        if self.stopped():
            raise Stopped()

    def image(self):
        return {"type": "image", "mime_type": "image/jpeg",
                "data": base64.b64encode(self.screen.capture()).decode()}

    def execute(self, call):
        name, args = call.get("name"), dict(call.get("arguments") or {})
        if name not in ACTIONS:
            raise ValueError(f"Unsupported action {name}")
        result = {}
        decision = args.pop("safety_decision", None)
        if decision and decision.get("decision") == "require_confirmation":
            # The only pause in the loop: Gemini's own high-stakes flag (payments, sending, …).
            if not self.confirm(decision.get("explanation", "")):
                raise Stopped()
            result["safety_acknowledgement"] = True
        w, h = self.screen.size()
        px = {}
        if name in POINT:
            px = {"x": scale(args["x"], w), "y": scale(args["y"], h)}
        elif name == "drag_and_drop":
            px = {"x": scale(args["start_x"], w), "y": scale(args["start_y"], h),
                  "x2": scale(args["end_x"], w), "y2": scale(args["end_y"], h)}
        elif name == "type" and "x" in args and "y" in args:
            px = {"x": scale(args["x"], w), "y": scale(args["y"], h)}
        self.emit({"type": "action", "name": name, "intent": args.get("intent", ""), **px,
                   "text": args.get("text") if name == "type" else None})
        self.check()
        self.screen.do(name, args, px)
        return result

    def run(self, goal):
        start = time.perf_counter()
        self.emit({"type": "start", "goal": goal})
        done, finished = self.fast_clicks(goal)
        if finished:
            text = f"Done: clicked {', '.join(done)}."
            total = round((time.perf_counter() - start) * 1000)
            self.emit({"type": "done", "text": text, "ms": total, "turns": 0, "fast": len(done)})
            return text
        prompt = goal
        if done:
            prompt += (f"\nAlready done by a faster route: clicked {', '.join(done)}. "
                       "Check the screen and finish whatever is left.")
        interaction = self.request([{"type": "text", "text": prompt}, self.image()])
        turns = 0
        while True:
            self.check()
            todo = calls(interaction)
            if not todo:
                text = final_text(interaction) or "Done."
                total = round((time.perf_counter() - start) * 1000)
                self.emit({"type": "done", "text": text, "ms": total, "turns": turns})
                return text
            turns += 1
            if turns > self.max_turns:
                raise ValueError("Step limit reached.")
            results = []
            for call in todo:
                results.append((call, self.execute(call)))
            self.check()
            shot = self.image()
            payload = []
            for i, (call, result) in enumerate(results):
                content = [{"type": "text", "text": json.dumps(result or {"status": "ok"})}]
                if i == len(results) - 1:
                    content.append(shot)
                payload.append({"type": "function_result", "name": call["name"],
                                "call_id": call["id"], "result": content})
            t = time.perf_counter()
            interaction = self.request(payload, interaction["id"])
            self.emit({"type": "turn", "n": turns, "model_ms": round((time.perf_counter() - t) * 1000)})
