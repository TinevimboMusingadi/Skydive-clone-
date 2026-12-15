"""Exercise the native tab on a private X11 display without network access."""
import tkinter as tk
import dock

root = tk.Tk()
bar = dock.Dock(root)
root.update()
bar.canvas.event_generate('<Button-1>', x=bar.w-183, y=42)
root.update()
assert bar.entry.winfo_ismapped()
bar.entry.insert(0, 'Test')
bar.enter(None)
assert dock.Q.get_nowait() == ('Test', None)
bar.done()
bar.finish('connect', 'Connected three boxes')
bar.canvas.event_generate('<Button-1>', x=bar.w-146, y=42)
root.update()
assert bar.expanded and bar.panel.winfo_viewable()
panel = bar.panel.winfo_children()[0]
panel.event_generate('<Button-1>', x=bar.w-90, y=30)
root.update()
assert bar.quiet
bar.hide()
assert not bar.panel.winfo_viewable()
root.destroy()
print('Typing, history, and text-only toggle passed')
