"""Assemble a single, host-independent download from reviewed source files."""
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
AI = ROOT / 'ai'
ARCHIVE = 'robobaton-neo-ai.zip'
FILES = {f'ai/latest/{ARCHIVE}', f'ai/latest/{ARCHIVE}.sha256', 'ai/latest.json'}
SKILLS = ('neo-device', 'neo-data', 'neo-spatial')
TOOLKIT = (
    'README.md', 'VERSION', 'install.py', 'neo.py',
    'core/__init__.py', 'core/camera.py', 'core/device.py', 'core/recording.py',
    'core/runtime.py', 'core/spatial.py', 'core/viewer.py',
    'mcp/server.py', 'mcp/requirements.txt',
    'knowledge/device.md', 'knowledge/neo.md', 'knowledge/recording.md', 'knowledge/spatial.md',
    'examples/indoor.md', 'examples/read_pose.py', 'examples/plan.json',
    'examples/build_scene.py', 'examples/sparse.py', 'examples/viewer.html',
    *(f'skills/{skill}/{file}' for skill in SKILLS for file in ('SKILL.md', 'agents/openai.yaml')),
)
CLIENT = (
    *(f'python/robobaton_sdk/{file}.py' for file in ('__init__', 'client', 'transport', 'calibration', 'camera_model')),
    *(f'recording/neo_recording/{file}.py' for file in ('__init__', '__main__', 'reader', 'rbr')),
)
WEB = ('three.module.js', 'GLTFLoader.js', 'BufferGeometryUtils.js', 'three-LICENSE.txt')


def sources():
    return {**{name: AI / name for name in TOOLKIT},
            **{'sdk/' + name: ROOT / 'source/_sdk/SDK' / name for name in CLIENT},
            **{'web/' + name: ROOT / 'site' / name for name in WEB}}


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def publish(site):
    version = (AI / 'VERSION').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Expected major.minor.patch in ai/VERSION')
    provenance = json.loads((ROOT / 'source/_downloads/sdk-provenance.json').read_text(encoding='utf8'))
    filename = site / 'ai/latest' / ARCHIVE
    filename.parent.mkdir(parents=True, exist_ok=True)
    manifest = {'name': 'RoboBaton Neo AI Toolkit', 'version': version, 'skills': SKILLS,
                'python': '>=3.11', 'mcp': {'name': 'robobaton-neo', 'transport': 'stdio', 'enabled': False},
                'sdk': {k: provenance[k] for k in ('api_tag', 'snapshot_date', 'sha256')}, 'files': {}}
    with ZipFile(filename, 'w') as package:
        def member(name, content):
            info = ZipInfo('robobaton-neo-ai/' + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)

        for name, path in sorted(sources().items()):
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f'Missing or redirected toolkit file: {name}')
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            if name.startswith('sdk/') and digest != provenance['files']['SDK/' + name[4:]]:
                raise ValueError(f'Not the reviewed SDK snapshot: {name}')
            manifest['files'][name] = digest
            member(name, content)
        member('manifest.json', encode(manifest))
    size = filename.stat().st_size
    if size > 5 * 1024 * 1024:
        raise ValueError('AI Toolkit exceeds 5 MiB: review new packaged files')
    digest = hashlib.sha256(filename.read_bytes()).hexdigest()
    filename.with_suffix('.zip.sha256').write_bytes(f'{digest}  {ARCHIVE}\n'.encode())
    # URLs are relative to ai/latest.json, including when hosted in a Pages subpath.
    latest = {key: value for key, value in manifest.items() if key != 'files'}
    latest.update(archive=f'latest/{ARCHIVE}', checksum=f'latest/{ARCHIVE}.sha256', bytes=size, sha256=digest)
    (site / 'ai/latest.json').write_bytes(encode(latest))
    print(f'AI Toolkit {version}: {size:,} bytes, SHA-256 {digest}')


if __name__ == '__main__':
    publish(ROOT / 'tmp/site')
