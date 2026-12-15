"""Real desktop I/O: mss screenshots and pynput mouse/keyboard (Windows, macOS, Linux)."""

import time

from PIL import Image

from core import jpeg

KEYS = {
    "enter": "enter", "return": "enter", "tab": "tab", "space": "space", "esc": "esc",
    "escape": "esc", "backspace": "backspace", "delete": "delete", "del": "delete",
    "up": "up", "down": "down", "left": "left", "right": "right", "home": "home",
    "end": "end", "pageup": "page_up", "page_up": "page_up", "pagedown": "page_down",
    "page_down": "page_down", "ctrl": "ctrl", "control": "ctrl", "shift": "shift",
    "alt": "alt", "option": "alt", "cmd": "cmd", "command": "cmd", "meta": "cmd",
    "win": "cmd", "super": "cmd", "capslock": "caps_lock", "insert": "insert",
    **{f"f{i}": f"f{i}" for i in range(1, 13)},
}


class DesktopScreen:
    def __init__(self, monitor=1, before_capture=None, after_capture=None, settle=0.12):
        import mss
        from pynput import keyboard, mouse

        self.sct = mss.mss()
        self.mon = self.sct.monitors[monitor]
        self.mouse, self.kb = mouse.Controller(), keyboard.Controller()
        self.Button, self.Key = mouse.Button, keyboard.Key
        self.before, self.after, self.settle = before_capture, after_capture, settle

    def size(self):
        return self.mon["width"], self.mon["height"]

    def raw(self):
        if self.before:
            self.before()
        try:
            shot = self.sct.grab(self.mon)
        finally:
            if self.after:
                self.after()
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def capture(self):
        time.sleep(self.settle)  # let the UI react to the last action
        return jpeg(self.raw())

    def key(self, name):
        n = str(name).strip()
        mapped = KEYS.get(n.lower())
        return getattr(self.Key, mapped) if mapped else (n.lower() if len(n) == 1 else n)

    def at(self, px):
        self.mouse.position = (self.mon["left"] + px["x"], self.mon["top"] + px["y"])

    def do(self, name, args, px):
        B = self.Button
        if name in ("click", "double_click", "triple_click", "middle_click", "right_click"):
            self.at(px)
            button = B.right if name == "right_click" else B.middle if name == "middle_click" else B.left
            count = {"double_click": 2, "triple_click": 3}.get(name, 1)
            self.mouse.click(button, count)
        elif name == "move":
            self.at(px)
        elif name == "mouse_down":
            self.at(px)
            self.mouse.press(B.left)
        elif name == "mouse_up":
            self.at(px)
            self.mouse.release(B.left)
        elif name == "drag_and_drop":
            self.at(px)
            self.mouse.press(B.left)
            for i in range(1, 11):
                x = px["x"] + (px["x2"] - px["x"]) * i / 10
                y = px["y"] + (px["y2"] - px["y"]) * i / 10
                self.mouse.position = (self.mon["left"] + x, self.mon["top"] + y)
                time.sleep(0.01)
            self.mouse.release(B.left)
        elif name == "scroll":
            self.at(px)
            steps = max(1, int(args.get("magnitude_in_pixels", 300)) // 100)
            dx, dy = {"up": (0, steps), "down": (0, -steps),
                      "left": (-steps, 0), "right": (steps, 0)}[args.get("direction", "down")]
            self.mouse.scroll(dx, dy)
        elif name == "type":
            if px:
                self.at(px)
                self.mouse.click(B.left)
            self.kb.type(str(args.get("text", "")))
            if args.get("press_enter"):
                self.kb.tap(self.Key.enter)
        elif name == "press_key":
            self.kb.tap(self.key(args["key"]))
        elif name == "key_down":
            self.kb.press(self.key(args["key"]))
        elif name == "key_up":
            self.kb.release(self.key(args["key"]))
        elif name == "hotkey":
            keys = [self.key(k) for k in args.get("keys", [])]
            for k in keys:
                self.kb.press(k)
            for k in reversed(keys):
                self.kb.release(k)
        elif name == "wait":
            time.sleep(min(5, float(args.get("seconds", 1))))
        # open_app and take_screenshot need no local action: a fresh screenshot follows.
