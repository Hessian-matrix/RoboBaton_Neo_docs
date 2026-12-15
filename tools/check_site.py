"""Check the original site assets, navigation and Sphinx synchronization."""
import gzip
import hashlib
import json
import re
import zlib
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit
from pack_lab import decode
from package_ai import FILES as AI_FILES

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'tmp/site'
DOCS = SITE / 'docs'
DOCS_URL = 'docs/'

class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links = []
        self.text = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for key, value in attrs if key in ('href', 'src') and value)

    def handle_data(self, data):
        self.text.append(data)

names = json.loads((ROOT / 'site-manifest.json').read_text())
assert {p.name for p in SITE.iterdir()} == {Path(n).parts[0] for n in names} | {'.nojekyll', 'docs', 'ai'}
assert {p.relative_to(SITE).as_posix() for p in SITE.rglob('*')
        if p.is_file() and not p.is_relative_to(DOCS)} == set(names) | AI_FILES | {'.nojekyll'}
assert not any(path.suffix.lower() in {'.exe', '.msi', '.msix'} for path in SITE.rglob('*') if path.is_file())
assert (DOCS / 'searchindex.js').is_file()
assert (DOCS / 'search.html').is_file()
assert not (DOCS / '.doctrees').exists()
assert not (DOCS / '_sources').exists()
for name in names:
    data = (SITE / name).read_bytes()
    assert data == (ROOT / 'site' / name).read_bytes(), name
    if name == 'neo_connect.py':
        assert data == (ROOT / 'connector/neo_connect.py').read_bytes()
    if name == 'neo-lab/scene.bin':
        metadata = (SITE / 'neo-lab/scene-data.js').read_text(encoding='utf8')
        scene = json.loads(metadata.strip().removeprefix('export default ').removesuffix(';'))
        packed = gzip.decompress(data)
        assert len(data) == scene['bytes'] and len(packed) == scene['length'], name
        assert zlib.crc32(packed) == scene['crc'], name
        model = decode(packed)
        assert model[:4] == b'glTF' and hashlib.sha256(model).hexdigest() == scene['sha256'], name
        del packed, model
        continue
    if name.endswith('.webp'):
        assert data[:4] == b'RIFF' and data[8:12] == b'WEBP', name
        continue
    if name.endswith('.glb'):
        assert data[:4] == b'glTF', name
        continue
    if name.endswith('.stl'):
        import struct
        assert len(data) == 84 + struct.unpack_from('<I', data, 80)[0] * 50, name
        continue
    if name.endswith('.webm'):
        assert data[:4] == bytes([26,69,223,163]), name
        continue
    if name.endswith('.png'):
        assert data[:8] == bytes([137,80,78,71,13,10,26,10]), name
        continue
    if name.endswith('.zip'):
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            assert archive.testzip() is None, name
            assert set(archive.namelist()) == {'quick_test.py', 'client.py', 'transport.py', 'camera_model.py', 'README.md', 'AI-PROMPT.md'}, name
        assert hashlib.sha256(data).hexdigest() in (SITE / 'neo-http-python.sha256').read_text()
        continue
    text = data.decode('utf-8-sig')
    links = Page(text).links if name.endswith('.html') else []
    if name.endswith('.js'):
        links += re.findall(r'''(?m)^import\b[^;]*?from[ ]*['"]([^'"]+)['"]''', text)
    if name.endswith('.css'):
        links += re.findall(r'''url[(]['"]?([^)'"]+)''', text)
    for link in links:
        parsed = urlsplit(link)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        asset = ((SITE / name).parent / parsed.path).resolve().relative_to(SITE).as_posix()
        assert asset in names or asset in AI_FILES or (asset.startswith('docs/') or asset == 'docs') and (SITE / asset).exists(), (name, link)
        if parsed.query.startswith('v='):
            digest = hashlib.sha256((SITE / asset).read_bytes()).hexdigest()[:12]
            assert digest == parsed.query[2:], (name, 'stale cache hash', link)
for filename in ['index.html', 'quick-start.html']:
    page = Page((SITE / filename).read_text())
    assert DOCS_URL in page.links
    assert 'docs.html' not in page.links
    assert '127.0.0.1' not in (SITE / filename).read_text()
for filename, phrases in {
    'product.html': ['位姿', '硬件参数', '定位性能', '193.8', '历史算法基准'],
    'web-guide.html': ['打开设备网页', '认识功能页面', '飞控接入', '数据管理'],
    'quick-start.html': ['此入口已转到'],
}.items():
    text = ''.join(Page((DOCS / filename).read_text()).text)
    for phrase in phrases:
        assert phrase in text, (filename, phrase)
print('PASS: original assets, relative dependencies, cache hashes, documentation links and synchronized text')
