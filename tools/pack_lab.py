"""Pack an approved, self-contained lab GLB for the website, without quantization.

Usage: python tools/pack_lab.py tmp/lab.glb
The unmodified source model and offline review bundle stay outside the site.
"""
from array import array
import gzip
import hashlib
from itertools import accumulate, chain
import json
from pathlib import Path
import re
import struct
import sys
import zlib

LAB = Path(__file__).resolve().parents[1] / 'site/neo-lab'
HEADER = struct.Struct('<4sII')  # NLB1, original GLB length, verbatim prefix length
BLOCK = struct.Struct('<II')    # component count (0 = back-reference), byte length
FORMATS = {('SCALAR', 5123): 1, ('VEC2', 5126): 2, ('VEC3', 5126): 3, ('VEC4', 5121): 4}


def encode(model):
    """Store the GLB header, JSON and JPEGs verbatim, then lossless geometry blocks."""
    magic, version, size, json_size = struct.unpack_from('<4sIII', model)
    if (magic, version, size) != (b'glTF', 2, len(model)):
        raise ValueError('Expected a GLB 2.0 model')
    doc = json.loads(model[20:20 + json_size])
    views = doc['bufferViews']
    formats = {a['bufferView']: FORMATS[a['type'], a['componentType']] for a in doc['accessors']}
    start = 28 + json_size
    pos = start + views[min(formats)]['byteOffset']
    packed = bytearray(HEADER.pack(b'NLB1', size, pos))
    source = memoryview(model)
    packed.extend(source[:pos])
    stored = {}
    for i in range(min(formats), len(views)):
        view = views[i]
        if view['buffer'] or view['byteOffset'] + start != pos or 'byteStride' in view:
            raise ValueError(f'Expected contiguous, non-interleaved geometry at view {i}')
        length = view['byteLength']
        block = source[pos:pos + length]
        previous = stored.get(block)
        if previous is not None:
            packed.extend(BLOCK.pack(0, length))
            packed.extend(struct.pack('<I', previous))
        else:
            stored[block] = pos
            kind = formats[i]
            packed.extend(BLOCK.pack(kind, length))
            if kind == 1:
                # Differences between successive triangles, one lane per corner.
                indices = block.cast('H')
                for corner in range(3):
                    lane = indices[corner::3]
                    packed.extend(array('H', ((v - p) & 65535 for v, p in zip(lane, chain((0,), lane)))))
            elif kind == 4:
                r, g, b, alpha = (block[j::4] for j in range(4))
                packed.extend((x - y) & 255 for x, y in zip(r, g))
                packed.extend(g.tobytes())
                packed.extend((x - y) & 255 for x, y in zip(b, g))
                packed.extend(alpha.tobytes())
            else:
                # Move like components together. Treat floats as opaque bits.
                for channel in range(kind):
                    packed.extend(block.cast('I')[channel::kind].tobytes())
            packed.extend(bytes(-length % 4))
        pos += (length + 3) & ~3
    if pos != size:
        raise ValueError('Unexpected GLB tail')
    return packed


def decode(packed):
    magic, size, prefix = HEADER.unpack_from(packed)
    if magic != b'NLB1' or not 28 <= prefix <= size:
        raise ValueError('Invalid lab payload')
    data = memoryview(packed)
    offset = HEADER.size + prefix
    result = bytearray(data[HEADER.size:offset])
    while offset < len(packed):
        kind, length = BLOCK.unpack_from(data, offset)
        offset += BLOCK.size
        if kind == 0:
            previous, = struct.unpack_from('<I', data, offset)
            if previous + length > len(result):
                raise ValueError('Invalid back-reference')
            result.extend(result[previous:previous + length])
            offset += 4
        else:
            block = data[offset:offset + length]
            if kind == 1:
                count = length // 6
                restored = array('H', [0]) * (3 * count)
                for i in range(3):
                    lane = block.cast('H')[i * count:(i + 1) * count]
                    restored[i::3] = array('H', (v & 65535 for v in accumulate(lane)))
            elif kind == 4:
                count = length // 4
                restored = bytearray(length)
                green = block[count:2 * count]
                restored[1::4] = green
                restored[3::4] = block[3 * count:]
                for i in (0, 2):
                    lane = block[i * count:(i + 1) * count]
                    restored[i::4] = bytes((x + y) & 255 for x, y in zip(lane, green))
            elif kind in (2, 3):
                count = length // (4 * kind)
                restored = array('I', [0]) * (kind * count)
                for i in range(kind):
                    restored[i::kind] = array('I', block[i * count * 4:(i + 1) * count * 4].tobytes())
            else:
                raise ValueError(f'Unknown geometry block: {kind}')
            result.extend(memoryview(restored).cast('B'))
            offset += (length + 3) & ~3
        result.extend(bytes(-length % 4))
    if len(result) != size or offset != len(packed):
        raise ValueError('Incomplete lab payload')
    return result


def version_viewer():
    # Refresh leaf modules first; the entry module's own digest then changes too.
    def version(match):
        path = LAB / match[1]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        return f'{match[1]}?v={digest}'

    for name in ('viewer.js', 'index.html'):
        path = LAB / name
        text = path.read_text(encoding='utf8')
        updated = re.sub(r'([\w.-]+\.(?:js|css))\?v=[0-9a-f]+', version, text)
        if updated != text:
            path.write_text(updated, encoding='utf8', newline='\n')


def publish(model, data):
    if sys.byteorder != 'little':
        raise ValueError('Use a little-endian build host')
    packed = encode(model)
    if decode(packed) != model:
        raise ValueError('Lab round-trip changed the GLB')
    archive = gzip.compress(packed, compresslevel=9, mtime=0)
    data.update(bytes=len(archive), length=len(packed), crc=zlib.crc32(packed),
                sha256=hashlib.sha256(model).hexdigest())
    (LAB / 'scene.bin').write_bytes(archive)
    text = 'export default ' + json.dumps(data, separators=(',', ':'), ensure_ascii=True) + ';\n'
    (LAB / 'scene-data.js').write_text(text, encoding='ascii', newline='\n')
    version_viewer()
    print(f'Lab: {len(model):,} GLB bytes → {len(archive):,} packed bytes; lossless round-trip')


if __name__ == '__main__':
    metadata = (LAB / 'scene-data.js').read_text(encoding='ascii')
    publish(Path(sys.argv[1]).read_bytes(), json.loads(metadata.strip().removeprefix('export default ').removesuffix(';')))
