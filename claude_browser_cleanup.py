"""Open browser-native, site-specific data controls. Never edit profile databases."""
from pathlib import Path
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk
import winreg

DOMAINS = ('claude.ai', 'claude.com', 'anthropic.com')
BROWSERS = (
    ('Chrome', 'chrome.exe', r'Google\Chrome\Application\chrome.exe',
     ('chrome://settings/content/all?searchSubpage=claude', 'chrome://settings/content/all?searchSubpage=anthropic'),
     '在两个已筛选的标签页中，只删除下方列出的域名。'),
    ('Edge', 'msedge.exe', r'Microsoft\Edge\Application\msedge.exe',
     ('edge://settings/siteData',), '在“查看所有 Cookie 和站点数据”中逐一搜索并删除。'),
    ('Firefox', 'firefox.exe', r'Mozilla Firefox\firefox.exe',
     ('about:preferences#privacy',), '找到“Cookie 和网站数据”，打开“管理数据／清除特定网站的数据”。'),
)


def find_browser(exe, relative):
    candidates = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, rf'Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}', 0, winreg.KEY_READ | view) as key:
                    candidates.append(os.path.expandvars(winreg.QueryValue(key, None)).strip('"'))
            except (OSError, TypeError):
                continue
    for key in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)'):
        if os.environ.get(key):
            candidates.append(Path(os.environ[key]) / relative)
    if shutil.which(exe):
        candidates.append(shutil.which(exe))
    for path in map(Path, candidates):
        if path.is_absolute() and path.name.lower() == exe and path.is_file():
            return path
    return None


def installed():
    result = []
    for name, exe, relative, urls, guide in BROWSERS:
        path = find_browser(exe, relative)
        if path:
            result.append((name, path, urls, guide))
    return result


def open_settings(selected):
    opened, failed = [], []
    for name, exe, urls, _ in selected:
        try:
            subprocess.Popen([str(exe), *urls])
        except OSError:
            failed.append(name)
        else:
            opened.append(name)
    return opened, failed


def show_browser_cleanup(root, on_status):
    browsers = installed()
    if not browsers:
        messagebox.showinfo('浏览器清理', '未找到可用的 Chrome、Edge 或 Firefox。', parent=root)
        return
    dialog = tk.Toplevel(root)
    dialog.title('清理 Claude 浏览器登录状态')
    dialog.transient(root)
    dialog.resizable(False, False)
    dialog.configure(bg='#1B2731')
    frame = tk.Frame(dialog, bg='#1B2731', padx=18, pady=16)
    frame.pack(fill='both', expand=True)

    def label(text, color='#E2EAF0', size=10, bold=False):
        tk.Label(frame, text=text, bg='#1B2731', fg=color, wraplength=380, justify='left',
                 font=('Microsoft YaHei UI', size, 'bold' if bold else 'normal')).pack(anchor='w', pady=(0, 5))

    label('选择要清理的浏览器', size=14, bold=True)
    label('仅处理 Claude 相关站点。应先关闭这些站点的标签页，以免数据被重新写入。', '#B6C4CF')
    choices = []
    for browser in browsers:
        variable = tk.BooleanVar(master=dialog, value=False)
        tk.Checkbutton(frame, text=browser[0], variable=variable, bg='#1B2731', fg='#E2EAF0',
                       activebackground='#1B2731', activeforeground='#81DBC9', selectcolor='#24323D',
                       font=('Microsoft YaHei UI', 10)).pack(anchor='w')
        choices.append((variable, browser))
    label('目标：' + '、'.join(DOMAINS), '#81DBC9')
    label('不装扩展：从这里手动清理。已安装扩展：可直接从浏览器工具栏清理。', '#B6C4CF')
    actions = tk.Frame(frame, bg='#1B2731')
    actions.pack(fill='x', pady=(6, 0))

    def proceed():
        selected = [browser for variable, browser in choices if variable.get()]
        if not selected:
            messagebox.showinfo('请选择浏览器', '至少勾选一个浏览器。', parent=dialog)
            return
        names = '、'.join(browser[0] for browser in selected)
        if not messagebox.askyesno('二次确认', f'在 {names} 中清除以下站点的 Cookie 和本地站点数据？\n\n'
                                  + '\n'.join(DOMAINS) + '\n\n删除后此浏览器中的 Claude 登录通常会失效。'
                                  '\n不会清除其他站点或注销服务器上的会话。继续打开原生设置？',
                                  icon='warning', default='no', parent=dialog):
            return
        opened, failed = open_settings(selected)
        if opened:
            guides = '\n'.join(f'{b[0]}：{b[3]}' for b in selected if b[0] in opened)
            result.configure(text='已请求打开设置，尚未删除数据。\n' + guides + '\n\n多个个人资料需分别处理。')
            on_status('等待在浏览器内确认删除', '、'.join(opened) + ' · 尚未清理或验证退出', '#B7D7EA')
        if failed:
            messagebox.showerror('未能打开浏览器', '、'.join(failed), parent=dialog)

    ttk.Button(actions, text='查看扩展文件', command=lambda: os.startfile(str(Path(__file__).resolve().parent / 'extensions')), style='Quiet.TButton').pack(side='left')
    ttk.Button(actions, text='关闭', command=dialog.destroy, style='Quiet.TButton').pack(side='left', padx=(6, 0))
    ttk.Button(actions, text='继续手动清理…', command=proceed, style='Primary.TButton').pack(side='right')
    result = tk.Label(frame, fg='#B6C4CF', bg='#1B2731', justify='left', wraplength=380, font=('Microsoft YaHei UI', 9))
    result.pack(anchor='w', pady=(8, 0))
    dialog.bind('<Escape>', lambda _event: dialog.destroy())
    dialog.grab_set()
    dialog.focus_set()
    return dialog
