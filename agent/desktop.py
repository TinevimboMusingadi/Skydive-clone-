"""Real desktop I/O: mss screenshots and pynput mouse/keyboard (Windows, macOS, Linux)."""

import os
import subprocess
import sys
import threading
import time
import webbrowser

from PIL import Image

from core import jpeg

WIN_APPS = {
    "notepad": "notepad.exe",
    "text editor": "notepad.exe",
    "editor": "notepad.exe",
    "file manager": "explorer.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "browser": "msedge.exe",
    "settings": "ms-settings:",
    "code": "code",
    "vscode": "code",
    "vs code": "code",
}

BROWSERS = {"browser", "web browser", "chrome", "google chrome", "chromium", "firefox",
            "edge", "microsoft edge", "the browser"}

LINUX_APPS = {
    "terminal": ["x-terminal-emulator", "gnome-terminal", "konsole", "xterm"],
    "files": ["nautilus", "dolphin", "thunar", "pcmanfm"],
    "file explorer": ["nautilus", "dolphin", "thunar", "pcmanfm"],
    "explorer": ["nautilus", "dolphin", "thunar", "pcmanfm"],
    "calculator": ["gnome-calculator", "kcalc", "galculator", "xcalc"],
    "calc": ["gnome-calculator", "kcalc", "galculator", "xcalc"],
    "chrome": ["google-chrome", "chromium", "chromium-browser"],
    "google chrome": ["google-chrome", "chromium", "chromium-browser"],
    "edge": ["microsoft-edge"],
    "microsoft edge": ["microsoft-edge"],
    "code": ["code"], "vscode": ["code"], "vs code": ["code"],
    "notepad": ["gedit", "gnome-text-editor", "kate", "mousepad", "l3afpad", "leafpad"],
    "text editor": ["gnome-text-editor", "gedit", "kate", "mousepad", "l3afpad", "leafpad"],
    "editor": ["gnome-text-editor", "gedit", "kate", "mousepad", "l3afpad", "leafpad"],
    "file manager": ["nautilus", "dolphin", "thunar", "pcmanfm"],
    "settings": ["gnome-control-center", "systemsettings"],
}

KEYS = {
    "enter": "enter", "return": "enter", "tab": "tab", "space": "space", "esc": "esc",
    "escape": "esc", "backspace": "backspace", "delete": "delete", "del": "delete",
    "up": "up", "down": "down", "left": "left", "right": "right", "home": "home",
    "end": "end", "pageup": "page_up", "page_up": "page_up", "pagedown": "page_down",
    "page_down": "page_down", "ctrl": "ctrl", "control": "ctrl", "shift": "shift",
    "alt": "alt", "option": "alt", "cmd": "cmd", "command": "cmd", "meta": "cmd",
    "win": "cmd", "super": "cmd", "capslock": "caps_lock", "insert": "insert",
    "mod1": "alt", "mod4": "cmd", "windows": "cmd", "hyper": "cmd", "altgr": "alt_gr",
    "iso_level3_shift": "alt_gr", "prior": "page_up", "next": "page_down", "pgup": "page_up",
    "pgdn": "page_down", "ins": "insert", "printscreen": "print_screen", "print": "print_screen",
    **{f"f{i}": f"f{i}" for i in range(1, 13)},
}


