"""Read back the assembled AI download, including both locales' actual links."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup
from package_ai import AI, ARCHIVE, FILES, ROOT, SKILLS, sources

site = ROOT / 'tmp/site'
assert {path.relative_to(site).as_posix() for path in (site / 'ai').rglob('*') if path.is_file()} == FILES
assert not (site / 'zh/ai').exists()
latest = json.loads((site / 'ai/latest.json').read_bytes())
version = (AI / 'VERSION').read_text().strip()
assert latest['version'] == version
package = site / 'ai' / latest['archive']
assert package == site / 'ai/latest' / ARCHIVE
assert latest['bytes'] == package.stat().st_size <= 5 * 1024**2
digest = sha256(package.read_bytes()).hexdigest()
assert digest == latest['sha256']
assert (site / 'ai' / latest['checksum']).read_text().split() == [digest, ARCHIVE]
for base in (site, site / 'zh'):
    for path in (base / 'applications.html', base / 'docs/ai-toolkit.html'):
        soup = BeautifulSoup(path.read_text(encoding='utf8'), 'html.parser')
        links = {(path.parent / urlsplit(a['href']).path).resolve() for a in soup.select('a[href]')
                 if not urlsplit(a['href']).scheme and '/ai/' in '/' + a['href']}
        assert links == {site / name for name in FILES}, (path, links)
        if path.name == 'applications.html':
            for selector in ('.ai-version', '.ai-download-button', '.ai-download .ai-label', '#ai-prompt-text'):
                assert version in soup.select_one(selector).get_text(), (path, selector)
            prompt_section = soup.select_one('details.ai-prompt')
            assert prompt_section and not prompt_section.has_attr('open'), path
            assert prompt_section.select_one('summary') and prompt_section.select_one('.ai-copy'), path
            assert len(soup.select('.ai-skill')) == len(SKILLS), path
            prompt = soup.select_one('#ai-prompt-text').get_text()
            for required in ('--check', '--dry-run', '$neo-data', '/skill:neo-data', '/neo-data', 'SHA-256'):
                assert required in prompt, (path, required)
        else:
            for anchor in (*SKILLS, 'neo-mcp', 'neo-install', 'neo-invoke', 'neo-privacy'):
                target = soup.find(id=anchor)
                assert target and not target.find_parent('details'), (path, anchor)
            article = soup.select_one('article')
            folds = article.select('details.computer-help')
            assert len(folds) == 7 and not any(f.has_attr('open') for f in folds), path
            for fold in folds:
                assert fold.find('summary', recursive=False) and fold.find('summary', recursive=False).get_text(strip=True), path
            assert article.find('blockquote') and not article.find('blockquote').find_parent('details'), path
            assert all(block.find_parent('details') for block in article.select('pre')), path
            for name in ('neo-device', 'neo-data', 'neo-spatial', 'neo-mcp'):
                anchor = soup.find(id=name)
                section = anchor if anchor.name == 'section' else anchor.find_parent('section')
                assert section.find('blockquote', recursive=False), (path, name)
                assert section.find('p', recursive=False).find_next_sibling('p'), (path, name)

with tempfile.TemporaryDirectory() as work, ZipFile(package) as z:
    root = 'robobaton-neo-ai/'
    files = sources()
    assert sorted(z.namelist()) == sorted(root + name for name in (*files, 'manifest.json'))
    manifest = json.loads(z.read(root + 'manifest.json'))
    assert manifest['version'] == version and not manifest['mcp']['enabled']
    assert set(manifest['files']) == set(files)
    for name, source in files.items():
        blob = z.read(root + name)
        assert blob == source.read_bytes() and sha256(blob).hexdigest() == manifest['files'][name], name
    z.extractall(work)
    toolkit = Path(work) / root
    for host in ('claude', 'codex', 'omp'):
        home = Path(work) / host
        command = [sys.executable, '-B', '-S', 'install.py', '--host', host, '--home', str(home)]
        subprocess.run(command + ['--dry-run'], cwd=toolkit, check=True, stdout=subprocess.PIPE)
        assert not home.exists()
        subprocess.run(command, cwd=toolkit, check=True, stdout=subprocess.PIPE)
        report = json.loads(subprocess.check_output(command + ['--check'], cwd=toolkit))
        assert {s['name'] for s in report['skills'] if s['state'] == 'installed'} == set(SKILLS)
        for row in report['skills']:
            entry = Path(row['directory'])
            descriptor = (entry / 'SKILL.md').read_text(encoding='utf8')
            assert toolkit.resolve().as_posix() in descriptor and 'disable-model-invocation: true' in descriptor
            assert 'allow_implicit_invocation: false' in (entry / 'agents/openai.yaml').read_text()
    assert subprocess.check_output([sys.executable, '-S', 'neo.py', '--version'], cwd=toolkit).decode().strip() == version
    (toolkit / 'knowledge/neo.md').write_text('modified')
    damaged = subprocess.run(command + ['--check'], cwd=toolkit, capture_output=True)
    assert damaged.returncode == 2 and b'knowledge/neo.md' in damaged.stderr
print(f'PASS: AI Toolkit {version}, {len(files)} files, one ZIP, both locales, three isolated host installs and tamper rejection')
