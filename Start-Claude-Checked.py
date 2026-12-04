import ipaddress
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen

PAGE = 'https://ip.net.coffee/claude/'
CLI = Path(shutil.which('claude.exe') or (Path.home() / '.local' / 'bin' / 'claude.exe')).resolve()
RESTRICTED = set('CN HK MO RU KP IR SY CU BY VE'.split())


def get(url):
    req = Request(url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'Claude-IP-Check/1.0'})
    with urlopen(req, timeout=8) as response:
        return response.read(65536).decode('utf-8')


def check(trace_url='https://claude.ai/cdn-cgi/trace'):
    trace = dict(line.split('=', 1) for line in get(trace_url).splitlines() if '=' in line)
    ip = ipaddress.ip_address(trace['ip'])
    if ip.version != 4 or not ip.is_global or ip.is_multicast:
        raise ValueError('No public IPv4 egress detected.')
    risk = json.loads(get(f'https://ip.net.coffee/api/iprisk/{ip}'))
    country = risk.get('countryCode', '')
    if not isinstance(country, str) or len(country) != 2 or not country.isascii() or not country.isalpha() or country.upper() in RESTRICTED:
        raise ValueError('Unknown or restricted region according to the checker.')
    score = risk.get('trust_score')
    if type(score) not in (int, float) or not 0 <= score <= 100:
        raise ValueError('No valid trust score returned.')
    if score <= 80:
        raise ValueError(f'Trust score {score}/100 does not exceed 80.')
    if risk.get('is_tor') is True or risk.get('is_abuser') is True:
        raise ValueError('The checker flagged Tor or an abuse history.')
    if not CLI.is_file():
        raise ValueError('Claude Code CLI executable not found.')
    return score, country


def resume_directory():
    return Path.cwd()


def resume_command():
    powershell = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    executable = str(CLI).replace("'", "''")
    return [str(powershell), '-NoLogo', '-NoProfile', '-Command', f"& '{executable}' --resume"]


def main(dry_run=False):
    print('Checking Claude.ai egress and net.coffee trust score...', flush=True)
    try:
        score, country = check()
        if not dry_run:
            cli_score, cli_country = check_cli()
            print(f'PASS: CLI API IPv4; trust score {cli_score}/100 ({cli_country.upper()}).', flush=True)
    except Exception as exc:
        print(f'BLOCK: {exc}', flush=True)
        if not dry_run:
            try:
                os.startfile(PAGE)
            except OSError:
                print(f'Open manually: {PAGE}', flush=True)
            time.sleep(3)
        return 2
    print(f'PASS: public IPv4; trust score {score}/100 ({country}).', flush=True)
    return 0 if dry_run else subprocess.call(resume_command(), cwd=resume_directory())


def check_cli():
    base = os.environ.get('ANTHROPIC_BASE_URL', '').strip().rstrip('/')
    other_backends = ('CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY')
    if (base and base.lower() != 'https://api.anthropic.com') or any(os.environ.get(k, '').lower() not in ('', '0', 'false') for k in other_backends):
        raise ValueError('A different Claude backend is configured; the default API probe would not represent it.')
    return check('https://api.anthropic.com/cdn-cgi/trace')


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
