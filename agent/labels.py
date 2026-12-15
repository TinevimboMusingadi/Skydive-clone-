"""Clickable controls of the foreground window from the OS accessibility tree.

Each provider returns rows of [name, x, y, width, height] relative to the
captured monitor, the same shape Codex's runner.decide() reads from the DOM
or Tk widgets. Any failure returns [] so the agent falls back to screenshots.
"""

import sys
import time

MAX_NODES = 600
BUDGET_S = 0.35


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
             "SplitButtonControl", "DataItemControl"}

    def __init__(self):
        import uiautomation as auto  # noqa: F401 - fail early when unavailable
        self.auto = auto

    def __call__(self, mon):
        auto, rows, stop = self.auto, [], time.perf_counter() + BUDGET_S
        root = auto.GetForegroundControl()
        if root is None:
            return []
        for control, _depth in auto.WalkControl(root, includeTop=False, maxDepth=14):
            if len(rows) >= MAX_NODES or time.perf_counter() > stop:
                break
            if control.ControlTypeName not in self.KINDS or control.IsOffscreen:
                continue
            r = control.BoundingRectangle
            rows.append([control.Name, r.left, r.top, r.width(), r.height()])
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
