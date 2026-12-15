"""Build a file:// viewer using the same Three.js modules as the product website."""
from base64 import b64encode
from pathlib import Path
import json
import struct

from . import ROOT


def build(source: str, output: str) -> dict:
    path = Path(source)
    with path.open('rb') as fp:
        head = fp.read(20)
        if len(head) != 20:
            raise ValueError('Expected a GLB 2.0 file')
        magic, version, length, size, kind = struct.unpack('<4sIII4s', head)
        if (magic, version, kind) != (b'glTF', 2, b'JSON') or length != path.stat().st_size or size > length - 20:
            raise ValueError('Expected a complete GLB 2.0 file')
        doc = json.loads(fp.read(size))
    for asset in doc.get('buffers', []) + doc.get('images', []):
        if 'uri' in asset and not asset['uri'].startswith('data:'):
            raise ValueError('Embed all buffers and textures in the GLB first')
    if not doc.get('meshes'):
        raise ValueError('GLB has no meshes or point primitives')
    for ext in ('KHR_draco_mesh_compression', 'EXT_meshopt_compression', 'KHR_texture_basisu'):
        if ext in doc.get('extensionsRequired', []):
            raise ValueError(f'Export an uncompressed GLB without {ext}')
    lib = ROOT / 'web'
    if not lib.is_dir():
        lib = ROOT.parent / 'site'
    modules = {}
    for name in ('three.module.js', 'BufferGeometryUtils.js', 'GLTFLoader.js'):
        code = (lib / name).read_bytes()
        for dependency in modules:
            code = code.replace(b"from './" + dependency.encode() + b"'", b"from '" + dependency.encode() + b"'")
        modules[name] = 'data:text/javascript;base64,' + b64encode(code).decode('ascii')
    template = (ROOT / 'examples/viewer.html').read_text(encoding='utf8')
    template = template.replace('IMPORT_MAP', json.dumps({'imports': modules}))
    template = template.replace('THREE_LICENSE', (lib / 'three-LICENSE.txt').read_text(encoding='utf8'))
    before, after = template.split('MODEL_BYTES')
    folder = Path(output)
    folder.mkdir(parents=True, exist_ok=False)
    result = folder / 'Open_Scene.html'
    with path.open('rb') as model, result.open('xb') as page:
        page.write(before.encode())
        while chunk := model.read(3 * 1024 * 1024):
            page.write(b64encode(chunk))
        page.write(after.encode())
    return {'viewer': str(result), 'bytes': result.stat().st_size, 'source': str(path),
            'meshes': len(doc['meshes']), 'requires': 'WebGL 2, ES modules and import maps'}
