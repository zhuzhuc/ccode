"""Disposable local GUI used by the opt-in native test. No files outside the fixture are read."""
import os
import sys
import tkinter as tk
from pathlib import Path


def main(folder, title, left, code):
    root = tk.Tk()
    root.title(title)
    (folder / "pid").write_text(str(os.getpid()), encoding="ascii")
    root.geometry("640x400+80+90")
    root.resizable(False, False)
    canvas = tk.Canvas(root, width=640, height=400, bg="white", highlightthickness=0)
    canvas.pack()
    canvas.create_text(320, 55, text="SELECT THE BLUE TILE", font=("Arial", 22))
    for x in (50, 350):
        color = "#104ae8" if (x == 50) == left else "#f36a10"
        canvas.create_rectangle(x, 110, x+240, 310, fill=color, outline=color)

    def clicked(event):
        x = 50 if left else 350
        ok = x < event.x < x+240 and 110 < event.y < 310
        with (folder / "clicks").open("a", encoding="utf-8") as log:
            log.write("blue\n" if ok else "miss\n")
        canvas.delete("all")
        canvas.create_text(320, 55, text="RECEIPT", font=("Arial", 22))
        canvas.create_text(320, 210, text=code if ok else "MISS", font=("Arial", 54))

    def tick():
        if (folder / "close").exists():
            root.destroy()
            return
        if (folder / "activate").exists():
            (folder / "activate").unlink()
            root.lift()
            root.focus_force()
        root.after(100, tick)

    canvas.bind("<Button-1>", clicked)
    root.after(330000, root.destroy)
    root.after(100, tick)
    root.mainloop()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3] == "1", sys.argv[4])
