"""Verify reviewed English raster images and locale-specific published bytes.

This checks provenance and routing, not OCR; pixel text is reviewed during capture.
"""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'tmp/site'
manifest = json.loads((ROOT/'locales/english-images.json').read_text(encoding='utf8'))['images']
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
seen = {'en': set(), 'zh': set()}
for name, values in manifest.items():
    assert sha(ROOT/'locales/en-media/source/_static/manual'/name) == values['english_sha256'], name
    assert sha(ROOT/'source/_static/manual'/name) == values['chinese_sha256'], name
    assert values['english_sha256'] != values['chinese_sha256'], name
for locale, prefix, key in [('en', '', 'english_sha256'), ('zh', 'zh', 'chinese_sha256')]:
    for page in (SITE/prefix/'docs').glob('*.html'):
        soup = BeautifulSoup(page.read_text(encoding='utf8'), 'html.parser')
        for node in soup.select('img[src], a.image-reference[href], a.page-preview[href]'):
            url = urlsplit(node.get('src') or node['href'])
            name = Path(url.path).name
            if name not in manifest:
                continue
            target = (page.parent/unquote(url.path)).resolve()
            assert sha(target) == manifest[name][key], (page, target)
            if locale == 'en':
                assert url.query == 'v=' + manifest[name][key][:12], (page, url)
            seen[locale].add(name)
assert seen['en'] == seen['zh'] == set(manifest), seen
print('PASS: %d English illustrations, expanded-image links, cache versions and unchanged Chinese images' % len(manifest))
