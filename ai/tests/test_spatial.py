"""Focused tests for the read-only spatial/artifact helpers (no device access)."""
import csv
import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.spatial import analyze, artifacts

IDENTITY = {'x': 0.0, 'y': 0.0, 'z': 0.0, 'w': 1.0}
RECORDING_ID = 'a' * 32


def stamp(sec, nanosec):
    return {'sec': sec, 'nanosec': nanosec}


def odometry_data(source_epoch, seq, sec, nanosec, position=None, *, pose_is_null=False):
    return {
        'header': {'seq': str(seq), 'stamp': None if sec is None else stamp(sec, nanosec)},
        'pose': None if pose_is_null else {
            'position': position or {'x': 0.0, 'y': 0.0, 'z': 0.0},
            'orientation': dict(IDENTITY),
        },
        'twist': None,
        'confidence': None,
        'trip_distance_m': None,
    }, {'source_epoch': source_epoch, 'seq': seq, 'sec': sec, 'nanosec': nanosec}


def imu_data(seq, sec, nanosec):
    return {
        'header': {'seq': str(seq), 'stamp': None if sec is None else stamp(sec, nanosec)},
        'linear_acceleration': {'x': 0.0, 'y': 0.0, 'z': 9.8},
        'angular_velocity': {'x': 0.0, 'y': 0.0, 'z': 0.01},
    }


def odometry_fixture_rows():
    values = [
        ('1', 1, 100, 0, {'x': 0.0, 'y': 0.0, 'z': 0.0}, False),
        ('1', 2, 100, 100_000_000, {'x': 1.0, 'y': 0.0, 'z': 0.0}, False),
        ('1', 3, 100, 200_000_000, {'x': 1.5, 'y': 0.0, 'z': 0.0}, True),
        ('1', 4, 100, 300_000_000, {'x': 2.0, 'y': 0.0, 'z': 0.0}, False),
        ('1', 6, 100, 400_000_000, {'x': 3.0, 'y': 1.0, 'z': 0.0}, False),
        ('1', 7, 100, 300_000_000, {'x': 4.0, 'y': 1.0, 'z': 0.0}, False),
        ('2', 8, 5, 0, {'x': 10.0, 'y': 10.0, 'z': 0.0}, False),
        ('2', 9, None, None, {'x': 10.5, 'y': 10.0, 'z': 0.0}, False),
        ('2', 10, 5, 200_000_000, {'x': 11.0, 'y': 10.0, 'z': 0.0}, False),
        ('2', 11, 5, 300_000_000, {'x': 111.0, 'y': 10.0, 'z': 0.0}, False),
        ('2', 12, 5, 400_000_000, {'x': 112.0, 'y': 10.0, 'z': 0.0}, False),
        ('2', 13, 5, 500_000_000, {'x': 112.1, 'y': 10.0, 'z': 0.0}, False),
    ]
    rows = []
    for source_epoch, seq, sec, nanosec, position, pose_null in values:
        data, meta = odometry_data(source_epoch, seq, sec, nanosec, position, pose_is_null=pose_null)
        rows.append((data, meta))
    return rows


