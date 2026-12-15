"""Clickable controls of the foreground window from the OS accessibility tree.

Each provider returns rows of [name, x, y, width, height] relative to the
captured monitor, the same shape Codex's runner.decide() reads from the DOM
or Tk widgets. Any failure returns [] so the agent falls back to screenshots.
"""

from contextlib import nullcontext
import ctypes
import os
import sys
import threading
import time

MAX_NODES = 320
BUDGET_S = 0.24
TASKBAR_BUDGET_S = 0.08


def _keep(rows, mon):
    """Drop invisible, tiny, off-monitor and duplicate controls."""
    seen, out = set(), []
    left, top, width, height = mon["left"], mon["top"], mon["width"], mon["height"]
    for name, x, y, w, h in rows:
        name = " ".join(str(name).split())[:60]
        if not name or w < 6 or h < 6:
            continue
        x, y = x - left, y - top
        if x < 0 or y < 0 or x + w > width or y + h > height:
            continue
        key = (name.lower(), round(x / 4), round(y / 4))
        if key in seen:
            continue
        seen.add(key)
        out.append([name, x, y, w, h])
    return out[:80]


class WindowsLabels:
    """UI Automation (works for Win32, UWP, Electron and Chromium pages)."""

    KINDS = {"ButtonControl", "MenuItemControl", "ListItemControl", "HyperlinkControl",
             "TabItemControl", "CheckBoxControl", "RadioButtonControl", "TreeItemControl",
             "SplitButtonControl", "DataItemControl", "EditControl", "ComboBoxControl"}

    def __init__(self):
        import uiautomation as auto  # noqa: F401 - fail early when unavailable
        self.auto = auto
        self.relay_pid = int(os.environ.get("RELAY_UI_PID", "0") or 0)

    def _is_relay(self, hwnd, user32):
        if not hwnd:
            return True
        if self.relay_pid:
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self.relay_pid:
                return True
        buf = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, buf, 64)
        return buf.value.strip() == "Relay"

    def _target_root(self):
        """Return the foreground window, or the topmost visible app behind Relay."""
        auto = self.auto
        user32 = ctypes.windll.user32
        dwmapi = getattr(ctypes.windll, "dwmapi", None)
        fg = user32.GetForegroundWindow()
        if fg and not self._is_relay(fg, user32):
            ctrl = auto.ControlFromHandle(fg)
            if ctrl is not None:
                return ctrl
        # Walk Z-order from the top to find the real app behind Relay's overlay.
        GW_HWNDNEXT, GWL_EXSTYLE, WS_EX_TOOLWINDOW = 2, -20, 0x00000080
        DWMWA_CLOAKED = 14
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        hwnd = user32.GetTopWindow(None)
        while hwnd:
            if (user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd)
                    and not (user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)
                    and not self._is_relay(hwnd, user32)):
                cloaked = ctypes.c_int(0)
                if dwmapi:
                    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                if not cloaked.value:
                    rc = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc)) and (rc.right - rc.left) > 120 and (rc.bottom - rc.top) > 120:
                        ctrl = auto.ControlFromHandle(hwnd)
                        if ctrl is not None:
                            return ctrl
            hwnd = user32.GetWindow(hwnd, GW_HWNDNEXT)
        return auto.GetForegroundControl()

    def _walk_bfs(self, root, max_depth, budget_s, max_items, prefix=""):
        """Breadth-first UIA walk: finds top toolbars/tabs/buttons/taskbar fast without deep traps."""
        rows, visited = [], 0
        stop = time.perf_counter() + budget_s
        queue = [(root, 0)]
        while queue and visited < MAX_NODES and len(rows) < max_items and time.perf_counter() < stop:
            ctrl, depth = queue.pop(0)
            visited += 1
            if depth > 0:
                try:
                    if ctrl.IsOffscreen:
                        continue
                    ctype = ctrl.ControlTypeName
                    if ctype in self.KINDS:
                        name = (ctrl.Name or "").strip()
                        if name:
                            r = ctrl.BoundingRectangle
                            if r.width() >= 6 and r.height() >= 6:
                                label = f"{prefix}{name}" if prefix else name
                                rows.append([label, r.left, r.top, r.width(), r.height()])
                except Exception:  # noqa: BLE001 - stale COM node
                    continue
            if depth >= max_depth:
                continue
            try:
                child = ctrl.GetFirstChildControl()
                while child is not None and time.perf_counter() < stop:
                    queue.append((child, depth + 1))
                    child = child.GetNextSiblingControl()
            except Exception:  # noqa: BLE001
                continue
        return rows

    def __call__(self, mon):
        auto = self.auto
        rows = []
        in_worker = threading.current_thread() is not threading.main_thread()
        with (auto.UIAutomationInitializerInThread() if in_worker else nullcontext()):
            # 1. Scan active target window (behind Relay) with fast BFS.
            root = self._target_root()
            if root is not None:
                rows.extend(self._walk_bfs(root, max_depth=9, budget_s=BUDGET_S, max_items=60))
            # 2. Also scan the Windows Taskbar (Start, pinned/open apps, tray) in <= 80 ms.
            try:
                tb_hwnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
                if tb_hwnd:
                    tb = auto.ControlFromHandle(tb_hwnd)
                    if tb is not None:
                        rows.extend(self._walk_bfs(tb, max_depth=6, budget_s=TASKBAR_BUDGET_S,
                                                   max_items=25, prefix="Taskbar: "))
            except Exception:  # noqa: BLE001
                pass
        return _keep(rows, mon)