class DesktopScreen:
    def __init__(self, monitor=1, before_capture=None, after_capture=None, settle=0.05, host_capture=None):
        import mss
        from pynput import keyboard, mouse

        with mss.mss() as sct:
            self.mon = dict(sct.monitors[monitor])
        self.mouse, self.kb = mouse.Controller(), keyboard.Controller()
        self.Button, self.Key = mouse.Button, keyboard.Key
        self.before, self.after, self.settle = before_capture, after_capture, settle
        self.host_capture = host_capture

    def size(self):
        return self.mon["width"], self.mon["height"]

    def raw(self):
        import mss
        from PIL import ImageGrab

        if self.before:
            self.before()
        try:
            # Always create a fresh mss context on the calling thread (Windows GDI DCs are thread-bound).
            try:
                with mss.mss() as sct:
                    shot = sct.grab(self.mon)
                return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            except Exception:  # noqa: BLE001 - fall back to ImageGrab if GDI CAPTUREBLT fails
                bbox = (
                    self.mon["left"],
                    self.mon["top"],
                    self.mon["left"] + self.mon["width"],
                    self.mon["top"] + self.mon["height"],
                )
                return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
        finally:
            if self.after:
                self.after()

    def capture(self, width=1280, quality=72):
        """mss in-process (~30 ms). Electron's desktopCapturer round trip costs 0.3-1 s a
        shot on Windows, so it is only used when the local grab fails or comes back black."""
        time.sleep(self.settle)  # let the UI react to the last action
        if self.host_capture and getattr(self, "use_host", False):
            data = self.host_capture(width, quality)
            if data:
                return data
        try:
            image = self.raw()
            if self.host_capture and max(image.convert("L").resize((32, 18)).getextrema()) < 8:
                raise ValueError("black capture")
            return jpeg(image, width=width, quality=quality)
        except Exception:  # noqa: BLE001
            if not self.host_capture:
                raise
            self.use_host = True
            data = self.host_capture(width, quality)
            if not data:
                raise
            return data

    def key(self, name):
        """Model key names ("Control_L", "ctrl", "Page_Down", "a") -> pynput keys."""
        n = str(name).strip()
        if len(n) == 1:
            return n.lower() if n.isalpha() else n
        low = n.lower().replace("-", "_")
        side = low.endswith(("_l", "_r"))
        base = (low[:-2] if side else low).removeprefix("kp_")
        mapped = KEYS.get(base) or KEYS.get(base.replace("_", "")) or base
        if side and mapped in ("ctrl", "shift", "alt", "cmd"):
            mapped += low[-2:]
        key = getattr(self.Key, mapped, None) or getattr(self.Key, base, None)
        if key is None:
            raise ValueError(f"Unknown key {name!r}")
        return key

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
            if px:
                self.at(px)
            mag = args.get("magnitude_in_pixels", args.get("magnitude", 300))
            steps = max(1, int(mag) // 100)
            direction = str(args.get("direction", "down")).lower()
            dx, dy = {"up": (0, steps), "down": (0, -steps),
                      "left": (-steps, 0), "right": (steps, 0)}.get(direction, (0, -steps))
            self.mouse.scroll(dx, dy)
        elif name == "type":
            if px:
                self.at(px)
                self.mouse.click(B.left)
            if args.get("clear_before_typing"):
                mod = self.Key.cmd if sys.platform == "darwin" else self.Key.ctrl
                self.kb.press(mod)
                self.kb.tap("a")
                self.kb.release(mod)
                self.kb.tap(self.Key.backspace)
            self._type(str(args.get("text", "")))
            if args.get("press_enter"):
                self.kb.tap(self.Key.enter)
        elif name == "press_key":
            raw_key = args.get("key") or args.get("keys") or ""
            if isinstance(raw_key, str) and "+" in raw_key and len(raw_key) > 1:
                self._combo(raw_key.split("+"))
            else:
                self.kb.tap(self.key(raw_key))
        elif name == "key_down":
            self.kb.press(self.key(args["key"]))
        elif name == "key_up":
            self.kb.release(self.key(args["key"]))
        elif name == "hotkey":
            raw_keys = args.get("keys", [])
            if isinstance(raw_keys, str):
                raw_keys = [k.strip() for k in raw_keys.split("+") if k.strip()]
            self._combo(raw_keys)
        elif name == "go_back":
            self._combo(["cmd", "["] if sys.platform == "darwin" else ["alt", "left"])
        elif name == "go_forward":
            self._combo(["cmd", "]"] if sys.platform == "darwin" else ["alt", "right"])
        elif name == "open_web_browser":
            self._browse("https://www.google.com")
        elif name == "navigate":
            url = str(args.get("url", "")).strip()
            if url.startswith(("https://", "http://")):
                self._browse(url)
        elif name == "open_app":
            app_name = str(args.get("app_name") or args.get("name") or args.get("app") or "").strip()
            if app_name:
                self._open_app(app_name)
        elif name == "wait":
            time.sleep(min(5, float(args.get("seconds", 1))))
        # take_screenshot needs no local action: a fresh screenshot follows.

    def _combo(self, raw_keys):
        keys = [self.key(k) for k in raw_keys]
        for k in keys:
            self.kb.press(k)
        for k in reversed(keys):
            self.kb.release(k)

    @staticmethod
    def _browse(url):
        """webbrowser.open can block until the browser exits (e.g. a $BROWSER command line)."""
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        time.sleep(0.3)

    def _type(self, text):
        """Type text. On X11 every character goes through XTest: pynput sends plain characters
        with XSendEvent, which xterm and many other apps silently ignore."""
        if not sys.platform.startswith("linux") or os.environ.get("WAYLAND_DISPLAY"):
            self.kb.type(text)
            return
        try:
            from Xlib import X, XK, display as xdisplay
            from Xlib.ext import xtest
        except ImportError:
            self.kb.type(text)
            return
        if getattr(self, "_xd", None) is None:
            self._xd = xdisplay.Display()
        d = self._xd
        shift = d.keysym_to_keycode(XK.XK_Shift_L)
        named = {"\n": XK.XK_Return, "\t": XK.XK_Tab, "\b": XK.XK_BackSpace}
        for ch in text:
            sym = named.get(ch) or (ord(ch) if ord(ch) < 0x100 else 0x01000000 + ord(ch))
            code = d.keysym_to_keycode(sym)
            if not code:  # not on this keyboard layout: let pynput borrow a keycode
                d.sync()
                self.kb.type(ch)
                continue
            shifted = d.keycode_to_keysym(code, 0) != sym and d.keycode_to_keysym(code, 1) == sym
            if shifted:
                xtest.fake_input(d, X.KeyPress, shift)
            xtest.fake_input(d, X.KeyPress, code)
            xtest.fake_input(d, X.KeyRelease, code)
            if shifted:
                xtest.fake_input(d, X.KeyRelease, shift)
            d.sync()
            time.sleep(0.004)

    def _open_app(self, app_name):
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", app_name], stdin=subprocess.DEVNULL)
            return
        if sys.platform.startswith("linux"):
            import shutil
            low = app_name.lower()
            if low in BROWSERS:  # the user's default browser, launched the way the desktop does it
                self._browse("about:blank")
                return
            # A named app that isn't installed (e.g. "gedit") falls back to its category's apps.
            same_kind = [exe for apps in LINUX_APPS.values() if low in apps for exe in apps]
            for exe in LINUX_APPS.get(low, []) + [low, low.replace(" ", "-")] + same_kind:
                path = shutil.which(exe)
                if path:
                    subprocess.Popen([path], start_new_session=True, cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
            if shutil.which("gtk-launch") and subprocess.run(
                    ["gtk-launch", low], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=5).returncode == 0:
                return
            raise ValueError(f"No app called '{app_name}' is installed. Try another name, e.g. 'text editor'.")
        if sys.platform == "win32":
            target = WIN_APPS.get(app_name.lower())
            if target:
                try:
                    os.startfile(target)
                    return
                except OSError:
                    pass
            try:
                subprocess.Popen(["cmd", "/c", "start", "", app_name], stdin=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                pass
