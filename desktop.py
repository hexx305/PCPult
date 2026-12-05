"""Local window and tray for ПКПульт. No Telegram requests run on the UI thread."""
import ctypes
from pathlib import Path
from queue import Empty, Queue
import threading
try:
    import tkinter as tk
    from tkinter import ttk

    import panel
    import token_store
    from tray import Tray, show_existing
except ImportError:
    if __name__ == "__main__":
        ctypes.windll.user32.MessageBoxW(None, "Не удалось загрузить компоненты ПКПульта. "
                                         "Проверьте установку Python 3.13 x64 с Tcl/Tk и папку wheels.",
                                         "ПКПульт", 16)
        raise SystemExit(1)
    raise


class Desktop:
    def __init__(self, root):
        self.root = root
        self.events = Queue()
        self.timer = None
        self.running = False
        self.root.title("ПКПульт")
        self.root.minsize(515, 380)
        icon = Path(__file__).with_name("pcpult.ico")
        self.root.iconbitmap(str(icon))
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="ПКПульт", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Процесс для VPN в Happ").pack(anchor="w", pady=(8, 0))
        path = ttk.Entry(frame)
        path.insert(0, str(panel.process_path()))
        path.configure(state="readonly")
        path.pack(fill="x")
        self.form = ttk.Frame(frame)
        self.form.pack(fill="x", pady=10)
        self.token = tk.StringVar()
        self.remember = tk.BooleanVar()
        self.log = tk.Text(frame, height=6, width=62, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.log.pack(fill="both", expand=True)
        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=(12, 0))
        self.hide_button = ttk.Button(controls, text="Свернуть в трей", command=self.hide)
        self.hide_button.pack(side="left")
        ttk.Button(controls, text="Завершить ПКПульт", command=root.quit).pack(side="right")
        self.tray = None
        try:
            self.tray = Tray(icon, lambda: root.after_idle(self.show),
                             lambda: root.after_idle(root.quit), self.tray_lost)
        except Exception:
            self.tray_lost()
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Unmap>", self.on_unmap)
        try:
            self.saved = token_store.read_token()
        except (OSError, ValueError, ImportError) as exc:
            self.saved = None
            self.message(str(exc))
        if self.saved:
            self.saved_form()
        else:
            self.entry_form()
        root.after(100, self.drain)

    def message(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 50:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_form(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        for widget in self.form.winfo_children():
            widget.destroy()

    def saved_form(self):
        self.clear_form()
        self.message("Сохранённый бот подключится через 7 секунд.")
        connect = lambda: self.start(self.saved, False)
        ttk.Button(self.form, text="Подключиться сейчас", command=connect).pack(side="left")
        ttk.Button(self.form, text="Перезаписать токен", command=self.entry_form).pack(side="left", padx=6)
        self.timer = self.root.after(7000, connect)

    def entry_form(self):
        self.clear_form()
        self.token.set("")
        self.remember.set(bool(self.saved))
        ttk.Label(self.form, text="Токен от @BotFather").pack(anchor="w")
        entry = ttk.Entry(self.form, textvariable=self.token, show="•")
        entry.pack(fill="x")
        ttk.Checkbutton(self.form, text="Сохранить токен на этом ПК", variable=self.remember).pack(anchor="w")
        connect = lambda: self.start(self.token.get().strip(), self.remember.get())
        ttk.Button(self.form, text="Подключить", command=connect).pack(side="left")
        entry.bind("<Return>", lambda _: connect())
        entry.focus_set()

    def start(self, token, save):
        if self.running:
            return
        if not token:
            self.message("Введите токен от @BotFather.")
            return
        self.clear_form()
        self.token.set("")
        self.running = True
        threading.Thread(target=self.worker, args=(token, save), daemon=True).start()

    def worker(self, token, save):
        try:
            panel.run_bot(token, save, lambda text: self.events.put(("status", text)))
        except (panel.TelegramError, ValueError, OSError, ImportError) as exc:
            self.events.put(("error", str(exc)))
        except Exception as exc:
            # Only the type is safe to show for unexpected transport errors.
            self.events.put(("error", f"Ошибка подключения ({type(exc).__name__})."))

    def drain(self):
        while True:
            try:
                kind, text = self.events.get_nowait()
            except Empty:
                break
            self.message(text)
            if kind == "error":
                self.running = False
                self.show()
                self.entry_form()
        self.root.after(100, self.drain)

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def hide(self):
        if self.tray:
            self.root.withdraw()
        else:
            self.root.iconify()

    def on_unmap(self, event):
        if event.widget is self.root and self.tray:
            self.root.after_idle(self.hide_if_minimized)

    def hide_if_minimized(self):
        if self.root.state() == "iconic" and self.tray:
            self.root.withdraw()

    def tray_lost(self):
        self.tray = None
        self.hide_button.configure(state="disabled")
        self.show()
        self.message("Значок трея недоступен. Управление доступно в этом окне.")


def main():
    if show_existing():
        return
    root = tk.Tk()
    app = Desktop(root)
    try:
        root.mainloop()
    finally:
        if app.tray:
            app.tray.close()
        root.destroy()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, f"Не удалось открыть окно ПКПульта ({type(exc).__name__}). "
                                          "Проверьте установку Python с Tcl/Tk.", "ПКПульт", 16)