class MacLabels:
    """macOS Accessibility (needs the Accessibility permission Relay already asks for)."""

    ROLES = {"AXButton", "AXMenuItem", "AXLink", "AXCheckBox", "AXRadioButton",
             "AXPopUpButton", "AXMenuButton", "AXCell", "AXTab", "AXMenuBarItem"}

    def __init__(self):
        import ApplicationServices as ax
        from AppKit import NSWorkspace
        self.ax, self.ws = ax, NSWorkspace.sharedWorkspace()

    def attr(self, element, name):
        err, value = self.ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if err == 0 else None

    def point(self, value, kind):
        ok, v = self.ax.AXValueGetValue(value, kind, None)
        return v if ok else None

    def __call__(self, mon):
        ax = self.ax
        pid = self.ws.frontmostApplication().processIdentifier()
        queue, rows, seen = [ax.AXUIElementCreateApplication(pid)], 0, []
        stop = time.perf_counter() + BUDGET_S
        while queue and rows < MAX_NODES and time.perf_counter() < stop:
            element = queue.pop(0)
            rows += 1
            role = self.attr(element, "AXRole")
            if role in self.ROLES:
                name = (self.attr(element, "AXTitle") or self.attr(element, "AXDescription")
                        or self.attr(element, "AXValue") or "")
                pos, size = self.attr(element, "AXPosition"), self.attr(element, "AXSize")
                if name and pos is not None and size is not None:
                    p = self.point(pos, ax.kAXValueCGPointType)
                    s = self.point(size, ax.kAXValueCGSizeType)
                    if p and s:
                        seen.append([str(name), p.x, p.y, s.width, s.height])
            queue.extend(self.attr(element, "AXChildren") or [])
        return _keep(seen, mon)


class LinuxLabels:
    """AT-SPI (GTK, Qt, Chromium/Electron with accessibility enabled)."""

    ROLES = {"push button", "menu item", "link", "check box", "radio button",
             "page tab", "list item", "toggle button", "table cell"}

    def __init__(self):
        import pyatspi
        self.at = pyatspi

    def __call__(self, mon):
        at, rows, stop = self.at, [], time.perf_counter() + BUDGET_S
        desktop = at.Registry.getDesktop(0)
        active = None
        for app in desktop:
            for win in app or []:
                if win and win.getState().contains(at.STATE_ACTIVE):
                    active = win
        if active is None:
            return []
        queue = [active]
        while queue and len(rows) < MAX_NODES and time.perf_counter() < stop:
            node = queue.pop(0)
            if node.getRoleName() in self.ROLES and node.getState().contains(at.STATE_SHOWING):
                e = node.queryComponent().getExtents(at.DESKTOP_COORDS)
                rows.append([node.name, e.x, e.y, e.width, e.height])
            queue.extend(c for c in node if c is not None)
        return _keep(rows, mon)


def provider():
    """Best provider for this OS, or None when accessibility is unavailable."""
    kinds = {"win32": WindowsLabels, "darwin": MacLabels}.get(sys.platform, LinuxLabels)
    try:
        get = kinds()
    except Exception:  # noqa: BLE001 - missing module or permission: screenshots only
        return None

    def safe(mon):
        try:
            return get(mon)
        except Exception:  # noqa: BLE001
            return []
    return safe
