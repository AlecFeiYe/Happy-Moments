"""Windows launcher for the bundled local journal."""

import os
from pathlib import Path
import sqlite3
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

from app import BASE_DIR, create_app, create_local_server, main


def launch():
    window = tk.Tk()
    window.withdraw()
    window.title("幸福日记")
    window.iconbitmap(default=str(BASE_DIR / "static" / "app-sunrise-bright.ico"))
    try:
        app = create_app()
        server, port = create_local_server(app, 5000, allow_fallback=True)
    except (OSError, RuntimeError, sqlite3.Error) as error:
        messagebox.showerror("幸福日记", f"暂时无法打开日记。\n\n{error}", parent=window)
        window.destroy()
        return

    address = f"http://127.0.0.1:{port}"
    data_dir = Path(app.config["DATABASE"]).resolve().parent
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    def open_journal():
        if not webbrowser.open(address):
            messagebox.showinfo("幸福日记", f"请在浏览器打开\n{address}", parent=window)

    def quit_journal():
        server.shutdown()
        server.server_close()
        window.destroy()

    frame = ttk.Frame(window, padding=24)
    frame.grid(sticky="nsew")
    ttk.Label(frame, text="幸福日记", font=("Microsoft YaHei UI", 18, "bold")).grid(sticky="w")
    ttk.Label(frame, text="记下那些想留住的时刻", padding=(0, 5, 0, 18)).grid(sticky="w")
    ttk.Button(frame, text="打开日记", command=open_journal).grid(row=2, column=0, sticky="ew")
    ttk.Button(frame, text="打开数据文件夹", command=lambda: os.startfile(data_dir)).grid(
        row=3, column=0, sticky="ew", pady=(8, 0)
    )
    ttk.Button(frame, text="退出", command=quit_journal).grid(row=4, column=0, sticky="ew", pady=(8, 0))
    window.resizable(False, False)
    window.protocol("WM_DELETE_WINDOW", quit_journal)
    window.deiconify()
    window.after(150, open_journal)
    window.mainloop()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        launch()
