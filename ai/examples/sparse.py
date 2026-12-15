"""Optional CPU reference: Double Sphere JPEGs → pinhole views → COLMAP + PLY.

For one continuous SDK export folder. No timing or scale is inferred. This is a
visual starting point, not an assumption that VIO/depth/other solvers are absent.
"""
import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.camera import recorded_calibration


def projection(size, focal, params, width, height):
    import numpy as np
    w, h = params['width'], params['height']
    fx, fy, cx, cy, xi, alpha = (params['intrinsics'][key] for key in ('fx', 'fy', 'cx', 'cy', 'xi', 'alpha'))
    y, x = (np.indices((size, size), dtype=np.float32) + .5 - size / 2) / focal
    r2 = x*x + y*y
    z1 = 1 + xi * np.sqrt(r2 + 1)
    denominator = alpha * np.sqrt(r2 + z1*z1) + (1 - alpha) * z1
    if np.any(denominator <= 0):
        raise ValueError('Outside the calibrated projection domain; reduce the field of view')
    u = (fx * x / denominator + cx + .5) * (width / w) - .5
    v = (fy * y / denominator + cy + .5) * (height / h) - .5
    if u.min() < 0 or v.min() < 0 or u.max() >= width - 1 or v.max() >= height - 1:
        raise ValueError('Requested view crosses the image edge; reduce --fov')
    return u, v


def frames(folder, args):
    epoch = None
    seen = 0
    with (folder / 'records.jsonl').open(encoding='utf8') as index:
        for row in map(json.loads, index):
            if row.get('type') != 'data' or row.get('channel') != args.channel:
                continue
            seen += 1
            if seen <= args.skip:
                continue
            meta = row['metadata']
            key = tuple(meta.get(name) for name in ('source_epoch', 'stream_epoch', 'subscription_index'))
            if epoch is not None and key != epoch:
                raise ValueError('Source changed; select one continuous epoch')
            epoch = key
            if (seen - args.skip - 1) % args.stride:
                continue
            if not row.get('payload_file'):
                raise ValueError('Missing image payload in selected channel')
            path = (folder / row['payload_file']).resolve(strict=True)
            if not path.is_relative_to(folder) or path.suffix.lower() not in ('.jpg', '.jpeg'):
                raise ValueError('Use an SDK JPEG channel; for encoded streams decode and keep a timestamp map first')
            yield path, row


def reconstruct(args):
    import cv2
    import numpy as np
    import pycolmap as pc
    folder, dest = args.recording.resolve(), args.output.resolve()
    params = recorded_calibration(folder)['camera']
    size = args.size
    focal = size / (2 * math.tan(math.radians(args.fov / 2)))
    images, sparse, database = dest/'images', dest/'sparse', dest/'features.db'
    dest.mkdir(parents=True, exist_ok=False)
    images.mkdir()
    sparse.mkdir()
    mapping = None
    entries = []
    for path, row in frames(folder, args):
        frame = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if frame is None:
            raise ValueError(f'Cannot decode {path.name}')
        height, width = frame.shape[:2]
        if mapping is None:
            resolution = (width, height)
            if resolution != (params['width'], params['height']) and not args.full_frame:
                raise ValueError('Resolution differs from calibration. Verify scaling without a crop before --full-frame.')
            mapping = projection(size, focal, params, width, height)
        elif resolution != (width, height):
            raise ValueError('Image dimensions changed within the selected sequence')
        name = f'{len(entries)+1:08d}.jpg'
        remapped = cv2.remap(frame, *mapping, cv2.INTER_LINEAR)
        ok, jpeg = cv2.imencode('.jpg', remapped, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise RuntimeError('JPEG encoding failed')
        jpeg.tofile(images/name)
        entries.append({'name': name, 'source': row['payload_file'], 'segment': row['segment'],
                        'metadata': row['metadata']})
        if args.count and len(entries) == args.count:
            break
    if len(entries) < 3:
        raise ValueError('Need at least three overlapping views with translation')
    (dest/'views.json').write_text(json.dumps(entries, indent=2), encoding='utf8')
    reader = pc.ImageReaderOptions(camera_model='PINHOLE', camera_params=f'{focal},{focal},{size/2},{size/2}')
    features = pc.FeatureExtractionOptions()
    features.sift.max_num_features = 3072
    pc.extract_features(database, images, camera_mode=pc.CameraMode.SINGLE,
                        reader_options=reader, extraction_options=features, device=pc.Device.cpu)
    if len(entries) <= 40:
        pc.match_exhaustive(database, device=pc.Device.cpu)
    else:
        pc.match_sequential(database, device=pc.Device.cpu)
    opts = pc.IncrementalPipelineOptions()
    opts.min_model_size = min(10, len(entries))
    opts.ba_refine_focal_length = False
    opts.ba_refine_extra_params = False
    opts.mapper.init_min_tri_angle = 4.0
    opts.random_seed = 7
    models = pc.incremental_mapping(database, images, sparse, options=opts)
    if not models:
        raise RuntimeError('No connected visual map. Check parallax, calibration and adjacent overlap.')
    best_id = max(models, key=lambda i: models[i].num_reg_images())
    model = models[best_id]
    ba = pc.BundleAdjustmentOptions()
    ba.refine_focal_length = ba.refine_principal_point = ba.refine_extra_params = False
    pc.bundle_adjustment(model, ba)
    model.update_point_3d_errors()
    model.write(sparse / str(best_id))
    model.export_PLY(dest/'points.ply')
    metrics = {'schema': 'neo-visual-sfm/1', 'kind': 'visual_sfm', 'scale': 'relative', 'frame': 'COLMAP camera_from_world',
               'calibration': 'double-sphere to pinhole', 'source_size': resolution,
               'fov_degrees': args.fov, 'image_size': size, 'input_views': len(entries),
               'registered': model.num_reg_images(), 'points': model.num_points3D(),
               'mean_reprojection_error_px': model.compute_mean_reprojection_error(),
               'components': len(models), 'model': f'sparse/{best_id}', 'sources': 'views.json',
               'limitations': 'Monocular, no VIO fusion or verified loop closure. Independently check global drift.'}
    (dest/'spatial.json').write_text(json.dumps(metrics, indent=2, allow_nan=False), encoding='utf8')
    print(json.dumps(metrics))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recording', type=Path, help='One recording-NNN folder with recorded calibration and records.jsonl')
    parser.add_argument('-o', '--output', required=True, type=Path)
    parser.add_argument('--channel', choices=['color', 'gray'], default='gray')
    parser.add_argument('--full-frame', action='store_true', help='User verified same field of view, resize only')
    parser.add_argument('--size', type=int, default=640)
    parser.add_argument('--fov', type=float, default=90)
    parser.add_argument('--stride', type=int, default=1)
    parser.add_argument('--skip', type=int, default=0)
    parser.add_argument('--count', type=int, help='Limit views after sampling; default: all')
    args = parser.parse_args()
    if not 64 <= args.size <= 4096 or not 0 < args.fov < 170 or args.stride < 1 or args.skip < 0 or (args.count is not None and args.count < 3):
        parser.error('Check image size, field of view and frame selection')
    reconstruct(args)
