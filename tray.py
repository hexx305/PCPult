"""Notification icon owned by the UI thread, with its own Win32 message window."""
import win32api
import win32con as wc
import win32gui as gui

CLASS = "TelegramPCPanel.NotificationWindow"
WAKE = wc.WM_APP + 20
NOTIFY = wc.WM_APP + 21


def show_existing():
    hwnd = gui.FindWindow(CLASS, "ПКПульт")
    if hwnd:
        gui.PostMessage(hwnd, WAKE, 0, 0)
    return bool(hwnd)


class Tray:
    def __init__(self, icon_path, show, quit_app, lost):
        self.show = show
        self.quit_app = quit_app
        self.lost = lost
        self.restart = gui.RegisterWindowMessage("TaskbarCreated")
        self.icon = gui.LoadImage(0, str(icon_path), wc.IMAGE_ICON, 0, 0,
                                  wc.LR_LOADFROMFILE | wc.LR_DEFAULTSIZE)
        cls = gui.WNDCLASS()
        cls.hInstance = win32api.GetModuleHandle(None)
        cls.lpszClassName = CLASS
        cls.lpfnWndProc = {NOTIFY: self.on_icon, WAKE: self.on_show, wc.WM_COMMAND: self.on_command,
                           self.restart: self.on_restart}
        gui.RegisterClass(cls)
        self.hwnd = gui.CreateWindow(CLASS, "ПКПульт", 0, 0, 0, 0, 0, 0, 0, cls.hInstance, None)
        self.add()

    def add(self):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        gui.Shell_NotifyIcon(gui.NIM_ADD, (self.hwnd, 1, flags, NOTIFY, self.icon, "ПКПульт"))

    def on_show(self, *args):
        self.show()
        return 0

    def on_restart(self, *args):
        try:
            self.add()
        except Exception:
            self.lost()
        return 0

    def on_icon(self, hwnd, message, code, event):
        if event == wc.WM_LBUTTONUP:
            self.show()
        elif event == wc.WM_RBUTTONUP:
            menu = gui.CreatePopupMenu()
            try:
                gui.AppendMenu(menu, wc.MF_STRING, 1, "Открыть ПКПульт")
                gui.AppendMenu(menu, wc.MF_STRING, 2, "Завершить ПКПульт")
                gui.SetForegroundWindow(hwnd)
                gui.TrackPopupMenu(menu, wc.TPM_RIGHTBUTTON, *gui.GetCursorPos(), 0, hwnd, None)
                gui.PostMessage(hwnd, wc.WM_NULL, 0, 0)
            finally:
                gui.DestroyMenu(menu)
        return 0

    def on_command(self, hwnd, message, code, param):
        action = code & 0xFFFF
        if action == 1:
            self.show()
        elif action == 2:
            self.quit_app()
        return 0

    def close(self):
        try:
            gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd, 1))
        finally:
            gui.DestroyWindow(self.hwnd)
            gui.DestroyIcon(self.icon)
