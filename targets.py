import gc
import io
import os
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

from PIL import ImageGrab

WIDTH, HEIGHT = 960, 560
# Works from source and from a PyInstaller bundle.
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
# The Tk studio is captured from a dedicated X display, so it is Linux-only.
# RELAY_DESKTOP=0 hides it (the desktop app does this unless you opt in).
DESKTOP_SUPPORTED = sys.platform.startswith("linux") and os.getenv("RELAY_DESKTOP", "1") != "0"


def launch_chromium(p):
    """System Chromium, then Edge/Chrome (always present on Windows/macOS), then Playwright's own."""
    path = shutil.which("chromium") or shutil.which("chromium-browser")
    if path:
        return p.chromium.launch(executable_path=path)
    for channel in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=channel)
        except Exception:  # noqa: BLE001 - try the next browser
            pass
    return p.chromium.launch()
STAGES = [
    ("Choose artwork", ["Orbit", "Bloom", "Tide"]),
    ("Choose a typeface", ["Serif", "Mono", "Sans"]),
    ("Choose a format", ["Square", "Portrait", "Landscape"]),
]
TASKS = [
    ["Tide", "Mono", "Square"],
    ["Orbit", "Sans", "Portrait"],
    ["Bloom", "Serif", "Landscape"],
]


@contextmanager
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = launch_chromium(p)
        try:
            page = b.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            page.route(
                "**/*",
                lambda route: (
                    route.fulfill(path=str(ROOT / "static" / "forma.html"))
                    if route.request.url == "https://forma.test/"
                    else route.abort()
                ),
            )
            page.goto("https://forma.test/")

            def observe():
                state = page.evaluate("""() => ({
                    picks, buttons: [...document.querySelectorAll('button')].map(b => {
                        const {x,y,width,height}=b.getBoundingClientRect()
                        return [b.lastElementChild.textContent,x,y,width,height]
                    })
                })""")
                return state, page.screenshot()

            yield observe, page.mouse.click
        finally:
            b.close()


@contextmanager
def desktop():
    import tkinter as tk

    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{WIDTH}x{HEIGHT}+0+0")
    root.configure(bg="#eff1f8")
    picks, buttons = [], []

    def pick(label):
        picks.append(label)
        render()

    def render():
        buttons.clear()
        for child in root.winfo_children():
            child.destroy()

        def label(text, y, size):
            tk.Label(
                root,
                text=text,
                font=("DejaVu Sans", size, "bold"),
                bg="#eff1f8",
                fg="#22243c",
            ).place(x=52, y=y)

        label("Forma   /   Desktop studio", 42, 15)
        label(STAGES[len(picks)][0] if len(picks) < 3 else "Design ready", 138, 30)
        label("    /    ".join(picks), 450, 16)
        if len(picks) < 3:
            for i, name in enumerate(STAGES[len(picks)][1]):
                b = tk.Button(
                    root,
                    text=name,
                    font=("DejaVu Sans", 22, "bold"),
                    bg=["#ffc294", "#cbb5ff", "#93d9d9"][i],
                    command=lambda n=name: pick(n),
                )
                b.place(x=54 + 290 * i, y=240, width=270, height=150)
                buttons.append(b)

    def observe():
        root.update()
        boxes = [
            [b["text"], b.winfo_x(), b.winfo_y(), b.winfo_width(), b.winfo_height()]
            for b in buttons
        ]
        buf = io.BytesIO()
        ImageGrab.grab((0, 0, WIDTH, HEIGHT), xdisplay=root.winfo_screen()).save(
            buf, "PNG"
        )
        return {"picks": picks.copy(), "buttons": boxes}, buf.getvalue()

    def click(x, y):
        b = root.winfo_containing(x, y)
        if b in buttons:
            for event in ("<Enter>", "<ButtonPress-1>", "<ButtonRelease-1>"):
                b.event_generate(event, x=int(x) - b.winfo_x(), y=int(y) - b.winfo_y())

    try:
        render()
        yield observe, click
    finally:
        root.destroy()
        buttons.clear()
        gc.collect()
