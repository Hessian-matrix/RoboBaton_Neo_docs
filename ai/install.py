"""Install explicit-only skill descriptors. Never start MCP or install Python packages."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from core import ROOT, SDK

SKILLS = ('neo-device', 'neo-data', 'neo-spatial')
HOSTS = {'claude': '.claude/skills', 'codex': '.agents/skills', 'omp': '.agents/skills'}
VERSION = (ROOT / 'VERSION').read_text(encoding='ascii').strip()


def validate_package():
    manifest = ROOT / 'manifest.json'
    if SDK == ROOT / 'sdk' or manifest.is_file():
        hashes = json.loads(manifest.read_text(encoding='utf8'))
        if hashes['version'] != VERSION or set(hashes['skills']) != set(SKILLS):
            raise ValueError('Toolkit manifest does not match this version')
        for path, digest in hashes['files'].items():
            file = (ROOT / path).resolve()
            if not file.is_relative_to(ROOT) or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
                raise ValueError(f'File does not match manifest: {path}')
    for path in (ROOT / 'neo.py', SDK / 'recording/neo_recording/reader.py',
                 SDK / 'python/robobaton_sdk/client.py', ROOT / 'knowledge/neo.md'):
        if not path.is_file():
            raise FileNotFoundError(path)


def payload(name):
    source = ROOT / 'skills' / name
    descriptor = (source / 'SKILL.md').read_text(encoding='utf8')
    policy = (source / 'agents/openai.yaml').read_bytes()
    if ('disable-model-invocation: true' not in descriptor.split('---', 2)[1]
            or b'allow_implicit_invocation: false' not in policy):
        raise ValueError(f'{name}: explicit invocation policy required')
    # Install a small descriptor, not three copies of the client and examples.
    # A fixed local path avoids guessing the agent host's working directory.
    descriptor = descriptor.replace('`../../`', f'`{ROOT.as_posix()}/`')
    return {'SKILL.md': descriptor.encode(), 'agents/openai.yaml': policy}


def install(host, home, selected, mode):
    validate_package()
    base = home.expanduser().resolve() / HOSTS[host]
    if base.resolve() != base:
        raise ValueError(f'Refusing redirected skill parent: {base}')
    work = []
    for name in dict.fromkeys(selected):
        dest = base / name
        files = payload(name)
        if dest.is_symlink() or dest.resolve() != base.resolve() / name:
            raise ValueError(f'Refusing redirected skill directory: {dest}')
        if dest.exists():
            for rel, expected in files.items():
                live = dest / rel
                if (live.resolve() != dest.resolve() / rel or not live.is_file()
                        or live.read_bytes() != expected):
                    raise ValueError(f'Existing skill differs; back it up and move it first: {dest}')
            state = 'installed'
        else:
            state = 'missing'
        work.append((dest, files, state))
    rows = []
    for dest, files, state in work:
        if state == 'missing' and mode == 'install':
            base.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=base) as temp:
                pending = Path(temp) / dest.name
                for rel, content in files.items():
                    path = pending / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                if dest.exists():
                    raise FileExistsError(dest)
                pending.rename(dest)
            state = 'installed'
        rows.append({'name': dest.name, 'directory': str(dest), 'state': state})
    return {'toolkit': VERSION, 'host': host, 'mode': mode, 'root': str(ROOT),
            'skills': rows, 'mcp_configured_by_installer': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', choices=HOSTS, required=True)
    parser.add_argument('--home', type=Path, default=Path.home(), help='Override the home folder, e.g. for isolated testing')
    parser.add_argument('--skill', action='append', choices=SKILLS, help='Repeat to select a subset; default: all three')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--dry-run', action='store_true', help='Preview files and detect collisions without writing')
    group.add_argument('--check', action='store_true', help='Verify package and report installed or missing entries')
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error('Python 3.11 or later is required.')
    mode = 'check' if args.check else 'preview' if args.dry_run else 'install'
    try:
        print(json.dumps(install(args.host, args.home, args.skill or SKILLS, mode), indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
