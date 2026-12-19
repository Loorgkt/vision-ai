# Desktop GUI apps (Python tkinter)

## Structure (testable separation)
Keep logic in plain modules (model.py) and UI thin (ui.py). Tests cover model without a display.

## Tkinter basics
import tkinter as tk; root = tk.Tk(); label = tk.Label(root, text="Hi"); label.pack()
btn = tk.Button(root, text="Go", command=on_click); entry = tk.Entry(root); entry.get()

## Main loop and events
root.mainloop() starts the UI loop. root.after(ms, fn) schedules work.
State changes go through functions that UI buttons call — never inline logic in callbacks.

## Windows notes
Python + tkinter ships with python.org installers (works on Windows/macOS/Linux).
PyInstaller builds .exe locally: pyinstaller --onefile app.py (not possible server-side).

## Headless testing
UI code cannot run without a display; test the model layer and use stubs for widgets.
