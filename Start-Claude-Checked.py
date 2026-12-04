import ipaddress
import json
import os
import shutil
import re
import uuid
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen

PAGE = 'https://ip.net.coffee/claude/'
CLI = Path(shutil.which('claude.exe') or (Path.home() / '.local' / 'bin' / 'claude.exe')).resolve()
RESTRICTED = set('CN HK MO RU KP IR SY CU BY VE'.split())
DEFAULT_THRESHOLD = 80
SETTINGS_FILE = Path(os.environ['LOCALAPPDATA']) / 'ClaudeCodeIPCheck' / 'network.json'


def load_threshold():
    try:
        value = json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))['trust_threshold']
    except (OSError, ValueError, TypeError, KeyError):
        return DEFAULT_THRESHOLD
    return value if type(value) is int and 0 <= value <= 100 else DEFAULT_THRESHOLD


def save_threshold(value):
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError('The trust threshold must be an integer from 0 to 100.')
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = SETTINGS_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps({'trust_threshold': value}) + '\n', encoding='utf-8')
    temp.replace(SETTINGS_FILE)



def get(url):
    req = Request(url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'Claude-IP-Check/1.0'})
    with urlopen(req, timeout=8) as response:
        return response.read(65536).decode('utf-8')


def https_latency_ms(url):
    req = Request(url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'Claude-IP-Check/1.0'})
    start = time.perf_counter()
    with urlopen(req, timeout=6) as response:
        if not 200 <= response.status < 300 or not response.read(1):
            raise ValueError('HTTPS trace endpoint unavailable.')
        return round((time.perf_counter() - start) * 1000)


def get_risk(trace_url):
    trace = dict(line.split('=', 1) for line in get(trace_url).splitlines() if '=' in line)
    ip = ipaddress.ip_address(trace['ip'])
    if ip.version != 4 or not ip.is_global or ip.is_multicast:
        raise ValueError('No public IPv4 egress detected.')
    risk = json.loads(get(f'https://ip.net.coffee/api/iprisk/{ip}'))
    if not isinstance(risk, dict):
        raise ValueError('No valid risk data returned.')
    return risk


def trust_score(risk):
    score = risk.get('trust_score')
    return score if type(score) in (int, float) and 0 <= score <= 100 else None


def region_status(country):
    if not isinstance(country, str) or len(country) != 2 or not country.isascii() or not country.isalpha():
        return 'unknown'
    return 'restricted' if country.upper() in RESTRICTED else 'allowed'


def check(trace_url='https://claude.ai/cdn-cgi/trace', *, threshold=None):
    if threshold is None:
        threshold = load_threshold()
    risk = get_risk(trace_url)
    country = risk.get('countryCode', '')
    if region_status(country) != "allowed":
        raise ValueError('Unknown or restricted region according to the checker.')
    score = trust_score(risk)
    if score is None:
        raise ValueError('No valid trust score returned.')
    if score <= threshold:
        raise ValueError(f'Trust score {score}/100 does not exceed {threshold}.')
    if risk.get('is_tor') is True or risk.get('is_abuser') is True:
        raise ValueError('The checker flagged Tor or an abuse history.')
    if not CLI.is_file():
        raise ValueError('Claude Code CLI executable not found.')
    return score, country


def resume_directory():
    return Path.cwd()


def project_has_sessions(project):
    configured = os.environ.get('CLAUDE_CONFIG_DIR')
    path = Path(project).resolve()
    config = Path(os.path.expandvars(configured)).expanduser() if configured else Path.home() / '.claude'
    if not config.is_absolute():
        config = path / config
    projects = config / 'projects'
    keys = {re.sub(r'[^A-Za-z0-9-]', '-', str(v)) for v in (Path(project).absolute(), path)}
    try:
        for folder in projects.iterdir():
            if not folder.is_dir() or folder.name.casefold() not in {k.casefold() for k in keys}:
                continue
            for entry in folder.glob('*.jsonl'):
                try:
                    uuid.UUID(entry.stem)
                    if entry.is_file() and entry.stat().st_size:
                        return True
                except (ValueError, OSError):
                    continue
    except OSError:
        pass
    return False


def powershell_executable():
    return Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'


def resume_command(project=None, *, new=False):
    executable = str(CLI).replace("'", "''")
    args = '' if new or (project is not None and not project_has_sessions(project)) else ' --resume'
    return [str(powershell_executable()), '-NoLogo', '-NoProfile', '-Command', f"& '{executable}'{args}"]


