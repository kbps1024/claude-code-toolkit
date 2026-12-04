from concurrent.futures import ThreadPoolExecutor
import ctypes
import datetime
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from claude_panel_tray import Tray
from claude_browser_cleanup import show_browser_cleanup

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('ip_gate', HERE / 'Start-Claude-Checked.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
PS = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
TITLE = 'Claude Code 控制台'
PROJECT_FILE = Path(os.environ['LOCALAPPDATA']) / 'ClaudeCodeIPCheck' / 'projects.json'
DEFAULT_PROJECTS = []


def load_projects():
    try:
        data = json.loads(PROJECT_FILE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return DEFAULT_PROJECTS.copy(), 0
    if not isinstance(data, dict) or not isinstance(data.get('projects'), list):
        raise ValueError('项目列表格式无效。')
    projects = data['projects']
    if not all(isinstance(p, dict) and all(isinstance(p.get(k), str) and p[k] for k in ('name', 'path')) and Path(p['path']).is_absolute() for p in projects):
        raise ValueError('项目名称或路径无效。')
    index = data.get('selected', 0)
    return projects, min(max(index if type(index) is int else 0, 0), len(projects) - 1)


def save_projects(projects, index):
    PROJECT_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = PROJECT_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps({'projects': projects, 'selected': index}, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(PROJECT_FILE)



def read_state(stop=False):
    args = [str(PS), '-NoLogo', '-NoProfile', '-NonInteractive', '-File', str(HERE / 'Get-Claude-ConnectionState.ps1')]
    if stop:
        args.append('-StopCli')
    result = subprocess.run(args, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=35)
    if result.returncode:
        raise RuntimeError('Windows 未能完成进程或 TCP 检查（退出码 %s）。' % result.returncode)
    return json.loads(result.stdout)


class Panel:
    def __init__(self, root):
        self.root = root
        self.messages = queue.Queue()
        self.busy = False
        self.preview_running = False
        self.previews = queue.Queue()
        self.latencies = queue.Queue()
        self.latency_running = False
        root.title(TITLE)
        root.geometry('500x478')
        root.resizable(False, False)
        root.configure(bg='#101820')
        style = ttk.Style(root)
        style.theme_use('clam')
        for name, color, hover, ink in [('Primary', '#81DBC9', '#A0E9DA', '#10231F'), ('Stop', '#44312D', '#573C35', '#FFCFBE'), ('Quiet', '#24323D', '#2F414F', '#E2EAF0')]:
            key = name + '.TButton'
            style.configure(key, font=('Microsoft YaHei UI', 10), background=color, foreground=ink, padding=(11, 8), borderwidth=0, focuscolor=color)
            style.map(key, background=[('disabled', '#29343C'), ('active', hover)], foreground=[('disabled', '#81909B')])
        style.configure('Project.TCombobox', font=('Microsoft YaHei UI', 10), arrowsize=14, padding=6)
        style.map('Project.TCombobox', fieldbackground=[('readonly', '#24323D')], foreground=[('readonly', '#E2EAF0')])
        self.layout = tk.Frame(root, bg='#101820')
        self.layout.pack(fill='both', expand=True)
        left = tk.Frame(self.layout, bg='#101820', width=500)
        left.pack(side='left', fill='y')
        left.pack_propagate(False)
        body = tk.Frame(left, bg='#101820')
        body.pack(fill='both', expand=True, padx=24, pady=(20, 14))
        top = tk.Frame(body, bg='#101820')
        top.pack(fill='x')
        self.label(top, '本机 CLI  ·  网络切换助手', '#81DBC9', 10).pack(side='left')
        self.threshold_button = ttk.Button(top, style='Quiet.TButton', command=self.edit_threshold)
        self.threshold_button.pack(side='right')
        self.threshold = gate.load_threshold()
        self.render_threshold()
        self.label(body, 'Claude Code', '#F3F6F8', 26, bold=True).pack(anchor='w', pady=(2, 10))
        card = tk.Frame(body, bg='#1B2731', padx=13, pady=10)
        card.pack(fill='x')
        self.status = self.label(card, '检查中…', '#F3F6F8', 13, bg='#1B2731', bold=True)
        self.status.pack(anchor='w')
        self.detail = self.label(card, '', '#B6C4CF', 9, bg='#1B2731', wrap=375)
        self.detail.pack(anchor='w', pady=(3, 0))
        preview_row = tk.Frame(card, bg='#1B2731')
        preview_row.pack(fill='x', pady=(4, 0))
        self.preview = self.label(preview_row, 'CLI 出口参考分：尚未检测', '#B6C4CF', 9, bg='#1B2731')
        self.preview.pack(side='left')
        self.risk_toggle = ttk.Button(preview_row, text='风险详情 ›', style='Quiet.TButton', command=self.toggle_risk)
        self.risk_toggle.pack(side='right')
        self.risk_open = False
        self.build_risk_panel()
        actions = tk.Frame(body, bg='#101820')
        actions.pack(fill='x', pady=(13, 0))
        actions.columnconfigure((0, 1), weight=1, uniform='action')
        launch_group = tk.Frame(actions, bg='#101820')
        launch_group.grid(row=0, column=0, sticky='ew', padx=(0, 5))
        self.start = ttk.Button(launch_group, text='检测网络并启动', style='Primary.TButton', command=lambda: self.work('launch'))
        self.stop = ttk.Button(actions, text='结束全部 CLI 并确认断连', style='Stop.TButton', command=lambda: self.work('stop'))
        self.start.pack(side='left', fill='x', expand=True)
        self.check_menu = tk.Menu(root, tearoff=False, bg='#24323D', fg='#E2EAF0', activebackground='#81DBC9', activeforeground='#10231F', font=('Microsoft YaHei UI', 10))
        self.check_menu.add_command(label='仅检测 · 网页出口', command=lambda: self.work('web_check'))
        self.check_menu.add_command(label='仅 CLI 检测 · API 出口', command=lambda: self.work('cli_check'))
        self.dropdown = ttk.Button(launch_group, text='▾', width=2, style='Primary.TButton', command=self.open_check_menu)
        self.dropdown.pack(side='right', fill='y', padx=(1, 0))
        self.stop.grid(row=0, column=1, sticky='ew', padx=(5, 0))
        footer = tk.Frame(body, bg='#101820')
        footer.pack(fill='x', pady=(9, 0))
        self.tray = None
        self.refresh = ttk.Button(footer, text='刷新状态', style='Quiet.TButton', command=lambda: self.work('status'))
        self.refresh.pack(side='left')
        ttk.Button(footer, text='打开检测网页', style='Quiet.TButton', command=self.open_page).pack(side='left', padx=(8, 0))
        ttk.Button(footer, text='清理浏览器', style='Quiet.TButton', command=lambda: show_browser_cleanup(root, self.show)).pack(side='left', padx=(8, 0))
        ttk.Button(footer, text='最小化到托盘', style='Quiet.TButton', command=self.hide_to_tray).pack(side='right')
        projects_box = tk.Frame(body, bg='#1B2731', padx=12, pady=9)
        projects_box.pack(fill='x', pady=(12, 0))
        self.label(projects_box, '工作目录  ·  选好后点「检测网络并启动」', '#E2EAF0', 10, bg='#1B2731', bold=True).pack(anchor='w')
        row = tk.Frame(projects_box, bg='#1B2731')
        row.pack(fill='x', pady=(5, 0))
        self.project_select = ttk.Combobox(row, state='readonly', width=18, style='Project.TCombobox', font=('Microsoft YaHei UI', 10))
        self.project_select.pack(side='left', fill='x', expand=True)
        self.project_select.bind('<<ComboboxSelected>>', self.select_project)
        self.add = ttk.Button(row, text='添加', style='Quiet.TButton', command=self.add_project)
        self.remove = ttk.Button(row, text='移除', style='Quiet.TButton', command=self.remove_project)
        self.add.pack(side='left', padx=(6, 0))
        self.remove.pack(side='left', padx=(5, 0))
        self.project_path = self.label(projects_box, '', '#B6C4CF', 9, bg='#1B2731', wrap=410)
        self.project_path.pack(anchor='w', pady=(3, 0))
        try:
            self.projects, index = load_projects()
            self.project_error = None
        except (ValueError, OSError) as exc:
            self.projects, index = [], -1
            self.project_error = f'无法读取项目列表：{exc}'
        self.render_projects(index)
        root.after(100, self.poll)
        self.work('status')

    def render_threshold(self):
        self.threshold_button.configure(text=f'评分阈值 > {self.threshold}')

    def edit_threshold(self):
        if self.busy:
            return
        value = simpledialog.askinteger('评分阈值', '输入 0–100 的整数。评分必须严格大于此值才通过。\n默认 80；设为 100 时不会自动放行。', initialvalue=self.threshold, minvalue=0, maxvalue=100, parent=self.root)
        if value is None or value == self.threshold:
            return
        if value < 50 and not messagebox.askyesno(
            '低阈值警告',
            f'将评分阈值设为 {value} 会比默认设置放行更多低分出口。\n第三方评分不代表 Anthropic 的实际判定。确定保存这个阈值吗？',
            icon='warning', default='no', parent=self.root):
            return
        try:
            gate.save_threshold(value)
        except OSError as exc:
            self.show('未能保存评分阈值', str(exc), '#FFBB9E')
            return
        self.threshold = value
        self.render_threshold()

    def render_projects(self, index):
        self.project_select.configure(values=[f'{i + 1}. {p["name"]}' for i, p in enumerate(self.projects)])
        if 0 <= index < len(self.projects):
            self.project_select.current(index)
            self.project_path.configure(text=self.projects[index]['path'])
        else:
            self.project_select.set('尚未选择项目')
            self.project_path.configure(text=self.project_error or '添加工作目录即可启动该项目的会话列表。')
        self.update_controls()

    def update_controls(self):
        selected = 0 <= self.project_select.current() < len(self.projects)
        for button, blocked in [(self.start, not selected), (self.dropdown, False), (self.stop, False), (self.refresh, False), (self.threshold_button, False), (self.add, bool(self.project_error)), (self.remove, not selected)]:
            button.state(['disabled' if self.busy or blocked else '!disabled'])
        self.project_select.configure(state='disabled' if self.busy else 'readonly')

    def apply_projects(self, projects, index):
        try:
            save_projects(projects, index)
        except OSError as exc:
            self.show('无法保存项目列表', str(exc), '#FFBB9E')
            return False
        self.projects = projects
        self.render_projects(index)
        return True

    def select_project(self, _event=None):
        index = self.project_select.current()
        if 0 <= index < len(self.projects):
            self.render_projects(index)
            self.apply_projects(self.projects, index)

    def add_project(self):
        raw = filedialog.askdirectory(parent=self.root, title='选择工作目录', mustexist=True)
        if not raw:
            return
        path = Path(raw).resolve()
        name = simpledialog.askstring('项目全名', '给这个工作目录填写一个项目名称：', initialvalue=path.name or str(path), parent=self.root)
        if not name or not name.strip():
            return
        updated = self.projects.copy()
        index = next((i for i, p in enumerate(updated) if os.path.normcase(p['path']) == os.path.normcase(str(path))), len(updated))
        updated[index:index+1] = [{'name': name.strip(), 'path': str(path)}]
        self.apply_projects(updated, index)

    def remove_project(self):
        index = self.project_select.current()
        if 0 <= index < len(self.projects):
            updated = self.projects[:index] + self.projects[index+1:]
            self.apply_projects(updated, min(index, len(updated)-1))

    def open_check_menu(self):
        try:
            self.check_menu.tk_popup(self.dropdown.winfo_rootx() - 90, self.dropdown.winfo_rooty() + self.dropdown.winfo_height())
        finally:
            self.check_menu.grab_release()

    def open_page(self):
        try:
            os.startfile(gate.PAGE)
        except OSError:
            self.show('未能打开检测网页', gate.PAGE, '#FFBB9E')

    def hide_to_tray(self):
        try:
            if self.tray is not None and self.tray.hide():
                return
        except OSError:
            pass
        self.show('托盘暂不可用', '可用标题栏按钮最小化到任务栏。', '#FFBB9E')

    @staticmethod
    def label(parent, text, fg, size, bg='#101820', bold=False, wrap=0):
        return tk.Label(parent, text=text, bg=bg, fg=fg, font=('Microsoft YaHei UI', size, 'bold' if bold else 'normal'), anchor='w', justify='left', wraplength=wrap)

    def work(self, kind):
        if self.busy:
            return
        project = None
        if kind == 'launch':
            index = self.project_select.current()
            if not 0 <= index < len(self.projects):
                return
            project = self.projects[index].copy()
            if not Path(project['path']).is_dir():
                self.show('工作目录不存在', project['path'], '#FFBB9E')
                return
        if kind == 'status':
            self.refresh_preview()
        self.busy = True
        self.update_controls()
        text = {'launch': '正在检测网页与 CLI 出口…', 'web_check': '正在检测网页出口…', 'cli_check': '正在检测 CLI 的 API 出口…', 'stop': '正在结束 CLI 并复查连接…', 'status': '正在检查本机 CLI…'}[kind]
        self.show(text, '请等检查完成。', '#B7D7EA')
        threading.Thread(target=self.worker, args=(kind, project, self.threshold), daemon=True).start()

    GOOD, FAIR, BAD, NEUTRAL = '#A8EBC1', '#FFD08A', '#FF858A', '#97AAB9'

    def build_risk_panel(self):
        bg = '#15212B'
        self.side = tk.Frame(self.layout, bg=bg, padx=15, pady=12)
        head = tk.Frame(self.side, bg=bg)
        head.pack(fill='x')
        self.label(head, '出口风险详情', '#F3F6F8', 14, bg=bg, bold=True).pack(side='left')
        ttk.Button(head, text='收起 ‹', style='Quiet.TButton', command=self.toggle_risk).pack(side='right')
        self.label(self.side, 'CLI API 出口 · Net.Coffee 参考数据', self.NEUTRAL, 9, bg=bg).pack(anchor='w')
        self.score_badge = self.label(self.side, '— / 100', self.NEUTRAL, 23, bg=bg, bold=True)
        self.score_badge.pack(anchor='w')
        self.score_bar = tk.Canvas(self.side, width=288, height=8, bg=bg, bd=0, highlightthickness=0)
        self.score_bar.pack(anchor='w', pady=(3, 0))
        for left, right, color in ((0, 144, self.BAD), (144, 230, self.FAIR), (230, 288, self.GOOD)):
            self.score_bar.create_rectangle(left, 2, right, 7, fill=color, outline='')
        self.label(self.side, '0                   50           80       100', self.NEUTRAL, 8, bg=bg).pack(anchor='w')
        self.risk_values = {}
        for heading, rows in (
            ('启动检查', [('ip', '地址类型'), ('region', '国家 / 地区'), ('tor', 'Tor'), ('abuse', '滥用记录')]),
            ('其他信号 · 仅供参考', [('vpn', 'VPN / 代理'), ('hosting', '机房 / 住宅'), ('crawler', '爬虫')]),
        ):
            self.label(self.side, heading, '#DCE6EB', 10, bg=bg, bold=True).pack(anchor='w', pady=(5, 1))
            for key, label in rows:
                row = tk.Frame(self.side, bg=bg)
                row.pack(fill='x')
                self.label(row, label, '#B6C4CF', 9, bg=bg).pack(side='left')
                v = self.label(row, '—', self.NEUTRAL, 9, bg=bg, bold=True)
                v.pack(side='right')
                self.risk_values[key] = v
        latency_header = tk.Frame(self.side, bg=bg)
        latency_header.pack(fill='x', pady=(5, 1))
        self.label(latency_header, 'HTTPS 首字节耗时', '#DCE6EB', 10, bg=bg, bold=True).pack(side='left')
        self.latency_button = ttk.Button(latency_header, text='测延迟', style='Quiet.TButton', command=self.test_latency)
        self.latency_button.pack(side='right')
        self.latency_values = {}
        for host in ('claude.ai', 'api.anthropic.com'):
            row = tk.Frame(self.side, bg=bg)
            row.pack(fill='x')
            self.label(row, host, '#B6C4CF', 9, bg=bg).pack(side='left')
            v = self.label(row, '未测试', self.NEUTRAL, 9, bg=bg, bold=True)
            v.pack(side='right')
            self.latency_values[host] = v

    def toggle_risk(self):
        self.risk_open = not self.risk_open
        if self.risk_open:
            self.side.pack(side='left', fill='both', expand=True, padx=(0, 13), pady=12)
            self.risk_toggle.configure(text='风险详情 ‹')
        else:
            self.side.pack_forget()
            self.risk_toggle.configure(text='风险详情 ›')
        self.root.geometry('850x485' if self.risk_open else '500x478')

    def render_risk(self, data):
        score = gate.trust_score(data) if data is not None else None
        tone = self.NEUTRAL if score is None else self.GOOD if score >= 80 else self.FAIR if score >= 50 else self.BAD
        self.score_badge.configure(text='— / 100' if score is None else f'{score:g} / 100', fg=tone)
        self.score_bar.delete('marker')
        if score is not None:
            x = min(285, max(3, round(score * 2.88)))
            self.score_bar.create_line(x, 0, x, 8, fill='#F3F6F8', width=2, tags='marker')
        for w in self.risk_values.values():
            w.configure(text='—', fg=self.NEUTRAL)
        if data is None:
            return

        def set_value(key, text, color):
            self.risk_values[key].configure(text=text, fg=color)

        def flag(key):
            v = data.get(key)
            return '是' if v is True else '否' if v is False else '未知'

        cc = data.get('countryCode')
        region = gate.region_status(cc)
        set_value('ip', '公网 IPv4', self.GOOD)
        set_value('region', '未知' if region == 'unknown' else cc.upper() + (' · 受限' if region == 'restricted' else ' · 未命中限制'),
                  {'allowed': self.GOOD, 'restricted': self.BAD, 'unknown': self.NEUTRAL}[region])
        for target, key, yes_color in (('tor', 'is_tor', self.BAD), ('abuse', 'is_abuser', self.BAD), ('crawler', 'is_crawler', self.FAIR)):
            marker = flag(key)
            set_value(target, marker, {'是': yes_color, '否': self.GOOD, '未知': self.NEUTRAL}[marker])
        for target, fields in (('vpn', ('is_vpn', 'is_proxy')), ('hosting', ('is_datacenter', 'isResidential'))):
            a, b = map(flag, fields)
            if target == 'vpn':
                color = self.FAIR if '是' in (a,b) else self.GOOD if a == b == '否' else self.NEUTRAL
            else:
                color = self.FAIR if a == '是' else self.GOOD if b == '是' else self.NEUTRAL
            set_value(target, f'{a} / {b}', color)

    def test_latency(self):
        if self.latency_running:
            return
        self.latency_running = True
        self.latency_button.state(['disabled'])
        for value in self.latency_values.values():
            value.configure(text='检测中…', fg=self.NEUTRAL)
        threading.Thread(target=self.latency_worker, daemon=True).start()

    def latency_worker(self):
        def measure(host):
            try:
                return gate.https_latency_ms(f'https://{host}/cdn-cgi/trace')
            except Exception:
                return None
        hosts = ('claude.ai', 'api.anthropic.com')
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.latencies.put(dict(zip(hosts, pool.map(measure, hosts))))

    def refresh_preview(self):
        if self.preview_running:
            return
        self.preview_running = True
        self.preview.configure(text='CLI 出口参考分：检测中…')
        self.render_risk(None)
        threading.Thread(target=self.preview_worker, daemon=True).start()

    def preview_worker(self):
        try:
            data = gate.preview_cli_risk()
            score = gate.trust_score(data)
            text = 'CLI 出口参考分：无评分' if score is None else f'CLI 出口参考分：{score:g}/100'
        except Exception:
            text = 'CLI 出口参考分：未取得'
            data = None
        self.previews.put((f'{text}  ·  {datetime.datetime.now():%H:%M:%S}', data))

    def worker(self, kind, project=None, threshold=None):
        try:
            if kind in ('launch', 'web_check', 'cli_check'):
                checks = {'launch': [('网页', gate.check), ('CLI API', gate.check_cli)],
                          'web_check': [('网页', gate.check)], 'cli_check': [('CLI API', gate.check_cli)]}[kind]
                def capture(probe):
                    try:
                        return probe(threshold=threshold), None
                    except Exception as exc:
                        return None, exc

                if kind == 'launch':
                    # Independent routes; run both fresh checks concurrently.
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        pending = [pool.submit(capture, probe) for _, probe in checks]
                        outcomes = [future.result() for future in pending]
                else:
                    outcomes = [capture(checks[0][1])]
                results = []
                for (label, _), (sample, exc) in zip(checks, outcomes):
                    if exc is not None:
                        reason = str(exc) if isinstance(exc, ValueError) else '检测超时、网络异常或评分无效。'
                        title = f'{label} 检测未通过'
                        if kind == 'launch':
                            try:
                                os.startfile(gate.PAGE)
                                title += ' · 已打开检测网页'
                            except OSError:
                                title += ' · 未启动 CLI'
                        self.messages.put((title, reason[:130], '#FFBB9E'))
                        return
                    score, country = sample
                    results.append(f'{label} IPv4 · {score}/100 · {country.upper()}')
                if kind == 'launch':
                    subprocess.Popen(gate.resume_command(), cwd=project['path'], creationflags=subprocess.CREATE_NEW_CONSOLE)
                    title = f'正在打开会话 · {project["name"][:24]}'
                else:
                    title = f'{checks[0][0]} 检测通过 · 未启动 CLI'
                self.messages.put((title, '\n'.join(results), '#81DBC9'))
                return
            info = read_state(kind == 'stop')
            now = datetime.datetime.now().strftime('%H:%M:%S')
            if info['clear']:
                title = '已确认：CLI 已断开' if kind == 'stop' else '未发现运行中的本机 CLI'
                self.messages.put((title, f'{now} · CLI 进程 0 · 活跃 TCP 连接 0', '#81DBC9'))
            else:
                title = '未能确认断连' if kind == 'stop' else '本机 CLI 正在运行或断连中'
                self.messages.put((title, f'{now} · 相关进程 {info["processes"]} · 活跃 TCP {info["tcp"]}', '#FFBB9E'))
        except Exception as exc:
            self.messages.put(('操作未完成', str(exc)[:160], '#FFBB9E'))

    def show(self, title, detail, color):
        self.status.configure(text=title, fg=color)
        self.detail.configure(text=detail)

    def poll(self):
        try:
            preview = self.previews.get_nowait()
        except queue.Empty:
            pass
        else:
            self.preview_running = False
            self.preview.configure(text=preview[0])
            self.render_risk(preview[1])
        try:
            latency = self.latencies.get_nowait()
        except queue.Empty:
            pass
        else:
            for host, ms in latency.items():
                color = self.BAD if ms is None or ms >= 500 else self.FAIR if ms >= 250 else self.GOOD
                self.latency_values[host].configure(text='未能测得' if ms is None else f'{ms} ms', fg=color)
            self.latency_running = False
            self.latency_button.state(['!disabled'])
        try:
            entry = self.messages.get_nowait()
        except queue.Empty:
            pass
        else:
            self.show(*entry)
            self.busy = False
            self.update_controls()
        self.root.after(100, self.poll)


def main():
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    api.CreateMutexW.restype = ctypes.c_void_p
    mutex = api.CreateMutexW(None, False, r'Local\ClaudeCodeIpCheckPanel')
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        ui = ctypes.WinDLL('user32')
        ui.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        ui.FindWindowW.restype = ctypes.c_void_p
        handle = ui.FindWindowW(None, TITLE)
        if handle:
            ui.PostMessageW(ctypes.c_void_p(handle), Tray.MSG + 1, 0, 0)
        return
    root = tk.Tk()
    panel = Panel(root)
    def close():
        if panel.busy:
            if panel.tray is None or not panel.tray.active:
                root.iconify()
            return
        if panel.tray is not None:
            panel.tray.dispose()
        root.destroy()

    try:
        panel.tray = Tray(root, close)
    except OSError:
        pass
    root.protocol('WM_DELETE_WINDOW', close)
    root.mainloop()


if __name__ == '__main__':
    main()
