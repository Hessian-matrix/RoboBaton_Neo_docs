"""Synthetic RBR1/export/media fixtures for core.recording. No device access."""
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from core.recording import export, inspect, preview


def encoded(value):
    return json.dumps(value, separators=(',', ':')).encode()


def record(kind, channel, data, payload=b''):
    raw = encoded(data)
    head = struct.pack('<HHII', kind, channel, len(raw), len(payload))
    return head + struct.pack('<I', zlib.crc32(head + raw + payload)) + raw + payload


def jpeg(marker=1):
    return b'\xff\xd8' + bytes([marker & 0xff]) + b'\xff\xd9'


def fixture(identifier='a' * 32, number=1, session=None, volume=None,
            end_reason='user_stop', stamps=None, seqs=None, codec='jpeg',
            channel='gray', channel_id=None, payloads=None, random_access=None,
            source_complete='omit', complete=True):
    channel_id = channel_id or {'gray': 5, 'imu': 3, 'color': 4, 'odometry': 2}[channel]
    payloads = payloads or [jpeg(index + 1) for index in range(3)]
    total = len(payloads)
    stamps = stamps if stamps is not None else [
        {'sec': 12, 'nanosec': index + 1} for index in range(total)
    ]
    seqs = seqs if seqs is not None else [str(index + 1) for index in range(total)]
    config = {
        'format': 'RBR1',
        'recording_id': identifier,
        'channels': [channel],
        channel: {'codec': codec},
    }
    if session is not None:
        config.update(session_id=session, volume=volume)
    raw = encoded(config)
    head = struct.pack('<4sHHII32s12s', b'RBR1', 1, 64, number, len(raw),
                       identifier.encode(), bytes(12))
    segment = head + struct.pack('<I', zlib.crc32(head + raw)) + raw
    for index, payload in enumerate(payloads):
        stamp = stamps[index] if index < len(stamps) else None
        data = {'header': {'seq': seqs[index] if index < len(seqs) else None, 'stamp': stamp}}
        if random_access is not None:
            data['random_access'] = random_access
        meta = {'source_epoch': '1', 'data': data}
        segment += record(1, channel_id, meta, payload)
    segment += record(3, 0, {})
    counts = {name: '0' for name in ('gray', 'imu', 'color', 'odometry')}
    counts[channel] = str(total)
    result = {'recording_id': identifier, 'complete': complete, 'counts': counts,
              'end_reason': end_reason}
    if source_complete != 'omit':
        result['source_complete'] = source_complete
    if session is not None:
        result.update(session_id=session, volume=volume)
    return {
        'manifest.json': raw,
        'mono.conf': b'original calibration',
        'result.json': encoded(result),
        'segments/%06d.rbr' % number: segment,
    }


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, members=None, name='input', kind='dir'):
        members = members or fixture()
        target = self.root / name
        if kind == 'zip':
            with zipfile.ZipFile(target, 'w') as archive:
                for member, value in members.items():
                    archive.writestr(member, value)
        elif kind == 'tar':
            with tarfile.open(target, 'w') as archive:
                for member, value in members.items():
                    info = tarfile.TarInfo('./' + member)
                    info.size = len(value)
                    archive.addfile(info, io.BytesIO(value))
        else:
            target.mkdir()
            for member, value in members.items():
                path = target / member
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value)
        return target

    def assert_json(self, value):
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
        self.assertNotIn('"payload":', text)

    def test_inspect_archives_all_channels_and_unknown_completeness(self):
        for kind in ('dir', 'zip', 'tar'):
            source = self.write(fixture(channel='color', codec='mjpeg'),
                                name='raw-' + kind, kind=kind)
            report = inspect(source)
            self.assertTrue(report['valid'], kind)
            self.assertEqual(report['kind'], 'recording')
            self.assertEqual(report['channels'],
                             {'gray': 0, 'imu': 0, 'color': 3, 'odometry': 0})
            self.assertIsNone(report['summary']['source_complete'])
            codes = {item['code'] for item in report['diagnostics']}
            self.assertIn('unknown_source_complete', codes)
            self.assert_json(report)
        with self.assertRaises(ValueError):
            inspect(str(self.root / 'does-not-exist'))

    def test_raw_directory_redirect_never_consumes_external_recording(self):
        source = self.write(fixture(identifier='a'*32), 'allowed')
        outside = self.write(fixture(identifier='b'*32), 'outside')
        link = source / 'linked-recording'
        if sys.platform == 'win32':
            subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                           capture_output=True, check=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        try:
            for name, action in [('inspect', lambda out: inspect(source)),
                                 ('export', lambda out: export(source, out)),
                                 ('preview', lambda out: preview(source, out))]:
                with self.subTest(operation=name):
                    output = self.root / name
                    with self.assertRaisesRegex(ValueError, 'Redirected path'):
                        action(output)
                    self.assertFalse(output.exists())
            self.assertTrue((outside / 'segments/000001.rbr').is_file())
        finally:
            link.rmdir() if sys.platform == 'win32' else link.unlink()

    def test_combined_browser_archive_keeps_incomplete_volume_despite_good_crc(self):
        members = fixture(complete=False)
        final = json.loads(members['result.json'])
        final.update(volumes=[dict(volume=1, complete=False, color=None), dict(volume=2, complete=True)],
                     missing_volume_ranges=[], final_volume_unconfirmed=False)
        members['result.json'] = encoded(final)
        result = inspect(self.write(members, kind='zip'))
        self.assertFalse(result['valid'])
        self.assertTrue(result['recordings'][0]['structurally_closed'])
        issue = next(row for row in result['diagnostics'] if row['code'] == 'incomplete_volume')
        self.assertEqual([row['volume'] for row in issue['details']], [1])

    def test_missing_volume_missing_timestamp_and_partial(self):
        volume = self.write(
            fixture(session='session1', volume=2, end_reason='user_stop'),
            name='volume-002', kind='zip',
        )
        report = inspect(volume)
        self.assertFalse(report['valid'])
        by_code = {item['code']: item for item in report['diagnostics']}
        self.assertIn('missing_volume', by_code)
        self.assertEqual(by_code['missing_volume']['count'], 1)

        missing = self.write(
            fixture(stamps=[None, {'sec': 1, 'nanosec': 2}, None]),
            name='missing-stamp',
        )
        report = inspect(missing)
        self.assertFalse(report['valid'])
        by_code = {item['code']: item for item in report['diagnostics']}
        self.assertEqual(by_code['missing_timestamp']['count'], 2)

        members = fixture()
        key = 'segments/000001.rbr'
        members[key] = members[key][:-2]
        report = inspect(self.write(members, name='truncated'))
        self.assertFalse(report['valid'])
        codes = {item['code'] for item in report['diagnostics']}
        self.assertIn('damaged_or_truncated_segment', codes)
        self.assertIn('incomplete_input', codes)

        segment = self.write() / 'segments/000001.rbr'
        report = inspect(segment)
        self.assertFalse(report['valid'])
        self.assertTrue(report['recordings'][0]['structurally_closed'])
        self.assertIsNone(report['summary']['source_complete'])

    def test_declared_incomplete_and_source_complete_are_preserved(self):
        source = self.write(fixture(source_complete=False), name='source-incomplete')
        report = inspect(source)
        self.assertFalse(report['valid'])
        self.assertIs(report['summary']['source_complete'], False)
        codes = {item['code'] for item in report['diagnostics']}
        self.assertIn('source_incomplete', codes)
        self.assertNotIn('unknown_source_complete', codes)

    def test_export_manifest_links_and_no_duplicate_copy(self):
        source = self.write(fixture(channel='color', codec='mjpeg'), name='raw')
        output = self.root / 'export'
        report = export(source, output)
        self.assertTrue(report['valid'])
        self.assertEqual(report['output'], str(output))
        recording_dir = output / 'recording-001'
        manifest_path = recording_dir / 'recording.json'
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        self.assertEqual(manifest['report'], '../report.json')
        self.assertTrue((recording_dir / manifest['report']).is_file())
        self.assertEqual(manifest['config'], ['config-1.json'])
        self.assertTrue((recording_dir / manifest['config'][0]).is_file())
        self.assertEqual(manifest['indexes']['records'], 'records.jsonl')
        self.assertTrue((recording_dir / manifest['indexes']['records']).is_file())
        self.assertEqual(manifest['companions']['result'], 'result.json')
        self.assertEqual(manifest['payload_directories'], ['color'])
        self.assertEqual(len(list(output.rglob('report.json'))), 1)
        self.assertEqual(len(list(output.rglob('records.jsonl'))), 1)
        self.assert_json(report)
        with self.assertRaises(FileExistsError):
            export(source, output)

        prior = inspect(output)
        self.assertIs(prior['valid'], True)
        self.assertEqual(prior['kind'], 'export')
        self.assertIs(prior['original_valid'], True)
        self.assertEqual(prior['validity_scope'], 'not_rechecked')
        self.assertEqual(prior['channels']['color'], 3)
        self.assert_json(prior)

    def test_export_preserves_timestamp_precision(self):
        stamps = [
            {'sec': 9007199254740993, 'nanosec': 999999999},
            {'sec': 9007199254740994, 'nanosec': 1},
            {'sec': 9007199254740995, 'nanosec': 500000000},
        ]
        source = self.write(
            fixture(channel='color', codec='mjpeg', stamps=stamps), name='precision'
        )
        output = self.root / 'precision-export'
        export(source, output)
        rows = [
            json.loads(line) for line in
            (output / 'recording-001' / 'records.jsonl').read_text(encoding='utf-8').splitlines()
        ]
        data_rows = [row for row in rows if row.get('type') == 'data']
        self.assertEqual(
            [row['metadata']['data']['header']['stamp'] for row in data_rows], stamps
        )

    def test_preview_mjpeg_timestamp_precision_and_missing_values(self):
        stamps = [
            {'sec': 9007199254740993, 'nanosec': 999999999},
            {'sec': 9007199254740993, 'nanosec': 999999998},
            {'sec': 9007199254740993, 'nanosec': 999999997},
            {'sec': 9007199254740993, 'nanosec': 999999996},
            {'sec': 9007199254740993, 'nanosec': 999999995},
        ]
        source = self.write(
            fixture(channel='color', codec='mjpeg', stamps=stamps,
                    payloads=[jpeg(index + 1) for index in range(5)]),
            name='mjpeg',
        )
        output = self.root / 'preview-mjpeg'
        report = preview(source, output, count=3, channel='color')
        self.assertEqual(report['count'], 3)
        self.assertEqual(report['channels']['color'], 5)
        self.assertEqual(report['frames'][0]['timestamp'], stamps[0])
        self.assertEqual(report['frames'][-1]['timestamp'], stamps[-1])
        for frame in report['frames']:
            self.assertEqual(frame['file'], 'frames/frame-%06d.jpg'
                             % (report['frames'].index(frame) + 1))
            self.assertTrue((output / frame['file']).is_file())
            self.assertFalse(frame['timestamp_missing'])
        self.assert_json(report)
        with self.assertRaises(FileExistsError):
            preview(source, output, count=2, channel='color')
        with self.assertRaises(ValueError):
            preview(source, self.root / 'bad-count', count=0, channel='color')
        with self.assertRaises(ValueError):
            preview(source, self.root / 'bad-channel', count=1, channel='imu')

        missing = self.write(
            fixture(channel='color', codec='mjpeg',
                    stamps=[None, {'sec': 1, 'nanosec': 2}, None]),
            name='missing-timestamps',
        )
        report = preview(missing, self.root / 'preview-missing', count=3, channel='color')
        self.assertIsNone(report['frames'][0]['timestamp'])
        self.assertIsNone(report['frames'][-1]['timestamp'])
        self.assertTrue(report['frames'][0]['timestamp_missing'])
        warnings = {item['code']: item for item in report['warnings']}
        self.assertEqual(warnings['missing_timestamp']['count'], 2)

    def test_preview_count_is_bounded(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg',
                    payloads=[jpeg(index + 1) for index in range(30)]),
            name='many',
        )
        report = preview(source, self.root / 'preview-many', count=50, channel='color')
        self.assertEqual(report['count'], 24)
        self.assertEqual(report['requested_count'], 50)
        warnings = {item['code']: item for item in report['warnings']}
        self.assertEqual(warnings['count_capped']['count'], 1)

    def test_preview_single_frame_is_bounded_and_safe(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg',
                    payloads=[jpeg(index + 1) for index in range(5)]),
            name='single',
        )
        report = preview(source, self.root / 'preview-single', count=1, channel='color')
        self.assertEqual(report['count'], 1)
        self.assertTrue((self.root / 'preview-single' / report['frames'][0]['file']).is_file())

    def test_preview_corrupt_jpeg_is_reported(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg', payloads=[b'not a jpeg']),
            name='corrupt',
        )
        report = preview(source, self.root / 'preview-corrupt', count=1, channel='color')
        self.assertEqual(report['frames'][0]['status'], 'corrupt_jpeg')
        self.assertEqual(report['written_count'], 0)
        self.assertIsNone(report['frames'][0]['file'])
        self.assertFalse((self.root / 'preview-corrupt' / 'frames'
                          / 'frame-000001.jpg').exists())
        warnings = {item['code'] for item in report['warnings']}
        self.assertIn('corrupt_jpeg', warnings)

    def test_preview_h264_non_random_access(self):
        units = [b'\x00\x00\x00\x01\x65' + bytes([index]) for index in range(3)]
        source = self.write(
            fixture(channel='color', codec='h264', payloads=units,
                    random_access=False),
            name='h264-start',
        )
        report = preview(source, self.root / 'preview-h264', count=2, channel='color')
        self.assertEqual(report['count'], 2)
        for frame in report['frames']:
            self.assertEqual(frame['status'], 'not_independently_decodable')
            self.assertIsNone(frame['file'])
            self.assertFalse(frame['random_access'])
        warnings = {item['code'] for item in report['warnings']}
        self.assertIn('non_random_access_start', warnings)
        self.assertIn('no_random_access_units', warnings)
        self.assertIn('not_independently_decodable', warnings)

        keyframes = [b'\x00\x00\x00\x01\x65' + bytes([index]) for index in range(2)]
        source = self.write(
            fixture(channel='color', codec='h264', payloads=keyframes,
                    random_access=True),
            name='h264-keyframes',
        )
        report = preview(source, self.root / 'preview-h264-key', count=2, channel='color')
        self.assertEqual(report['count'], 2)
        for frame in report['frames']:
            self.assertIn(frame['status'], ('ffmpeg_unavailable', 'decode_failed'))
            self.assertEqual(frame['timestamp'], {'sec': 12, 'nanosec': 1}
                             if frame['index'] == 0 else {'sec': 12, 'nanosec': 2})

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg is not installed')
    def test_hevc_prefix_sei_preview_preserves_original_time(self):
        hevc = self.root / 'one.h265'
        generated = subprocess.run([
            shutil.which('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi',
            '-i', 'color=c=red:s=64x48:r=1', '-frames:v', '1', '-c:v', 'libx265',
            '-threads', '1', '-x265-params', 'pools=none:frame-threads=1:wpp=0:aud=0:repeat-headers=1:log-level=error',
            '-f', 'hevc', str(hevc)], capture_output=True, timeout=10)
        if b'Unknown encoder' in generated.stderr:
            self.skipTest('ffmpeg has no libx265 encoder')
        self.assertEqual(generated.returncode, 0, generated.stderr)
        data = hevc.read_bytes()
        offsets = [m.start() for m in re.finditer(b'\x00\x00\x00\x01|\x00\x00\x01', data)]
        units = [data[a:b] for a, b in zip(offsets, offsets[1:] + [len(data)])]
        def is_sei(unit):
            return (unit[4 if unit.startswith(b'\0\0\0\1') else 3] >> 1) & 63 == 39
        self.assertTrue(any(map(is_sei, units)))
        payload = b''.join([u for u in units if is_sei(u)] + [u for u in units if not is_sei(u)])
        source = self.write(fixture(channel='color', codec='h265', random_access=True,
                                    payloads=[payload]), 'hevc')
        exported = self.root / 'hevc-export'
        export(source, exported)
        for name, path in [('raw', source), ('exported', exported)]:
            target = self.root / ('preview-' + name)
            report = preview(path, target, count=1)
            self.assertEqual(report['written_count'], 1, report['frames'])
            self.assertEqual(report['frames'][0]['timestamp'], {'sec': 12, 'nanosec': 1})
            self.assertEqual(report['frames'][0]['sequence'], '1')
            self.assertTrue((target / report['frames'][0]['file']).read_bytes().startswith(b'\xff\xd8'))

    def test_prior_export_preview_and_reference_export(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg',
                    payloads=[jpeg(index + 1) for index in range(4)]),
            name='raw',
        )
        first = self.root / 'first'
        export(source, first)
        report = preview(first, self.root / 'preview-prior', count=2, channel='color')
        self.assertEqual(report['kind'], 'export')
        self.assertEqual(report['count'], 2)
        for frame in report['frames']:
            self.assertTrue((self.root / 'preview-prior' / frame['file']).is_file())
            self.assertIsNotNone(frame['timestamp'])
            self.assertFalse(frame['timestamp_missing'])
        recording = preview(first / 'recording-001', self.root / 'preview-recording',
                            count=2, channel='color')
        self.assertEqual(recording['kind'], 'export')
        self.assertEqual(recording['count'], 2)

        prior = inspect(first / 'recording-001')
        self.assertIsNone(prior['valid'])
        self.assertEqual(prior['kind'], 'export')
        self.assertEqual(prior['channels']['color'], 4)

        reference = self.root / 'reference'
        exported = export(first, reference)
        self.assertIs(exported['valid'], True)
        manifest = json.loads(
            (reference / 'recording-001' / 'recording.json').read_text(encoding='utf-8')
        )
        self.assertTrue((reference / 'recording-001' / manifest['report']).is_file()
                        or Path(manifest['report']).is_absolute())
        self.assertTrue((reference / 'recording-001' / manifest['indexes']['records']).is_file())
        self.assertFalse(list(reference.rglob('*.jpg')))
        self.assertFalse(list(reference.rglob('records.jsonl')))
        inspected_reference = inspect(reference)
        self.assertIsNone(inspected_reference['valid'])
        self.assertEqual(inspected_reference['kind'], 'export')
        self.assertEqual(inspected_reference['channels']['color'], 4)
        codes = {item['code'] for item in inspected_reference['diagnostics']}
        self.assertIn('reference_export_only', codes)
        with self.assertRaises(FileExistsError):
            export(first, reference)

    def test_preview_across_empty_and_short_volumes_matches_original_selection(self):
        for first_channel in ('gray', 'color'):
            first = self.write(fixture(identifier='1'*32, session='s', volume=1,
                end_reason='volume_rollover', channel=first_channel, payloads=[jpeg(11)]), first_channel + '1')
            last = self.write(fixture(identifier='2'*32, session='s', volume=2, channel='color',
                payloads=[jpeg(i) for i in range(12, 21)]), first_channel + '2')
            exported = self.root / (first_channel + '-export')
            export([first, last], exported)
            for count in (1, 6, 20):
                with self.subTest(first_channel=first_channel, count=count):
                    folder = self.root / (first_channel + str(count))
                    raw = preview([first, last], folder / 'raw', count=count)
                    prior = preview(exported, folder / 'prior', count=count)
                    expected = min(count, 9 + (first_channel == 'color'))
                    self.assertEqual(prior['written_count'], expected)
                    self.assertEqual(prior['channels']['color'], 9 + (first_channel == 'color'))
                    self.assertEqual(prior['written_count'], json.loads((folder / 'prior/preview.json').read_bytes())['written_count'])
                    for key in ('sequence', 'timestamp', 'recording_id'):
                        self.assertEqual([f[key] for f in prior['frames']], [f[key] for f in raw['frames']])
                    actual = [(folder / 'prior' / f['file']).read_bytes() for f in prior['frames']]
                    self.assertEqual(len(set(actual)), expected)
                    self.assertEqual(actual, [(folder / 'raw' / f['file']).read_bytes() for f in raw['frames']])
                    if count == 6:
                        self.assertEqual(actual[0], jpeg(11 if first_channel == 'color' else 12))
                        self.assertEqual(actual[-1], jpeg(20))

    def test_dependent_video_does_not_take_slots_from_independent_images(self):
        for codec in ('h264', 'h265'):
            video = self.write(fixture(identifier='a'*32, channel='color', codec=codec, random_access=False,
                                      payloads=[b'\x00\x00\x00\x01\x41\x01']*5), codec + '-video')
            jpeg_dir = self.write(fixture(identifier='b'*32, channel='color'), codec + '-jpeg')
            root = self.root / (codec + '-out')
            export([video, jpeg_dir], root)
            for name, source in [('original', [video, jpeg_dir]), ('export', root)]:
                target = self.root / (codec + name)
                report = preview(source, target, count=3)
                self.assertEqual(report['written_count'], 3)
                self.assertEqual([(target / f['file']).read_bytes() for f in report['frames']],
                                 [jpeg(1), jpeg(2), jpeg(3)])
            unavailable = preview(root / 'recording-001', self.root / (codec + '-alone'), count=2)
            self.assertEqual(unavailable['written_count'], 0)
            self.assertEqual([r['status'] for r in unavailable['frames']], ['not_independently_decodable']*2)

    def test_unknown_source_survives_multiple_exports(self):
        one = self.write(fixture(identifier='c'*32, channel='color', source_complete=True), 'first')
        two = self.write(fixture(identifier='d'*32, channel='color'), 'second')
        root = self.root / 'exported'
        export([one, two], root)
        result = preview(root, self.root / 'previews', count=2)
        self.assertIsNone(result['source_complete'])
        self.assertEqual([item['recording_id'] for item in result['frames']], ['c'*32, 'd'*32])

    def test_scalar_samples_do_not_need_image_payloads(self):
        source = self.write(fixture(channel='imu', payloads=[b'', b'']))
        root = self.root / 'exported'
        export(source, root)
        result = inspect(root / 'recording-001')
        self.assertEqual(result['channels']['imu'], 2)
        self.assertNotIn('missing_payload_file', result['recordings'][0]['issue_counts'])

    def test_exported_payload_paths_cannot_escape_recording_root(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg', payloads=[jpeg(1)]), name='escape'
        )
        output = self.root / 'escape-export'
        export(source, output)
        outside = self.root / 'outside.jpg'
        outside.write_bytes(jpeg(9))
        records_path = output / 'recording-001' / 'records.jsonl'
        rows = [json.loads(line) for line in records_path.read_text(encoding='utf-8').splitlines()]
        for row in rows:
            if row.get('type') == 'data':
                row['payload_file'] = '../outside.jpg'
        records_path.write_text(
            ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in rows),
            encoding='utf-8',
        )
        report = preview(output, self.root / 'escape-preview', count=1, channel='color')
        self.assertEqual(report['count'], 1)
        self.assertIn(report['frames'][0]['status'], ('missing_payload', 'corrupt_jpeg'))
        self.assertIsNone(report['frames'][0]['file'])
        self.assertEqual(outside.read_bytes(), jpeg(9))

    def test_exported_payload_symlink_outside_root_is_not_followed(self):
        source = self.write(
            fixture(channel='color', codec='mjpeg', payloads=[jpeg(1)]), name='symlink'
        )
        output = self.root / 'symlink-export'
        export(source, output)
        outside = self.root / 'outside-links'
        outside.mkdir()
        (outside / '000000001.jpg').write_bytes(jpeg(9))
        link = output / 'recording-001' / 'evil'
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            # Unprivileged Windows accounts can exercise the same redirected
            # directory boundary with a junction, without enabling developer mode.
            if sys.platform != 'win32':
                raise
            subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                           capture_output=True, check=True)
        records_path = output / 'recording-001' / 'records.jsonl'
        rows = [json.loads(line) for line in records_path.read_text(encoding='utf-8').splitlines()]
        for row in rows:
            if row.get('type') == 'data':
                row['payload_file'] = 'evil/000000001.jpg'
        records_path.write_text(
            ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in rows),
            encoding='utf-8',
        )
        report = preview(output, self.root / 'symlink-preview', count=1, channel='color')
        self.assertEqual(report['count'], 1)
        self.assertIn(report['frames'][0]['status'], ('missing_payload', 'corrupt_jpeg'))
        self.assertIsNone(report['frames'][0]['file'])
        self.assertFalse((self.root / 'symlink-preview' / 'frames'
                          / 'frame-000001.jpg').exists())

    def test_jpeg_sequence_and_media_inputs(self):
        folder = self.root / 'frames'
        folder.mkdir()
        for index in range(5):
            (folder / ('%03d.jpg' % index)).write_bytes(jpeg(index + 1))
        report = preview(folder, self.root / 'preview-sequence', count=2)
        self.assertEqual(report['kind'], 'jpeg_sequence')
        self.assertEqual(report['count'], 2)
        for frame in report['frames']:
            self.assertIsNone(frame['timestamp'])
            self.assertTrue(frame['timestamp_missing'])
            self.assertTrue((self.root / 'preview-sequence' / frame['file']).is_file())
        self.assert_json(report)

        inspected = inspect(folder)
        self.assertIsNone(inspected['valid'])
        self.assertEqual(inspected['kind'], 'jpeg_sequence')
        self.assertEqual(inspected['media'][0]['frames'], 5)

        video = self.root / 'fake.mp4'
        video.write_bytes(b'not a real video')
        inspected = inspect(video)
        self.assertIsNone(inspected['valid'])
        self.assertEqual(inspected['kind'], 'video')
        previewed = preview(video, self.root / 'preview-video', count=2)
        self.assertEqual(previewed['kind'], 'video')
        self.assertIsNone(previewed['valid'])
        self.assertTrue(previewed['warnings'])
        self.assert_json(previewed)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),
                         'ffmpeg and ffprobe are not installed')
    def test_ordinary_video_preview_with_ffmpeg(self):
        video = self.root / 'sample.mp4'
        completed = subprocess.run(
            [shutil.which('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi',
             '-i', 'testsrc=size=64x48:rate=5', '-t', '1', '-pix_fmt', 'yuv420p',
             '-y', str(video)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = preview(video, self.root / 'preview-real-video', count=3)
        self.assertEqual(report['kind'], 'video')
        self.assertEqual(report['count'], 3)
        for frame in report['frames']:
            self.assertIsNone(frame['timestamp'])
            self.assertIsNotNone(frame['offset_seconds'])
            self.assertTrue((self.root / 'preview-real-video' / frame['file']).is_file())
        self.assert_json(report)


if __name__ == '__main__':
    unittest.main()