def compare_network_routes(only=None):
    script = Path(__file__).with_name('Test-Claude-Network.ps1')
    expected = {'proxy', 'system'} if only is None else {only}
    cmd = [str(powershell_executable()), '-NoLogo', '-NoProfile', '-NonInteractive', '-File', str(script), '-Json']
    if only is not None:
        cmd += ['-Only', only]
    run = subprocess.run(cmd, cwd=Path.home(), capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW, timeout=38 if only is None else 21)
    if run.returncode:
        raise RuntimeError('后台探测无法运行。请检查 curl.exe 或本机代理配置。')
    rows = json.loads(run.stdout)
    if not isinstance(rows, list) or len(rows) != len(expected) or {row['id'] for row in rows} != expected:
        raise ValueError('invalid probe result')
    return rows


def route_block_reason(row, threshold):
    if row.get('error') or not str(row.get('http', '')).startswith('2'):
        return row.get('error') or 'HTTPS 探测未通过'
    try:
        ip = ipaddress.ip_address(row.get('ip'))
    except ValueError:
        return '未取得有效出口 IP'
    if ip.version != 4 or not ip.is_global or ip.is_multicast:
        return '不是公网 IPv4'
    risk = row.get('risk')
    if not isinstance(risk, dict) or trust_score(risk) is None:
        return '未取得有效评分'
    score = trust_score(risk)
    if score < 80 or score <= threshold:
        return f'{score:g}/100 · 未达绿色门槛（≥80 且 >{threshold}）'
    if region_status(risk.get('countryCode')) != 'allowed':
        return '地区未知或命中限制名单'
    if risk.get('is_tor') is True or risk.get('is_abuser') is True:
        return '检测到 Tor 或滥用记录'
    return None


def main(dry_run=False):
    if dry_run:
        print('Checking Claude.ai egress and Net.Coffee trust score...', flush=True)
        try:
            score, country = check()
        except Exception as exc:
            print(f'BLOCK: {exc}', flush=True)
            return 2
        print(f'PASS: public IPv4; trust score {score}/100 ({country}).', flush=True)
        return 0
    try:
        require_default_cli_backend()
        threshold = load_threshold()
        first, = compare_network_routes('proxy')
        if reason := route_block_reason(first, threshold):
            print(f'BLOCK: {reason}; PowerShell route not tested.', flush=True)
            return 2
        second, = compare_network_routes('system')
        rows = [first, second]
        reasons = {row['id']: route_block_reason(row, threshold) for row in rows}
        for row in rows:
            print(f"{row['label']}: {reasons[row['id']] or 'PASS'}", flush=True)
        if any(reasons.values()):
            if not reasons['proxy'] and reasons['system']:
                print('If your network allows it, enable TUN and retest.', flush=True)
            return 2
        if not CLI.is_file():
            raise ValueError('Claude Code CLI executable not found.')
        directory = resume_directory()
    except Exception as exc:
        print(f'BLOCK: {exc}', flush=True)
        return 2
    return subprocess.call(resume_command(directory), cwd=directory)


def require_default_cli_backend():
    base = os.environ.get('ANTHROPIC_BASE_URL', '').strip().rstrip('/')
    other_backends = ('CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY')
    if (base and base.lower() != 'https://api.anthropic.com') or any(os.environ.get(k, '').lower() not in ('', '0', 'false') for k in other_backends):
        raise ValueError('A different Claude backend is configured; the default API probe would not represent it.')


CLI_TRACE = 'https://api.anthropic.com/cdn-cgi/trace'


def preview_cli_risk():
    require_default_cli_backend()
    return get_risk(CLI_TRACE)


def preview_cli_score():
    return trust_score(preview_cli_risk())


def check_cli(*, threshold=None):
    require_default_cli_backend()
    return check(CLI_TRACE, threshold=threshold)


def check_cli_from_shell():
    print('Checking egress to api.anthropic.com from this shell (no login or CLI launch).', flush=True)
    try:
        score, country = check_cli()
    except ValueError as exc:
        print(f'BLOCK: {exc}')
        return 2
    except Exception:
        print('UNKNOWN: API egress or net.coffee score could not be verified.')
        return 2
    print(f'PASS: API egress is public IPv4; trust score {score}/100 ({country.upper()}).')
    return 0


if __name__ == '__main__':
    if '--check-cli' in sys.argv[1:]:
        sys.exit(check_cli_from_shell())
    sys.exit(main('--check-only' in sys.argv[1:]))
