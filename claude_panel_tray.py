import ctypes as c
from ctypes import wintypes as w
from collections import deque


class IconData(c.Structure):
    _fields_ = [('cbSize', w.DWORD), ('hWnd', w.HWND), ('uID', w.UINT),
                ('uFlags', w.UINT), ('uCallbackMessage', w.UINT), ('hIcon', w.HICON),
                ('szTip', w.WCHAR * 128), ('dwState', w.DWORD), ('dwStateMask', w.DWORD),
                ('szInfo', w.WCHAR * 256), ('uVersion', w.UINT), ('szInfoTitle', w.WCHAR * 64),
                ('dwInfoFlags', w.DWORD), ('guid', c.c_byte * 16), ('hBalloonIcon', w.HICON)]


WndProc = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class Tray:
    MSG = 0x8041

    def __init__(self, root, quit_app):
        self.root, self.quit_app = root, quit_app
        self.active = False
        self.pending = deque()
        self.user = u = c.WinDLL('user32', use_last_error=True)
        shell = c.WinDLL('shell32', use_last_error=True)
        self.notify = shell.Shell_NotifyIconW
        self.notify.argtypes = [w.DWORD, c.POINTER(IconData)]
        self.notify.restype = w.BOOL
        u.GetParent.argtypes = [w.HWND]
        u.GetParent.restype = w.HWND
        u.LoadIconW.argtypes = [w.HINSTANCE, c.c_void_p]
        u.LoadIconW.restype = w.HICON
        u.SetWindowLongPtrW.argtypes = [w.HWND, c.c_int, c.c_void_p]
        u.SetWindowLongPtrW.restype = c.c_void_p
        u.CallWindowProcW.argtypes = [c.c_void_p, w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.CallWindowProcW.restype = c.c_ssize_t
        u.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
        u.RegisterWindowMessageW.restype = w.UINT
        u.CreatePopupMenu.restype = w.HMENU
        u.AppendMenuW.argtypes = [w.HMENU, w.UINT, c.c_size_t, w.LPCWSTR]
        u.GetCursorPos.argtypes = [c.POINTER(w.POINT)]
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.TrackPopupMenu.argtypes = [w.HMENU,w.UINT,c.c_int,c.c_int,c.c_int,w.HWND,c.c_void_p]
        u.TrackPopupMenu.restype = w.UINT
        u.DestroyMenu.argtypes = [w.HMENU]
        u.PostMessageW.argtypes = [w.HWND,w.UINT,w.WPARAM,w.LPARAM]
        root.update_idletasks()
        hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
        self.data = IconData(cbSize=c.sizeof(IconData), hWnd=hwnd, uID=1, uFlags=7,
                             uCallbackMessage=self.MSG, hIcon=u.LoadIconW(None, 32512),
                             szTip='Claude Code 控制台')
        self.taskbar_created = u.RegisterWindowMessageW('TaskbarCreated')
        self.callback = WndProc(self.wndproc)
        self.old_proc = u.SetWindowLongPtrW(hwnd, -4, c.cast(self.callback,c.c_void_p))
        if not self.old_proc:
            raise c.WinError(c.get_last_error())
        self.timer = root.after(80, self.drain)

    def drain(self):
        while self.pending and self.old_proc:
            self.pending.popleft()()
        if self.old_proc:
            self.timer = self.root.after(80, self.drain)

    def hide(self):
        if not self.active:
            if not self.notify(0, c.byref(self.data)):
                return False
            self.active = True
        self.root.withdraw()
        return True

    def restore(self):
        self.remove_icon()
        self.root.deiconify()
        self.root.lift()
        self.user.SetForegroundWindow(self.data.hWnd)

    def remove_icon(self):
        if self.active:
            self.notify(2, c.byref(self.data))
            self.active = False

    def dispose(self):
        self.remove_icon()
        self.root.after_cancel(self.timer)
        if self.old_proc:
            self.user.SetWindowLongPtrW(self.data.hWnd, -4, self.old_proc)
            self.old_proc = None

    def menu(self):
        u = self.user
        menu = u.CreatePopupMenu()
        if not menu:
            return
        try:
            u.AppendMenuW(menu, 0, 1, '打开控制台')
            u.AppendMenuW(menu, 0, 2, '退出控制台')
            pt = w.POINT()
            u.GetCursorPos(c.byref(pt))
            u.SetForegroundWindow(self.data.hWnd)
            chosen = u.TrackPopupMenu(menu, 0x0102, pt.x, pt.y, 0, self.data.hWnd, None)
        finally:
            u.DestroyMenu(menu)
            u.PostMessageW(self.data.hWnd, 0, 0, 0)
        if chosen == 1:
            self.restore()
        elif chosen == 2:
            self.quit_app()

    def wndproc(self, hwnd, msg, wp, lp):
        if msg == self.MSG:
            if lp == 0x0203:
                self.pending.append(self.restore)
            elif lp == 0x0205:
                self.pending.append(self.menu)
            return 0
        if msg == self.MSG + 1:
            self.pending.append(self.restore)
            return 0
        if msg == self.taskbar_created and self.active:
            if not self.notify(0, c.byref(self.data)):
                self.pending.append(self.restore)
        return self.user.CallWindowProcW(self.old_proc, hwnd, msg, wp, lp)
