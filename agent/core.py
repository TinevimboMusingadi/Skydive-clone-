"""Fast computer-use loop for the whole desktop (Gemini Interactions API).

One interaction per goal: the first request carries the goal and a screenshot,
every later request only carries function results plus one fresh screenshot via
previous_interaction_id. All function calls of a turn are executed before the
next screenshot is taken.
"""

import base64
import io
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote_plus

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from runner import decide  # noqa: E402 - Codex's Decisions shortcut, used unchanged

BASE = "https://generativelanguage.googleapis.com/"
API = BASE + "v1beta/interactions"
MAX_FAST = 12
STUCK_TURNS = 4  # consecutive turns with an unchanged screen before giving up  # Decisions clicks before handing over to Computer Use
MODEL = "gemini-3.5-flash-lite"  # fastest computer-use model; FAST/SMART modes override
MODELS = {"fast": ("gemini-3.5-flash-lite", "minimal"), "smart": ("gemini-4-hydrogen", "medium")}
CAPTURE = {"fast": (1024, 60), "smart": (1280, 68)}  # light JPEGs; too small costs extra turns
INSTANT_SHORTCUTS = {
    "scroll_down": ("scroll", {"direction": "down", "magnitude_in_pixels": 450}, "Scroll down"),
    "scroll_up": ("scroll", {"direction": "up", "magnitude_in_pixels": 450}, "Scroll up"),
    "press_enter": ("press_key", {"key": "enter"}, "Press Enter"),
    "go_back": ("go_back", {}, "Go back"),
    "new_tab": ("hotkey", {"keys": ["ctrl", "t"]}, "New tab"),
    "close_tab": ("hotkey", {"keys": ["ctrl", "w"]}, "Close tab"),
    "copy": ("hotkey", {"keys": ["ctrl", "c"]}, "Copy"),
    "paste": ("hotkey", {"keys": ["ctrl", "v"]}, "Paste"),
    "save": ("hotkey", {"keys": ["ctrl", "s"]}, "Save"),
    "undo": ("hotkey", {"keys": ["ctrl", "z"]}, "Undo"),
}
DIRECT_APPS = {
    "notepad", "calculator", "calc", "paint", "explorer", "file explorer", "files",
    "cmd", "command prompt", "terminal", "powershell", "chrome", "google chrome",
    "edge", "microsoft edge", "settings", "code", "vscode", "vs code",
    "text editor", "the text editor", "editor", "file manager", "the file manager",
    "the calculator", "the terminal",
}
DIRECT_SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "reddit": "https://www.reddit.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "whatsapp": "https://web.whatsapp.com",
}
SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={}",
    "google": "https://www.google.com/search?q={}",
    "github": "https://github.com/search?q={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "amazon": "https://www.amazon.com/s?k={}",
    "reddit": "https://www.reddit.com/search/?q={}",
}
SEARCH_RES = [
    re.compile(r"(?:open|go to|visit)\s+(?P<site>[a-z]+)(?:\.com)?\s+and\s+search\s+(?:it\s+)?(?:for\s+)?(?P<q>.+)"),
    re.compile(r"search\s+(?P<site>[a-z]+)(?:\.com)?\s+for\s+(?P<q>.+)"),
    re.compile(r"search\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in)\s+(?P<site>[a-z]+)(?:\.com)?"),
]
ALIASES = {
    "click_at": "click",
    "double_click_at": "double_click",
    "triple_click_at": "triple_click",
    "right_click_at": "right_click",
    "middle_click_at": "middle_click",
    "hover_at": "move",
    "move_mouse": "move",
    "type_text_at": "type",
    "type_text": "type",
    "key_combination": "hotkey",
    "scroll_at": "scroll",
    "scroll_document": "scroll",
    "wait_5_seconds": "wait",
    "drag": "drag_and_drop",
}
POINT = {"click", "double_click", "triple_click", "middle_click", "right_click",
         "mouse_down", "mouse_up", "move"}
ACTIONS = POINT | {"scroll", "type", "drag_and_drop", "wait", "press_key", "key_down",
                   "key_up", "hotkey", "take_screenshot", "open_app",
                   "open_web_browser", "navigate", "go_back", "go_forward"}