class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_odometry_csv(self, directory, rows):
        directory.mkdir(parents=True, exist_ok=True)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(['segment', 'source_epoch', 'seq', 'stamp_sec', 'stamp_nanosec', 'data_json'])
        for data, meta in rows:
            writer.writerow([
                '000001.rbr', meta['source_epoch'], meta['seq'],
                meta['sec'], meta['nanosec'], json.dumps(data, separators=(',', ':')),
            ])
        (directory / 'odometry.csv').write_text(buffer.getvalue(), encoding='utf8')

    def write_imu_csv(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(['segment', 'source_epoch', 'seq', 'stamp_sec', 'stamp_nanosec', 'data_json'])
        values = [(1, 90, 0), (2, None, None), (3, 90, 10_000_000)]
        for seq, sec, nanosec in values:
            data = imu_data(seq, sec, nanosec)
            writer.writerow(['000001.rbr', '1', seq, sec, nanosec, json.dumps(data, separators=(',', ':'))])
        (directory / 'imu.csv').write_text(buffer.getvalue(), encoding='utf8')

    def write_recording(self, root, name, *, with_odometry=True, with_imu=True, with_calibration=True):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / 'gray').mkdir()
        (directory / 'color').mkdir()
        (directory / 'gray' / '000000001.jpg').write_bytes(b'\xff\xd8\xff\xd9')
        (directory / 'color' / '000000001.h264').write_bytes(b'\x00\x00\x00\x01\x65')
        (directory / 'color' / 'stream-0001.h264').write_bytes(b'\x00\x00\x00\x01\x65')
        calibration = {
            'camera': {
                'model': 'ds', 'width': 544, 'height': 640,
                'intrinsics': {'fx': 219.397117, 'fy': 217.800579, 'cx': 272.0, 'cy': 320.0,
                               'xi': -0.084097, 'alpha': 0.573236},
            },
            'T_cam_imu': [[0, -1, 0, 0.01], [1, 0, 0, 0.02], [0, 0, 1, 0.03], [0, 0, 0, 1]],
            'camera_imu_time_offset_s': 0.0,
            'imu': {
                'sample_rate_hz': 200,
                'gyroscope_noise_density': 0.0000641790173624,
                'gyroscope_random_walk': 0.000012001426432,
                'accelerometer_noise_density': 0.000568661371658,
                'accelerometer_random_walk': 0.000588461703004,
            },
            'source': 'saved',
        }
        if with_calibration:
            (directory / 'calibration.json').write_text(json.dumps(calibration), encoding='utf8')
            (directory / 'mono.conf').write_text('model_type: ds\n', encoding='utf8')
        config = {
            'format': 'RBR1', 'recording_id': RECORDING_ID,
            'channels': ['gray', 'color', 'imu', 'odometry'],
            'gray': {'codec': 'jpeg', 'width': 544, 'height': 640},
            'color': {'codec': 'h264', 'width': 1080, 'height': 1280, 'fps': 30},
            'imu': {'sample_rate_hz': 200},
        }
        (directory / 'config-1.json').write_text(json.dumps(config), encoding='utf8')
        rows = odometry_fixture_rows() if with_odometry else []
        if with_odometry:
            self.write_odometry_csv(directory, rows)
        if with_imu:
            self.write_imu_csv(directory)

        counts = {'gray': 1, 'color': 1, 'imu': 3 if with_imu else 0,
                  'odometry': len(rows) if with_odometry else 0}
        manifest = dict(config)
        manifest.update({'session_id': 'session1', 'volume': 1})
        result = {
            'recording_id': RECORDING_ID, 'complete': True, 'source_complete': None,
            'counts': {key: str(value) for key, value in counts.items()},
            'session_id': 'session1', 'volume': 1, 'end_reason': 'user_stop',
            'calibration_source': 'saved' if with_calibration else None,
        }
        (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
        (directory / 'result.json').write_text(json.dumps(result), encoding='utf8')

        records = []
        records.append({
            'type': 'data', 'channel': 'gray', 'segment': '000001.rbr',
            'metadata': {'source_epoch': '1', 'data': {
                'header': {'seq': '1', 'stamp': stamp(100, 0)}, 'random_access': True,
            }},
            'payload_file': 'gray/000000001.jpg',
        })
        records.append({
            'type': 'data', 'channel': 'color', 'segment': '000001.rbr',
            'metadata': {'source_epoch': '1', 'data': {
                'header': {'seq': '1', 'stamp': stamp(100, 5_000_000)}, 'random_access': True,
            }},
            'payload_file': 'color/000000001.h264',
            'stream_file': 'color/stream-0001.h264', 'stream_bytes': 5,
        })
        if with_imu:
            for seq, sec, nanosec in ((1, 90, 0), (2, None, None), (3, 90, 10_000_000)):
                records.append({
                    'type': 'data', 'channel': 'imu', 'segment': '000001.rbr',
                    'metadata': {'source_epoch': '1', 'data': imu_data(seq, sec, nanosec)},
                })
        for data, meta in rows:
            records.append({
                'type': 'data', 'channel': 'odometry', 'segment': '000001.rbr',
                'metadata': {'source_epoch': meta['source_epoch'], 'data': data},
            })
        (directory / 'records.jsonl').write_text(
            ''.join(json.dumps(item, separators=(',', ':')) + '\n' for item in records),
            encoding='utf8',
        )
        return directory

    def test_export_root_trajectory_and_no_pose_recording(self):
        export = self.root / 'export'
        first = self.write_recording(export, 'recording-001')
        second = self.write_recording(export, 'recording-002', with_odometry=False, with_imu=False)
        out = self.root / 'spatial'
        report = analyze(str(export), str(out))

        self.assertEqual(report['schema'], 'neo-spatial/1')
        self.assertEqual(report['source']['kind'], 'export_root')
        self.assertEqual(report['source']['recording_count'], 2)
        self.assertEqual(len(report['files']['trajectory_svgs']), 1)
        self.assertTrue((out / 'spatial.json').is_file())
        self.assertTrue((out / report['files']['trajectory_svgs'][0]).is_file())
        self.assertEqual(json.loads((out / 'spatial.json').read_text(encoding='utf8')), report)

        one = report['recordings'][0]
        self.assertEqual(one['name'], 'recording-001')
        self.assertEqual(one['camera']['model'], 'ds')
        self.assertEqual(one['camera']['calibration']['check_status'], 'ok')
        self.assertEqual(one['camera']['calibration']['source'], 'saved')
        self.assertEqual(one['camera']['stream_configs']['color']['codec'], 'h264')
        self.assertTrue(one['channels']['gray']['available'])
        self.assertEqual(one['channels']['gray']['samples'], 1)
        self.assertEqual(one['channels']['gray']['video_streams'], [])
        self.assertEqual(one['channels']['color']['video_streams'][0]['access_units'], 1)
        self.assertEqual(one['channels']['imu']['samples'], 3)
        self.assertEqual(one['channels']['imu']['timestamps']['null_stamps'], 1)
        self.assertEqual(one['channels']['odometry']['samples'], 12)

        trajectory = one['trajectory']
        self.assertTrue(trajectory['available'])
        self.assertEqual(trajectory['pose_rows'], 12)
        self.assertEqual(trajectory['valid_pose_rows'], 10)
        self.assertEqual(report['totals']['valid_poses'], 10)
        self.assertEqual(report['totals']['samples'], {'color': 2, 'gray': 2, 'imu': 3, 'odometry': 12})
        self.assertEqual(len(trajectory['segments']), 7)
        self.assertEqual(trajectory['segments'][-1]['points'], 3)
        self.assertAlmostEqual(trajectory['segments'][-1]['length_m'], 1.1)
        self.assertEqual(trajectory['continuity']['break_counts'], {
            'implausible_step': 1,
            'null_pose': 1,
            'null_stamp': 1,
            'sequence_discontinuity': 1,
            'source_epoch_change': 1,
            'timestamp_non_increasing': 1,
        })
        null_pose = trajectory['poses'][2]
        self.assertEqual(null_pose['status'], 'null_pose')
        self.assertIsNone(null_pose['position'])
        null_stamp = trajectory['poses'][7]
        self.assertEqual(null_stamp['status'], 'null_stamp')
        self.assertIsNone(null_stamp['stamp'])
        self.assertEqual(null_stamp['position'], {'x': 10.5, 'y': 10.0, 'z': 0.0})
        self.assertEqual(trajectory['poses'][9]['segment'], 7)
        self.assertEqual(trajectory['poses'][0]['segment_file'], '000001.rbr')
        self.assertEqual(one['timestamps']['channels']['odometry']['valid_stamps'], 11)
        self.assertEqual(one['timestamps']['channels']['odometry']['null_stamps'], 1)
        self.assertEqual(one['channels']['odometry']['timestamps']['timestamp_regressions'], 1)
        self.assertEqual(one['channels']['odometry']['timestamps']['sequence_gaps'], 1)
        self.assertEqual(len(one['channels']['odometry']['timestamps']['source_epochs']), 2)
        self.assertIn('Source completeness is null/unknown', ' '.join(one['next_steps']))

        svg_path = out / report['files']['trajectory_svgs'][0]
        svg = svg_path.read_text(encoding='utf8')
        self.assertIn('<svg', svg)
        self.assertIn('world_from_imu', svg)
        self.assertIn('No optimization', svg)
        self.assertNotIn('NaN', svg)
        self.assertNotIn('Infinity', svg)
        import xml.etree.ElementTree as ElementTree
        self.assertEqual(ElementTree.fromstring(svg).tag, '{http://www.w3.org/2000/svg}svg')

        two = report['recordings'][1]
        self.assertFalse(two['trajectory']['available'])
        self.assertEqual(two['trajectory']['reason'], 'no_odometry_rows')
        self.assertIsNone(two['trajectory']['preview'])
        self.assertFalse(two['channels']['odometry']['available'])
        self.assertTrue(any('No odometry rows' in step for step in two['next_steps']))
        self.assertEqual(first.name, 'recording-001')
        self.assertEqual(second.name, 'recording-002')

    def test_single_pose_volume_contributes_to_totals_without_connecting_tracks(self):
        export = self.root / 'export'
        for vol, seqs in enumerate(((1,), (2, 3)), 1):
            folder = export / f'recording-{vol:03d}'
            self.write_odometry_csv(folder, [
                odometry_data('1', i, 10, i * 33000000, dict(x=i * 0.01, y=0, z=0)) for i in seqs])
        report = analyze(str(export), str(self.root / 'out'))
        self.assertEqual(report['totals']['valid_poses'], 3)
        self.assertEqual(report['totals']['samples']['odometry'], 3)
        self.assertEqual([r['trajectory']['segments'][0]['points'] for r in report['recordings']], [1, 2])
        self.assertEqual(report['recordings'][0]['trajectory']['segments'][0]['length_m'], 0)

    def test_direct_odometry_csv_uses_sibling_evidence(self):
        recording = self.write_recording(self.root / 'export', 'recording-001')
        out = self.root / 'direct-out'
        report = analyze(str(recording / 'odometry.csv'), str(out))
        self.assertEqual(report['source']['kind'], 'odometry_csv')
        self.assertEqual(report['source']['recording_count'], 1)
        item = report['recordings'][0]
        self.assertEqual(item['camera']['calibration']['source'], 'saved')
        self.assertTrue(item['trajectory']['available'])
        self.assertEqual(len(item['trajectory']['segments']), 7)
        self.assertTrue(any('Input was odometry.csv directly' in step for step in item['next_steps']))
        self.assertTrue((out / report['files']['trajectory_svgs'][0]).is_file())

    def test_stream_and_subscription_restarts_preserve_domains_without_false_gaps(self):
        from core.recording import export
        from test_recording import fixture, record
        for key in ('stream_epoch', 'subscription_index'):
            for reset in (False, True):
                with self.subTest(changed=key, sequence_reset=reset):
                    directory = self.root / (key + str(reset))
                    directory.mkdir()
                    members = fixture(channel='odometry', payloads=[b'']*4)
                    segment = members['segments/000001.rbr'][:64 + len(members['manifest.json'])]
                    for i in range(4):
                        data, _ = odometry_data('1', i % 2 + 1 if reset else i + 1,
                                                 10, i * 100000000, dict(x=i * .1, y=0, z=0))
                        metadata = dict(source_epoch='1', stream_epoch='1', subscription_index='1', data=data)
                        metadata[key] = str(i // 2 + 1)
                        segment += record(1, 2, metadata)
                    members['segments/000001.rbr'] = segment + record(3, 0, {})
                    for name, blob in members.items():
                        f = directory / name
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(blob)
                    exported = self.root / (directory.name + '-export')
                    self.assertTrue(export(directory, exported)['valid'])
                    recording = exported / 'recording-001'
                    for without_csv in (False, True):
                        if without_csv:
                            (recording / 'odometry.csv').unlink()
                            (recording / 'imu.csv').unlink()
                        report = analyze(str(recording), str(self.root / (directory.name + str(without_csv))))
                        item = report['recordings'][0]
                        times = item['channels']['odometry']['timestamps']
                        self.assertEqual(times['sequence_gaps'], 0)
                        self.assertEqual(times['timestamp_regressions'], 0)
                        self.assertEqual([r[key] for r in times['source_epochs']], ['1', '2'])
                        self.assertEqual(item['channels']['odometry']['source'], 'records.jsonl')
                        track = item['trajectory']
                        self.assertEqual(track['continuity']['break_counts'], {key + '_change': 1})
                        self.assertIn(key + '_change', track['split_policy']['splits'])
                        self.assertEqual([s['points'] for s in track['segments']], [2, 2])
                        self.assertEqual([p[key] for p in track['poses']], ['1', '1', '2', '2'])
                        self.assertEqual(report['totals']['valid_poses'], 4)

    def test_records_fallback_without_csv(self):
        recording = self.write_recording(self.root / 'export', 'recording-001')
        (recording / 'odometry.csv').unlink()
        (recording / 'imu.csv').unlink()
        out = self.root / 'records-out'
        report = analyze(str(recording), str(out))
        item = report['recordings'][0]
        self.assertEqual(item['channels']['odometry']['source'], 'records.jsonl')
        self.assertEqual(item['channels']['imu']['source'], 'records.jsonl')
        self.assertTrue(item['trajectory']['available'])
        self.assertEqual(item['trajectory']['valid_pose_rows'], 10)
        self.assertEqual(item['channels']['imu']['samples'], 3)
        self.assertEqual(item['channels']['imu']['invalid_samples'], 0)
        self.assertTrue((out / report['files']['trajectory_svgs'][0]).is_file())

    def test_stationary_jitter_keeps_raw_poses_without_drawing_a_walk(self):
        directory = self.root / 'still'
        self.write_odometry_csv(directory, [
            odometry_data('1', seq, 10, seq * 33000000, dict(x=x, y=0, z=0))
            for seq, x in enumerate([0.0, -0.00002, 0.00001], 1)])
        out = self.root / 'evidence'
        result = analyze(str(directory), str(out))
        rec = result['recordings'][0]
        self.assertEqual(rec['trajectory']['poses'][1]['position']['x'], -0.00002)
        self.assertIn('parallax', ' '.join(rec['next_steps']))
        svg = (out / result['files']['trajectory_svgs'][0]).read_text(encoding='utf8')
        self.assertNotIn('<polyline', svg)
        self.assertIn('1 mm', svg)

    def test_standalone_odometry_with_only_null_poses(self):
        standalone = self.root / 'standalone'
        rows = []
        for seq, sec, nanosec in ((1, 7, 0), (2, 7, 100_000_000)):
            data, meta = odometry_data('1', seq, sec, nanosec, pose_is_null=True)
            rows.append((data, meta))
        self.write_odometry_csv(standalone, rows)
        out = self.root / 'standalone-out'
        report = analyze(str(standalone), str(out))
        item = report['recordings'][0]
        self.assertFalse(item['camera']['calibration']['present'])
        self.assertFalse(item['channels']['gray']['available'])
        self.assertFalse(item['trajectory']['available'])
        self.assertEqual(item['trajectory']['reason'], 'no_valid_pose_rows')
        self.assertEqual(item['trajectory']['poses'][0]['status'], 'null_pose')
        self.assertIsNone(item['trajectory']['preview'])
        self.assertEqual(report['files']['trajectory_svgs'], [])
        steps = ' '.join(item['next_steps'])
        self.assertIn('No calibration snapshot', steps)
        self.assertIn('No image frames', steps)
        self.assertIn('none contain a complete valid pose', steps)

    def test_saved_mono_only_inverts_extrinsic_without_changing_time_offset(self):
        directory = self.write_recording(self.root, 'recording-001', with_calibration=False)
        (directory / 'mono.conf').write_text('''cam0_camera_model=double-sphere
cam0_distortion_model=ds
cam0_width=544
cam0_height=640
cam0_intrinsics_fx_fy_cx_cy=215,217,269,316
cam0_distortion_coefficients=-0.09,0.56,0,0
cam0_camera_T_BS_row_major=0,1,0,-0.02,-1,0,0,0.005,0,0,1,0.012,0,0,0,1
camera_imu_time_offset_s=0.00107
gyroscope_noise_density=0.00006
gyroscope_random_walk=0.00001
accelerometer_noise_density=0.00056
accelerometer_random_walk=0.00058
''', encoding='utf8')
        camera = analyze(str(directory), str(self.root / 'map'))['recordings'][0]['camera']
        self.assertEqual(camera['T_cam_imu'], [[0,-1,0,0.005],[1,0,0,0.02],[0,0,1,-0.012],[0,0,0,1]])
        self.assertEqual(camera['camera_imu_time_offset_s'], 0.00107)
        self.assertEqual(camera['intrinsics']['alpha'], 0.56)
        (directory / 'mono.conf').write_text('cam0_width=544\n', encoding='utf8')
        broken = analyze(str(directory), str(self.root / 'broken'))['recordings'][0]
        self.assertEqual(broken['camera']['mono_conf']['check_status'], 'invalid')
        self.assertIsNone(broken['camera']['T_cam_imu'])

    def test_errors_and_fresh_output(self):
        recording = self.write_recording(self.root / 'export', 'recording-001')
        out = self.root / 'once'
        analyze(str(recording), str(out))
        with self.assertRaises(FileExistsError):
            analyze(str(recording), str(out))
        with self.assertRaises(ValueError):
            analyze(str(self.root / 'missing'), str(self.root / 'x'))
        bad = self.root / 'bad.txt'
        bad.write_text('not a recording', encoding='utf8')
        with self.assertRaises(ValueError):
            analyze(str(bad), str(self.root / 'y'))
        malformed = self.root / 'malformed'
        malformed.mkdir()
        (malformed / 'odometry.csv').write_text('segment,source_epoch\n1,1\n', encoding='utf8')
        with self.assertRaises(ValueError):
            analyze(str(malformed), str(self.root / 'z'))

    # ------------------------------------------------------------------
    # Artifact indexing

    def make_glb(self, path, *, magic=b'glTF', version=2, generator='unit-test'):
        document = {'asset': {'version': '2.0', 'generator': generator}, 'meshes': [{'primitives': []}]}
        payload = json.dumps(document, separators=(',', ':')).encode('utf8')
        payload += b' ' * ((4 - len(payload) % 4) % 4)
        total = 12 + 8 + len(payload)
        data = struct.pack('<4sII', magic, version, total)
        data += struct.pack('<I4s', len(payload), b'JSON') + payload
        path.write_bytes(data)
        return document

    def make_ply(self, path):
        header = (
            'ply\nformat ascii 1.0\ncomment synthetic fixture\n'
            'element vertex 3\nproperty float x\nproperty float y\nproperty float z\n'
            'end_header\n0 0 0\n1 0 0\n0 1 0\n'
        )
        path.write_text(header, encoding='utf8')

    def make_blend(self, path):
        path.write_bytes(b'BLENDER-v300' + b'\x00' * 8)

    def make_mp4(self, path):
        def box(kind, payload=b''):
            return struct.pack('>I4s', 8 + len(payload), kind) + payload
        path.write_bytes(box(b'ftyp', b'isom\x00\x00\x02\x00isomiso2') + box(b'moov') + box(b'mdat', b'\x00' * 8))

    def test_artifacts_structural_evidence(self):
        assets = self.root / 'assets'
        assets.mkdir()
        glb = assets / 'scene.glb'
        self.make_glb(glb)
        ply = assets / 'mesh.ply'
        self.make_ply(ply)
        blend = assets / 'scene.blend'
        self.make_blend(blend)
        page = assets / 'viewer.html'
        page.write_text('<!doctype html><html><head><title>Viewer</title></head><body></body></html>', encoding='utf8')
        video = assets / 'tour.mp4'
        self.make_mp4(video)
        unknown = assets / 'notes.bin'
        unknown.write_bytes(b'opaque')
        out = self.root / 'artifact-out'
        report = artifacts([str(glb), str(ply), str(blend), str(page), str(video), str(unknown)], str(out))

        self.assertEqual(report['schema'], 'neo-artifacts/1')
        self.assertEqual(report['input_count'], 6)
        self.assertEqual(report['summary']['ok'], 1)
        self.assertEqual(report['summary']['warning'], 4)
        self.assertEqual(report['summary']['unsupported'], 1)
        self.assertFalse(report['summary']['all_structural_checks_passed'])
        self.assertFalse(report['valid'])
        self.assertTrue((out / 'artifacts.json').is_file())
        self.assertEqual(json.loads((out / 'artifacts.json').read_text(encoding='utf8')), report)

        entries = {entry['name']: entry for entry in report['artifacts']}
        self.assertEqual(entries['scene.glb']['validation']['status'], 'ok')
        self.assertEqual(entries['scene.glb']['evidence']['meshes'], 1)
        self.assertEqual(entries['scene.glb']['evidence']['asset_version'], '2.0')
        self.assertEqual(entries['scene.glb']['sha256'], hashlib.sha256(glb.read_bytes()).hexdigest())
        self.assertEqual(entries['scene.glb']['size_bytes'], glb.stat().st_size)
        self.assertEqual(entries['mesh.ply']['validation']['status'], 'warning')
        self.assertEqual(entries['mesh.ply']['evidence']['format'], 'ascii')
        self.assertEqual(entries['mesh.ply']['evidence']['elements'][0]['count'], 3)
        self.assertEqual(entries['scene.blend']['validation']['status'], 'warning')
        self.assertEqual(entries['scene.blend']['evidence']['version'], '300')
        self.assertEqual(entries['viewer.html']['validation']['status'], 'warning')
        self.assertEqual(entries['viewer.html']['evidence']['title'], 'Viewer')
        self.assertEqual(entries['tour.mp4']['validation']['status'], 'warning')
        self.assertTrue(entries['tour.mp4']['evidence']['has_moov'])
        self.assertTrue(entries['tour.mp4']['evidence']['has_mdat'])
        self.assertEqual(entries['notes.bin']['validation']['status'], 'unsupported')
        self.assertEqual(entries['notes.bin']['sha256'], hashlib.sha256(b'opaque').hexdigest())

        single_out = self.root / 'single-artifact'
        single = artifacts([str(glb)], str(single_out))
        self.assertTrue(single['valid'])
        self.assertTrue(single['summary']['all_structural_checks_passed'])

        # A bad header is indexed, but never upgraded to a structural pass.
        bad = self.root / 'bad.glb'
        self.make_glb(bad, magic=b'NOPE')
        bad_out = self.root / 'bad-artifacts'
        bad_report = artifacts([str(bad)], str(bad_out))
        self.assertEqual(bad_report['artifacts'][0]['validation']['status'], 'error')
        self.assertFalse(bad_report['summary']['all_structural_checks_passed'])
        self.assertFalse(bad_report['valid'])

    def test_svg_structural_failures_never_pass_artifact_acceptance(self):
        for i, content in enumerate([
            '<svg xmlns="http://www.w3.org/2000/svg">',
            '<not-svg/>', '<html><svg/></html>',
            '<svg xmlns="http://example.test/wrong"/>',
            '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>',
            '<svg/>',
        ]):
            with self.subTest(content=content):
                svg = self.root / f'image-{i}.svg'
                svg.write_text(content, encoding='utf8')
                result = artifacts([str(svg)], str(self.root / f'check-{i}'))
                self.assertIs(result['valid'], i >= 4)
                self.assertIs(result['summary']['all_structural_checks_passed'], i >= 4)
                self.assertEqual(result['artifacts'][0]['validation']['status'], 'ok' if i >= 4 else 'error')

    def test_blender_extended_header_rejects_invalid_length_revision_and_version(self):
        for i, (header, valid) in enumerate([
            (b'BLENDER17-01v0503', True), (b'BLENDER17-01v0500', True),
            (b'BLENDER17-01v050', False), (b'BLENDER19-01v0503', False),
            (b'BLENDER17-09v0503', False), (b'BLENDER17-01v05x3', False),
            (b'BLENDER17-01x0503', False),
        ]):
            with self.subTest(header=header):
                scene = self.root / f'camera-{i}.blend'
                scene.write_bytes(header + (b'REND' if valid else b''))
                result = artifacts([str(scene)], str(self.root / f'header-{i}'))
                self.assertIs(result['valid'], valid)
                entry = result['artifacts'][0]
                if valid:
                    self.assertEqual(entry['evidence']['version'], header[-4:].decode('ascii'))
                    self.assertNotIn('pointer_size', entry['evidence'])
                    self.assertEqual(entry['validation']['status'], 'warning')

    def test_artifacts_reject_directories_duplicates_and_missing(self):
        assets = self.root / 'assets'
        assets.mkdir()
        one = assets / 'one.html'
        one.write_text('<html><body></body></html>', encoding='utf8')
        two = assets / 'two.html'
        two.write_text('<html><body></body></html>', encoding='utf8')
        with self.assertRaises(ValueError):
            artifacts([], str(self.root / 'empty'))
        with self.assertRaises(ValueError):
            artifacts([str(assets)], str(self.root / 'dir'))
        with self.assertRaises(ValueError):
            artifacts([str(assets / 'missing.glb')], str(self.root / 'missing'))
        with self.assertRaises(ValueError):
            artifacts([str(one), str(one)], str(self.root / 'duplicate'))
        out = self.root / 'duplicate-ok'
        artifacts([str(one), str(two)], str(out))
        with self.assertRaises(FileExistsError):
            artifacts([str(one)], str(out))


if __name__ == '__main__':
    unittest.main()
