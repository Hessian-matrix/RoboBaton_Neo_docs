"""Publish the reviewed original website using an explicit asset manifest."""
import json
import shutil
from pathlib import Path
from package_ai import publish as publish_ai

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'tmp/site'

# Public downloads keep their locale-specific URLs. These internal viewer assets
# are language independent and resolve their own dependencies relative to the root.
SHARED = 'neo-lab'
SHARED_CAD = {
    'neo-shell.glb', 'neo-glass.webp',
    'neo-ivory.webp', 'neo-white.webp', 'neo-gray.webp', 'neo-black.webp', 'neo-bare.webp',
    'neo-blue.webp', 'neo-green.webp', 'neo-yellow.webp', 'neo-orange.webp', 'neo-pink.webp', 'neo-red.webp',
    'product-cad.js', 'product-v2.glb', 'port-scene.js', 'integration-model.js',
    'three.module.js', 'GLTFLoader.js', 'BufferGeometryUtils.js', 'enclosure-model.js',
}


def copy_assets(source, target):
    names = json.loads((ROOT / 'site-manifest.json').read_text())
    source = source.resolve()
    for name in names:
        relative = Path(name)
        if relative.parent not in (Path('.'), Path(SHARED)) or relative.as_posix() != name:
            raise ValueError(f'Invalid public asset: {name}')
        if relative.parent.name == SHARED or name in SHARED_CAD:
            if target != OUTPUT:
                continue
            origin = (ROOT / 'site').resolve()
        else:
            origin = source
        path = origin / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Invalid public asset: {name}')
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    return len(names)


def main():
    documentation = ROOT / 'tmp/docs'
    for required in ['index.html', 'search.html', 'searchindex.js']:
        if not (documentation / required).is_file():
            raise ValueError('Build Sphinx documentation first: missing ' + required)
    if OUTPUT.exists():
        if OUTPUT.is_symlink() or OUTPUT.resolve() != ROOT / 'tmp/site':
            raise ValueError('Unexpected output directory')
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)
    count = copy_assets(ROOT / 'site', OUTPUT)
    publish_ai(OUTPUT)
    shutil.copytree(documentation, OUTPUT / 'docs',
                    ignore=shutil.ignore_patterns('.doctrees', '.buildinfo', '_sources', '*.map'))
    (OUTPUT / '.nojekyll').touch()
    print(f'Published {count} reviewed assets to {OUTPUT}')

if __name__ == '__main__':
    main()
