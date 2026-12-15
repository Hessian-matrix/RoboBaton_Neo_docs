"""Check both locale trees and language-switch targets before publishing."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, unquote
from bs4 import BeautifulSoup

root = Path(__file__).resolve().parents[1] / 'tmp/site'
count = 0
for prefix, language in [('', 'en'), ('zh', 'zh-CN')]:
    directory = root / prefix
    for page in [*directory.glob('*.html'), *(directory/'docs').glob('*.html')]:
        soup = BeautifulSoup(page.read_text(encoding='utf8'), 'html.parser')
        if not soup.body: continue
        assert soup.html['lang'] == language, page
        switch = soup.select_one('.locale-switch')
        assert switch is not None, page
        assert len(switch.select('a')) == 2, page
        header = soup.select_one('header.nav nav:not(.locale-switch), .neo-navigation')
        if header:
            apps = header.select_one('a[href$="applications.html"]')
            assert apps and apps.get_text(strip=True) == ('Applications' if prefix == '' else '应用'), page
            assert (page.parent / apps['href']).resolve() == directory / 'applications.html', page
        for script in soup.select('script[type="module"][src]'):
            url = urlsplit(script['src'])
            if not url.netloc and not url.scheme:
                assert (page.parent / url.path).is_file(), (page, url.path)
        if page.name == 'applications.html':
            assert header and apps.get('aria-current') == 'page', page
            preview = soup.select_one('article#neo-lab')
            assert preview and not preview.find('iframe'), 'Load the model only after activation'
            assert preview.select_one('.tour-launch[data-tour]'), page
            guide = directory / 'docs/ai-toolkit.html'
            anchors = BeautifulSoup(guide.read_text(encoding='utf8'), 'html.parser')
            for link in soup.select('main a[href], main img[src]'):
                url = urlsplit(link.get('href') or link['src'])
                if url.scheme or url.netloc:
                    continue
                target = (directory / url.path).resolve() if url.path else page
                assert target.is_file(), (page, target)
                if url.fragment:
                    assert target in (guide, page), (page, target)
                    assert (anchors if target == guide else soup).find(id=url.fragment), (target, url.fragment)
                if link.has_attr('data-tour'):
                    assert target == root / 'neo-lab/index.html' and parse_qs(url.query).get('lang') == [language], (page, url)
        for anchor in switch.select('a'):
            target = (page.parent / unquote(urlsplit(anchor['href']).path)).resolve()
            assert target.is_file(), (page, target)
        if language == 'en':
            switch.decompose()
            for node in soup.select('script, style'): node.decompose()
            assert not any(0x3400 <= ord(c) <= 0x9fff for c in soup.get_text()), page
        count += 1
assert (root/'product-v2.glb').is_file() and not (root/'zh/product-v2.glb').exists()
assert count >= 70, count
print(f'PASS: {count} localized pages, language switches and English page text')