COMPOUND_RE = re.compile(r"((?:open|launch|start)\s+.+?)(?:,?\s+and(?:\s+then)?|,?\s+then|,)\s+(.+)", re.I)

SYSTEM = (
    "You are Relay, a fast desktop agent. Act immediately with the fewest steps. "
    "Prefer keyboard shortcuts when they are faster than clicking. Return several "
    "actions in one turn when you are confident about the outcome. Never use wait "
    "unless something is visibly loading. As soon as the screenshot shows the goal "
    "is complete, stop and reply with one short sentence describing what you did. "
    "To enter numbers or text in an app (a calculator, a form, a search box), focus it "
    "and use type or press_key instead of clicking on-screen keypads one key at a time."
)
OVERLAY_PROMPT = (
    "You are Relay Studio, drawing clean glowing annotations on a transparent overlay on top of the user's screen. "
    "Coordinates are normalized 0..1000 on both x (left->right) and y (top->bottom). "
    "Return ONE JSON object with keys: "
    "'reply' (one short friendly sentence), "
    "'clear' (boolean, true only if the user asked to replace/clear previous drawings), "
    "'shapes' (array of 1 to 6 shapes). "
    "Allowed shapes: "
    "{\"kind\":\"circle\",\"x\":cx,\"y\":cy,\"rx\":rx,\"ry\":ry,\"color\":\"mint|gold|pink|blue\"}, "
    "{\"kind\":\"label\",\"text\":\"SHORT TAG\",\"x\":tag_x,\"y\":tag_y,\"tx\":target_x,\"ty\":target_y,\"color\":\"mint|gold|pink|blue\"}, "
    "{\"kind\":\"box\",\"x\":left,\"y\":top,\"w\":width,\"h\":height,\"color\":\"mint|gold|pink|blue\"}, "
    "{\"kind\":\"stroke\",\"points\":[[x1,y1],[x2,y2],...],\"color\":\"mint|gold|pink|blue\"}. "
    "Place label tags slightly away from the target so the arrow points cleanly to (tx,ty) without covering it. "
    "Use concise UPPERCASE text for tags (e.g. 'CABIN', 'RIDGE', 'SAVE'). "
    "If what the user asked for is not visible in the screenshot, return an empty 'shapes' array "
    "and say in 'reply' that you can't see it. Output valid JSON only."
)
OVERLAY_COLORS = {"mint", "gold", "pink", "blue", "white"}
CLEAR_OVERLAY_RE = re.compile(
    r"^(?:clear|erase|remove|hide)\s+(?:all\s+)?(?:the\s+)?(?:overlay|drawings?|annotations?|highlights?|markings?|circles?|screen\s+drawings?)(?:\s+(?:on|from)\s+(?:the\s+)?screen)?$"
)
DRAW_OVERLAY_RE = re.compile(
    r"^(?:circle|highlight|underline|annotate|outline|point\s+(?:out|to)|put\s+a\s+(?:circle|box|label|arrow)|"
    r"draw\s+(?:a\s+)?(?:circle|box|arrow|line|stroke|label|callout|ring|around|on\s+(?:the\s+)?(?:screen|overlay)))\b"
)
APP_DRAW_RE = re.compile(r"\b(?:in|inside|on)\s+(?:paint|mspaint|inkscape|excalidraw|figma|photoshop|gimp|krita|whiteboard|canva)\b")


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
                 confirm=None, labels=None, threshold=0.85, decide_post=None, gen_post=None, speculate=False):
        self.key, self.screen, self.emit, self.stopped = key, screen, emit, stopped
        self.labels, self.threshold = labels, threshold
        self._decide_post = decide_post
        self._gen_post = gen_post
        self.speculate = speculate
        self.environment, self.max_turns = environment, max_turns
        self.mode = mode
        self.model, self.thinking = MODELS[mode]
        self.capture_opts = CAPTURE.get(mode, (960, 55))
        self.confirm = confirm or (lambda explanation: False)
        self.client = client or httpx.Client(http2=True, timeout=httpx.Timeout(45.0, connect=15.0))
        self._post = post

    def _http_post(self, url, payload, label):
        last_err = None
        for attempt in range(3):
            self.check()
            try:
                r = self.client.post(url, json=payload, headers={"x-goog-api-key": self.key})
            except (httpx.TimeoutException, httpx.TransportError) as err:
                last_err = err
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise ValueError(f"Network error ({label}): {err}") from None
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.6 * (attempt + 1))
                continue
            if not r.is_success:
                try:
                    msg = r.json()["error"]["message"]
                except Exception:  # noqa: BLE001
                    msg = r.text[:200]
                raise ValueError(f"Gemini HTTP {r.status_code}: {msg}")
            return r.json()
        raise ValueError(f"Network error ({label}): {last_err}")

    def post(self, body):
        if self._post:
            return self._post(body)
        return self._http_post(API, body, "interactions")

    def decide_post(self, endpoint, payload):
        if self._decide_post:
            return self._decide_post(endpoint, payload)
        return self._http_post(BASE + endpoint, payload, endpoint)

    def gen_post(self, model, payload):
        endpoint = f"v1beta/models/{model}:generateContent"
        if self._gen_post:
            return self._gen_post(endpoint, payload)
        return self._http_post(BASE + endpoint, payload, endpoint)

    @staticmethod
    def _pick_color(text):
        low = text.lower()
        for name, alias in (("gold", ("gold", "yellow", "amber")),
                            ("pink", ("pink", "red", "rose", "magenta")),
                            ("blue", ("blue", "cyan", "sky")),
                            ("white", ("white",))):
            if any(a in low for a in alias):
                return name
        return "mint"

    @staticmethod
    def _scale_shapes(raw_shapes, width, height):
        out = []
        sx = lambda v: max(0, min(width - 1, round(float(v) / 1000 * width)))
        sy = lambda v: max(0, min(height - 1, round(float(v) / 1000 * height)))
        for s in (raw_shapes or [])[:8]:
            if not isinstance(s, dict):
                continue
            kind = str(s.get("kind", "")).lower()
            color = str(s.get("color", "mint")).lower()
            if color not in OVERLAY_COLORS:
                color = "mint"
            try:
                if kind == "circle":
                    rx = max(14, round(float(s.get("rx", 60)) / 1000 * width))
                    ry = max(14, round(float(s.get("ry", s.get("rx", 60))) / 1000 * height))
                    out.append({"kind": "circle", "x": sx(s["x"]), "y": sy(s["y"]),
                                "rx": rx, "ry": ry, "color": color})
                elif kind == "box":
                    bw = max(16, round(float(s["w"]) / 1000 * width))
                    bh = max(16, round(float(s["h"]) / 1000 * height))
                    out.append({"kind": "box", "x": sx(s["x"]), "y": sy(s["y"]),
                                "w": bw, "h": bh, "color": color})
                elif kind == "label":
                    txt = " ".join(str(s.get("text", "")).split())[:42]
                    if not txt:
                        continue
                    tx = sx(s.get("tx", s["x"]))
                    ty = sy(s.get("ty", s["y"]))
                    out.append({"kind": "label", "text": txt, "x": sx(s["x"]), "y": sy(s["y"]),
                                "tx": tx, "ty": ty, "color": color})
                elif kind == "stroke":
                    pts = [[sx(p[0]), sy(p[1])] for p in (s.get("points") or [])
                           if isinstance(p, (list, tuple)) and len(p) >= 2]
                    if len(pts) >= 2:
                        out.append({"kind": "stroke", "points": pts[:64], "color": color})
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def draw_overlay(self, request):
        """Draw glowing Relay Studio annotations on the transparent screen overlay."""
        start = time.perf_counter()
        self.emit({"type": "start", "goal": request})
        low = " ".join(request.strip().split()).lower().rstrip(".!?")
        if CLEAR_OVERLAY_RE.fullmatch(low):
            self.emit({"type": "overlay", "op": "clear"})
            total = round((time.perf_counter() - start) * 1000)
            self.emit({"type": "done", "text": "Cleared overlay.", "ms": total, "turns": 0, "fast": 1})
            return "Cleared overlay."

        w, h = self.screen.size()
        color = self._pick_color(request)
        # Fast path: if the request targets a labeled UI control or taskbar button, skip screenshots!
        if self.labels:
            buttons = self.labels(self.monitor())
            if buttons:
                options = {f"button{i}": f"Highlight {row[0]}" for i, row in enumerate(buttons)}
                try:
                    answers = self.decide_post("v1beta/decisions", {
                        "model": "gemini-decision-1",
                        "input": f"Overlay draw request: {request}. Visible controls: {list(options.values())}",
                        "questions": {
                            "target": {
                                "type": "choice",
                                "instructions": "Pick the exact control to circle/label, or 'visual' if the request refers to an image, photo, chart, or non-button region.",
                                "criteria": {**options, "visual": "Not a labeled UI button; needs vision"},
                            },
                            "clear": {
                                "type": "noul",
                                "instructions": "Does exactly one visible UI control clearly match what the user wants highlighted?",
                            },
                        },
                    }).get("answers", {})
                    choice, clear = answers.get("target", {}), answers.get("clear", {})
                    code = choice.get("choice")
                    scores = [choice.get("confidence"), clear.get("noul"),
                              choice.get("probabilities", {}).get(code)]
                    if (
                        choice.get("type") == "choice"
                        and clear.get("type") == "noul"
                        and code in options
                        and all(type(v) in (float, int) and self.threshold <= v <= 1 for v in scores)
                    ):
                        label, bx, by, bw, bh = buttons[int(code[6:])]
                        cx, cy = int(bx + bw / 2), int(by + bh / 2)
                        rx, ry = max(24, int(bw / 2) + 14), max(20, int(bh / 2) + 12)
                        tag_y = max(36, by - 72) if by > 110 else min(h - 70, by + bh + 44)
                        tag_x = max(24, min(w - 220, cx - 70))
                        tag_txt = label.replace("Taskbar: ", "").upper()[:26]
                        shapes = [
                            {"kind": "circle", "x": cx, "y": cy, "rx": rx, "ry": ry, "color": color},
                            {"kind": "label", "text": tag_txt, "x": tag_x, "y": tag_y,
                             "tx": cx, "ty": by if by > 110 else by + bh, "color": color},
                        ]
                        ms = round((time.perf_counter() - start) * 1000)
                        self.emit({"type": "overlay", "op": "draw", "clear": False,
                                   "shapes": shapes, "route": "Decisions", "ms": ms})
                        text = f"Highlighted {label}."
                        self.emit({"type": "done", "text": text, "ms": ms, "turns": 0, "fast": 1})
                        return text
                except (ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
                    pass

        # Visual fallback: 1 light screenshot -> Gemini returns Relay Studio shapes in 0..1000 coords.
        self.check()
        shot = self.image()
        res = self.gen_post(self.model, {
            "contents": [{"parts": [
                {"text": f"{OVERLAY_PROMPT}\nUser request: {request}"},
                {"inlineData": {"mimeType": "image/jpeg", "data": shot["data"]}},
            ]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        })
        parts = res.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        raw_txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if raw_txt.startswith("```"):
            raw_txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_txt, flags=re.S).strip()
        parsed = json.loads(raw_txt or "{}")
        shapes = self._scale_shapes(parsed.get("shapes"), w, h)
        clear_first = bool(parsed.get("clear"))
        ms = round((time.perf_counter() - start) * 1000)
        if clear_first and not shapes:
            self.emit({"type": "overlay", "op": "clear"})
        elif shapes:
            self.emit({"type": "overlay", "op": "draw", "clear": clear_first,
                       "shapes": shapes, "route": "Vision", "ms": ms})
        reply = str(parsed.get("reply") or ("Drew on the screen." if shapes else "Nothing matched on screen.")).strip()
        self.emit({"type": "done", "text": reply, "ms": ms, "turns": 1})
        return reply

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

    def instant_local(self, goal):
        """Zero-network fast path for direct 'open <app/url>' commands on real desktop."""
        if not hasattr(self.screen, "_open_app"):
            return None
        g = " ".join(goal.strip().split())
        low = g.lower().rstrip(".!?")
        # Voice often adds "open a web browser and ..." in front of a site search.
        low = re.sub(r"^(?:open|launch|start)\s+(?:a|the|my)?\s*(?:web\s+)?browser\s*(?:,|and(?:\s+then)?|then)\s+", "", low)
        low = re.sub(r"\s+(?:in|on|using|with)\s+(?:a|the|my)?\s*(?:web\s+)?browser$", "", low)
        for pattern in SEARCH_RES:
            m = pattern.fullmatch(low)
            if m and m.group("site") in SEARCH_URLS:
                query = re.sub(r"^(?:the|a|an)\s+", "", m.group("q")).strip()
                url = SEARCH_URLS[m.group("site")].format(quote_plus(query))
                self.emit({"type": "action", "name": "navigate", "intent": f"Search {m.group('site')} for {query}",
                           "route": "Decisions", "ms": 1, "text": None})
                self.screen.do("navigate", {"url": url}, {})
                site = {"youtube": "YouTube", "github": "GitHub"}.get(m.group("site"), m.group("site").capitalize())
                return f"Searched {site} for {query}."
        m_url = re.fullmatch(r"(?:open|go to|visit|launch)\s+(https?://\S+)", low)
        if m_url:
            url = g.split()[-1].rstrip(".!?")
            self.emit({"type": "action", "name": "navigate", "intent": f"Open {url}",
                       "route": "Decisions", "ms": 1, "text": None})
            self.screen.do("navigate", {"url": url}, {})
            return f"Opened {url}."
        m_site = re.fullmatch(r"(?:open|go to|visit|launch)\s+([a-z0-9-]+(?:\.[a-z]{2,})?)", low)
        if m_site:
            target = m_site.group(1)
            if target in DIRECT_SITES:
                url = DIRECT_SITES[target]
                self.emit({"type": "action", "name": "navigate", "intent": f"Open {target}",
                           "route": "Decisions", "ms": 1, "text": None})
                self.screen.do("navigate", {"url": url}, {})
                return f"Opened {target}."
            if "." in target and not target.endswith(".exe"):
                url = "https://" + target
                self.emit({"type": "action", "name": "navigate", "intent": f"Open {target}",
                           "route": "Decisions", "ms": 1, "text": None})
                self.screen.do("navigate", {"url": url}, {})
                return f"Opened {target}."
        m_app = re.fullmatch(r"(?:open|launch|start|run)\s+(.+?)(?:\s+(?:for me|please|now))?", low)
        app_name = m_app and re.sub(r"^(?:up\s+)?(?:(?:the|my|a)\s+)?(?:default\s+|system\s+)?|\s+(?:app|application|program)$|\s+(?:for me|please)$", "",
                                    m_app.group(1)).strip()
        if app_name and (app_name in DIRECT_APPS or "the " + app_name in DIRECT_APPS):
            self.emit({"type": "action", "name": "open_app", "intent": f"Open {app_name}",
                       "route": "Decisions", "ms": 1, "text": None})
            self.screen.do("open_app", {"app_name": app_name}, {})
            return f"Opened {app_name}."
        return None

    def decide_step(self, goal, done, buttons):
        """One-shot Decisions call: picks next click/shortcut AND whether it finishes the goal."""
        options = {f"button{i}": f"Click {row[0]}" for i, row in enumerate(buttons)}
        # Include instant desktop shortcuts only when running with live Decisions (not mocked button-only tests)
        shortcut_opts = {k: v[2] for k, v in INSTANT_SHORTCUTS.items()}
        criteria = {**options, **shortcut_opts, "done": "Goal is already complete", "other": "Need visual/typing fallback"}
        answers = self.decide_post("v1beta/decisions", {
            "model": "gemini-decision-1",
            "input": f"Goal: {goal}. Already done: {done}. Visible controls: {list(options.values())}",
            "questions": {
                "next": {
                    "type": "choice",
                    "instructions": "Choose the single best next click or desktop shortcut to complete the goal.",
                    "criteria": criteria,
                },
                "clear": {
                    "type": "noul",
                    "instructions": "Does exactly one option clearly match the next required step?",
                },
                "final": {
                    "type": "noul",
                    "instructions": "Will doing that chosen option completely finish the user's goal with no more steps left?",
                },
            },
        }).get("answers", {})
        choice, clear = answers.get("next", {}), answers.get("clear", {})
        final_val = answers.get("final", {}).get("noul")
        is_final = type(final_val) in (float, int) and final_val >= 0.82
        code = choice.get("choice")
        scores = [
            choice.get("confidence"),
            clear.get("noul"),
            choice.get("probabilities", {}).get(code),
        ]
        if (
            choice.get("type") != "choice"
            or clear.get("type") != "noul"
            or not all(type(v) in (float, int) and self.threshold <= v <= 1 for v in scores)
        ):
            return None, False
        if code == "done":
            return ("done", None), True
        if code in options:
            return ("button", buttons[int(code[6:])]), is_final
        if code in INSTANT_SHORTCUTS:
            return ("shortcut", code), is_final
        return None, False

    def fast_clicks(self, goal):
        """Codex's Decisions route on accessibility labels + taskbar + shortcuts. Returns (done, finished)."""
        done = []
        if not self.labels:
            return done, False
        for _ in range(MAX_FAST):
            self.check()
            start = time.perf_counter()
            buttons = self.labels(self.monitor())
            action, is_final = None, False
            if buttons:
                try:
                    action, is_final = self.decide_step(goal, done, buttons)
                except (ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
                    action, is_final = None, False
            if action is None:
                try:
                    finished = bool(done) and self.complete(goal, done, buttons)
                except (ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
                    finished = False
                return done, finished
            kind, payload = action
            if kind == "done":
                return done, True
            if kind == "button":
                label, x, y, w, h = payload
                if done and label == done[-1]:
                    return done, False
                px = {"x": int(x + w / 2), "y": int(y + h / 2)}
                self.emit({"type": "action", "name": "click", "intent": f"Click {label}", "route": "Decisions",
                           "ms": round((time.perf_counter() - start) * 1000), **px, "text": None})
                self.check()
                self.screen.do("click", {}, px)
                done.append(label)
            elif kind == "shortcut":
                act_name, act_args, desc = INSTANT_SHORTCUTS[payload]
                w, h = self.screen.size()
                px = {"x": w // 2, "y": h // 2} if act_name == "scroll" else {}
                self.emit({"type": "action", "name": act_name, "intent": desc, "route": "Decisions",
                           "ms": round((time.perf_counter() - start) * 1000), **px, "text": None})
                self.check()
                self.screen.do(act_name, act_args, px)
                done.append(desc)
            if is_final:
                return done, True
            time.sleep(0.08)  # brief redraw settle before reading labels again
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

    last_capture_ms = 0
    last_data = None

    def image(self):
        t = time.perf_counter()
        try:
            w, q = self.capture_opts
            raw = self.screen.capture(width=w, quality=q)
        except TypeError:
            raw = self.screen.capture()
        self.last_capture_ms = round((time.perf_counter() - t) * 1000)
        self.last_data = base64.b64encode(raw).decode()
        return {"type": "image", "mime_type": "image/jpeg", "data": self.last_data}

    def execute(self, call):
        raw_name, args = call.get("name"), dict(call.get("arguments") or {})
        name = ALIASES.get(raw_name, raw_name)
        if name not in ACTIONS:
            raise ValueError(f"Unsupported action {raw_name}")
        if raw_name == "wait_5_seconds" and "seconds" not in args:
            args["seconds"] = 5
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
        elif name == "scroll":
            if "x" in args and "y" in args:
                px = {"x": scale(args["x"], w), "y": scale(args["y"], h)}
            else:
                px = {"x": w // 2, "y": h // 2}
        elif name == "drag_and_drop":
            sx = args.get("start_x", args.get("x"))
            sy = args.get("start_y", args.get("y"))
            ex = args.get("end_x", args.get("destination_x"))
            ey = args.get("end_y", args.get("destination_y"))
            px = {"x": scale(sx, w), "y": scale(sy, h),
                  "x2": scale(ex, w), "y2": scale(ey, h)}
        elif name == "type" and "x" in args and "y" in args:
            px = {"x": scale(args["x"], w), "y": scale(args["y"], h)}
        self.emit({"type": "action", "name": name, "intent": args.get("intent", ""), **px,
                   "text": args.get("text") if name == "type" else None})
        self.check()
        try:
            self.screen.do(name, args, px)
        except Stopped:
            raise
        except Exception as err:  # noqa: BLE001 - let the model see the failure and adapt
            result["error"] = f"{name} failed: {err}"
        return result

    def run(self, goal):
        low = " ".join(goal.strip().split()).lower().rstrip(".!?")
        if CLEAR_OVERLAY_RE.fullmatch(low) or (DRAW_OVERLAY_RE.match(low) and not APP_DRAW_RE.search(low)):
            return self.draw_overlay(goal)
        start = time.perf_counter()
        self.emit({"type": "start", "goal": goal})
        instant = self.instant_local(goal)
        if instant:
            total = round((time.perf_counter() - start) * 1000)
            self.emit({"type": "done", "text": instant, "ms": total, "turns": 0, "fast": 1})
            return instant
        # "Open X and do Y": open X instantly, then let the model do only Y.
        split = COMPOUND_RE.fullmatch(" ".join(goal.strip().split()))
        if split:
            opened = self.instant_local(split.group(1))
            if opened:
                self.check()
                time.sleep(1.2)  # let the window appear before the first screenshot
                goal = (f"{opened} Its window is in front with keyboard focus: type into it directly "
                        f"(for a calculator, type the expression such as 12*3 and press Enter) instead of "
                        f"clicking its buttons. Task: {split.group(2)}")
        # Race: while the Decisions route reads labels, the first Computer Use turn is
        # already in flight. If Decisions clicks nothing, its answer is used as-is.
        early = None
        if self.speculate and self.labels:
            first = [{"type": "text", "text": goal}, self.image()]
            early = ThreadPoolExecutor(1).submit(self.request, first)
        done, finished = self.fast_clicks(goal)
        if finished:
            text = f"Done: {', '.join(done)}." if done else "Done."
            total = round((time.perf_counter() - start) * 1000)
            self.emit({"type": "done", "text": text, "ms": total, "turns": 0, "fast": len(done)})
            return text
        prompt = goal
        if done:
            prompt += (f"\nAlready done by a faster route: clicked {', '.join(done)}. "
                       "Check the screen and finish whatever is left.")
        interaction = None
        if early is not None and not done:
            try:
                interaction = early.result()
            except Stopped:
                raise
            except Exception:  # noqa: BLE001 - retry below without the race
                interaction = None
        if interaction is None:
            interaction = self.request([{"type": "text", "text": prompt}, self.image()])
        turns, unchanged, last_shot = 0, 0, self.last_data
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
            # Cheap stuck detector: identical pixels give identical JPEG bytes.
            same = shot["data"] == last_shot and not any(
                ALIASES.get(c.get("name"), c.get("name")) in ("wait", "take_screenshot") for c, _ in results)
            last_shot, unchanged = shot["data"], (unchanged + 1 if same else 0)
            if unchanged >= STUCK_TURNS:
                raise ValueError("Stuck: the screen stopped changing, so I stopped. "
                                 "The page may not have loaded or the target isn't there.")
            payload = []
            for i, (call, result) in enumerate(results):
                note = dict(result or {"status": "ok"})
                if same:
                    note["screen_changed"] = False
                    note["note"] = "The screen did not change after this action. Try something different or report that it can't be done."
                content = [{"type": "text", "text": json.dumps(note)}]
                if i == len(results) - 1:
                    content.append(shot)
                payload.append({"type": "function_result", "name": call["name"],
                                "call_id": call["id"], "result": content})
            t = time.perf_counter()
            interaction = self.request(payload, interaction["id"])
            self.emit({"type": "turn", "n": turns, "model_ms": round((time.perf_counter() - t) * 1000),
                       "capture_ms": self.last_capture_ms})
