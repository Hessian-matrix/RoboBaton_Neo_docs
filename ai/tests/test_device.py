import json
import socket
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from core import device

CALIBRATION = {
    'camera': {
        'model': 'ds', 'width': 544, 'height': 640,
        'intrinsics': {'fx': 219.397117, 'fy': 217.800579, 'cx': 272.0,
                       'cy': 320.0, 'xi': -0.084097, 'alpha': 0.573236},
    },
    'T_cam_imu': [[0, -1, 0, 0.007399], [1, 0, 0, 0.023017],
                  [0, 0, 1, -0.007015], [0, 0, 0, 1]],
    'camera_imu_time_offset_s': 0.0,
    'imu': {
        'sample_rate_hz': 200,
        'gyroscope_noise_density': 6.41790173624e-5,
        'gyroscope_random_walk': 1.2001426432e-5,
        'accelerometer_noise_density': 0.000568661371658,
        'accelerometer_random_walk': 0.000588461703004,
    },
    'source': 'default',
}

COLOR_CONFIG = {
    'codec': 'mjpeg', 'width': 1080, 'height': 1280, 'fps': 5, 'quality': 90,
    'fps_max': 30, 'supported_fps': [30, 20, 15, 12, 10, 6, 5, 4, 3, 2, 1],
    'available_fps': [30, 20, 15, 12, 10, 6, 5, 4, 3, 2, 1],
}

GRAY_CONFIG = {'encoding': 'raw', 'pixel_format': 'mono8', 'width': 544,
               'height': 640, 'stride': 544, 'fps': 5}

COLOR_STREAM_CONFIG = {'codec': 'mjpeg', 'width': 1080, 'height': 1280,
                       'fps': 5, 'quality': 90}

IMU_SAMPLE = {
    'header': {'seq': '1', 'stamp': {'sec': 146, 'nanosec': 543970875}},
    'linear_acceleration': {'x': 0.01, 'y': -0.02, 'z': 9.8},
    'angular_velocity': {'x': 0.001, 'y': -0.002, 'z': 0.003},
}

ODOMETRY_SAMPLE = {
    'header': {'seq': '9007199254740993', 'stamp': {'sec': 148, 'nanosec': 230000000}},
    'pose': {'position': {'x': 1.25, 'y': -0.3, 'z': 0.08},
             'orientation': {'x': 0, 'y': 0, 'z': 0, 'w': 1}},
    'twist': {'linear': {'x': 0.2, 'y': 0.01, 'z': 0},
              'angular': {'x': 0, 'y': 0, 'z': 0.1}},
    'confidence': None,
    'trip_distance_m': 12.345,
}


def rbh(channel, fmt, sequence, payload):
    """One complete RBH1 message, fragmented to the 64 KiB limit."""
    parts = [payload[offset:offset + 65536] for offset in range(0, len(payload), 65536)]
    output = bytearray()
    position = 0
    for index, part in enumerate(parts):
        flags = (1 if index == 0 else 0) | (2 if index == len(parts) - 1 else 0)
        output += struct.pack('<4sHHHHIQIIII', b'RBH1', 1, 40, channel, fmt, flags,
                              sequence, len(payload), position, len(part), 0)
        output += part
        position += len(part)
    return bytes(output)


def stream_body(channel, config, samples):
    metadata = {'type': 'metadata', 'connection_id': channel,
                'stream': {'channels': [{'id': {'odometry': 2, 'imu': 3, 'color': 4, 'gray': 5, 'gray_jpeg': 6}[channel],
                                         'name': channel,
                                         'format': {'odometry': 1, 'imu': 1, 'color': 7, 'gray': 8, 'gray_jpeg': 7}[channel]}]},
                'config': config}
    output = bytearray(rbh(0, 1, 1, json.dumps(metadata, separators=(',', ':')).encode()))
    for index, sample in enumerate(samples, 1):
        output += rbh({'odometry': 2, 'imu': 3, 'color': 4, 'gray': 5, 'gray_jpeg': 6}[channel],
                      {'odometry': 1, 'imu': 1, 'color': 7, 'gray': 8, 'gray_jpeg': 7}[channel], index, sample)
    return bytes(output)


def gray_payload(sequence, pixel=None):
    header = {'header': {'seq': str(sequence),
                         'stamp': {'sec': sequence, 'nanosec': 125000000}}}
    prefix = json.dumps(header, separators=(',', ':')).encode()
    return struct.pack('<I', len(prefix)) + prefix + (pixel or b'\x00') * 348160


def color_payload(sequence):
    frame = {'header': {'seq': str(sequence),
                        'stamp': {'sec': sequence, 'nanosec': 0}},
             'pts_us': None, 'random_access': True}
    prefix = json.dumps(frame, separators=(',', ':')).encode()
    return struct.pack('<I', len(prefix)) + prefix + b'\xff\xd8\xff\xd9'


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def _dispatch(self):
        fixture = self.server.fixture
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else b''
        fixture.requests.append({'method': self.command, 'path': self.path,
                                 'headers': dict(self.headers), 'body': body})
        route = fixture.routes.get((self.command, self.path))
        if route is None:
            route = fixture.routes.get((self.command, urlsplit(self.path).path))
        if route is None:
            self._send(404, b'{"error":{"code":"NOT_FOUND"}}', 'application/json')
            return
        if callable(route):
            route(self)
            return
        status, payload, content_type = route
        self._send(status, payload, content_type)

    def _send(self, status, payload, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class DeviceFixture(unittest.TestCase):
    def setUp(self):
        self.httpd = _Server(('127.0.0.1', 0), _Handler)
        self.httpd.fixture = self
        self.routes = {}
        self.requests = []
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.address = 'http://127.0.0.1:%d' % self.httpd.server_address[1]
        self.tempdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.tempdir.cleanup()

    def json_route(self, method, path, value, status=200):
        self.routes[(method, path)] = (
            status, json.dumps(value).encode(), 'application/json')

    def stream_route(self, path, body):
        self.routes[('GET', path)] = (
            200, body, 'application/vnd.robobaton.stream')

    def abort_route(self, method, path):
        def abort(handler):
            try:
                handler.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            handler.close_connection = True
        self.routes[(method, path)] = abort


class AddressTests(DeviceFixture):
    def test_rejects_non_explicit_addresses(self):
        bad = [
            '', '   ', '192.168.11.1', 'ftp://192.168.11.1',
            'http://', 'http:///api', 'http://user:pass@127.0.0.1',
            'http://127.0.0.1/path', 'http://127.0.0.1/?x=1',
            'http://127.0.0.1/#fragment', 'http://127.0.0.1?',
            'http://127.0.0.1#', 'http://127.0.0.1:99999',
            'http://127.0.0.1:0', 'http://exa mple', None, 3,
        ]
        for address in bad:
            with self.subTest(address=address):
                with self.assertRaises(ValueError):
                    device.info(address, 'color')
        self.assertEqual(self.requests, [])

    def test_version_is_the_running_build_not_a_pending_package(self):
        self.json_route('GET', '/api/update', {'running': {'version': '2.2.0'},
                        'gateway_running': {'version': '2.2.0'}, 'package': {'version': '2.2.1'}})
        self.assertEqual(device.info(self.address, 'version')['version'], '2.2.0')

    def test_unknown_section_is_rejected_without_network(self):
        with self.assertRaises(ValueError):
            device.info(self.address, 'firmware')
        with self.assertRaises(ValueError):
            device.info(self.address, 'STATUS')
        self.assertEqual(self.requests, [])


class InfoTests(DeviceFixture):
    def test_calibration(self):
        self.json_route('GET', '/api/calibration/parameters', CALIBRATION)
        result = device.info(self.address, 'calibration')
        self.assertEqual(result['section'], 'calibration')
        self.assertEqual(result['calibration'], CALIBRATION)

    def test_color_keeps_documented_extra_fields(self):
        self.json_route('GET', '/api/color/config', COLOR_CONFIG)
        result = device.info(self.address, 'color')
        self.assertEqual(result['color'], COLOR_CONFIG)

    def test_recording_includes_card(self):
        card = {'state': 'ready', 'reason': 'ready', 'media_token': None,
                'total_bytes': None, 'available_bytes': '100',
                'read_bytes_per_sec': None, 'write_bytes_per_sec': 0}
        self.json_route('GET', '/api/recording', {'state': 'idle'})
        self.json_route('GET', '/api/monitor', {'tf_card': card})
        result = device.info(self.address, 'recording')
        self.assertEqual(result['recording'], {'state': 'idle'})
        self.assertEqual(result['tf_card'], card)

    def test_status_combines_read_only_state(self):
        vio = {'state': 'running', 'tracking': 'valid', 'error': None, 'warning': None}
        card = {'state': 'ready', 'reason': 'ready', 'media_token': None,
                'total_bytes': '1', 'available_bytes': '1',
                'read_bytes_per_sec': None, 'write_bytes_per_sec': None}
        self.json_route('GET', '/api/vio', vio)
        self.json_route('GET', '/api/recording', {'state': 'idle'})
        self.json_route('GET', '/api/color/config', COLOR_CONFIG)
        self.json_route('GET', '/api/monitor', {'tf_card': card})
        result = device.info(self.address)
        self.assertEqual(result['vio'], vio)
        self.assertEqual(result['recording'], {'state': 'idle'})
        self.assertEqual(result['color'], COLOR_CONFIG)
        self.assertEqual(result['tf_card'], card)
        self.assertTrue(all(item['method'] == 'GET' for item in self.requests))

    def test_device_error_propagates_from_reader(self):
        self.routes[('GET', '/api/calibration/parameters')] = (
            500, b'{"error":{"code":"CALIBRATION_LOAD_FAILED"}}', 'application/json')
        with self.assertRaises(RuntimeError):
            device.info(self.address, 'calibration')


class CaptureTests(DeviceFixture):
    def test_imu_samples_keep_original_json(self):
        self.stream_route('/api/stream?channels=imu',
                          stream_body('imu', None, [json.dumps(IMU_SAMPLE).encode()]))
        result = device.capture(self.address, 'imu', count=1)
        self.assertTrue(result['ok'])
        self.assertTrue(result['complete'])
        self.assertEqual(result['samples'], [IMU_SAMPLE])
        self.assertNotIn('output', result)

    def test_odometry_keeps_null_confidence_and_distance(self):
        self.json_route('GET', '/api/vio', dict(state='running', tracking='valid', error=None, warning=None))
        self.stream_route('/api/stream?channels=odometry',
                          stream_body('odometry', None,
                                      [json.dumps(ODOMETRY_SAMPLE).encode()]))
        result = device.capture(self.address, 'odometry', count=1)
        self.assertTrue(result['ok'])
        self.assertEqual(result['samples'], [ODOMETRY_SAMPLE])
        self.assertIsNone(result['samples'][0]['confidence'])

    def test_stopped_vio_does_not_wait_on_heartbeats(self):
        self.json_route('GET', '/api/vio', dict(state='stopped', tracking=None, error=None, warning=None))
        reply = device.capture(self.address, 'odometry')
        self.assertFalse(reply['ok'])
        self.assertEqual(reply['valid_poses'], 0)
        self.assertEqual([request['path'] for request in self.requests], ['/api/vio'])

    def test_initialization_does_not_produce_fake_poses(self):
        self.json_route('GET', '/api/vio', dict(state='running', tracking='initializing', error=None, warning=None))
        sample = dict(ODOMETRY_SAMPLE, pose=None, twist=None)
        self.stream_route('/api/stream?channels=odometry', stream_body('odometry', None, [json.dumps(sample).encode()]))
        result = device.capture(self.address, 'odometry')
        self.assertTrue(result['complete'])
        self.assertFalse(result['ok'])
        self.assertEqual(result['samples'], [sample])
        self.assertEqual(result['valid_poses'], 0)

    def test_new_gray_rates_and_jpeg_metadata(self):
        for channel, config, data in [('gray', dict(GRAY_CONFIG, fps=30), gray_payload(5)),
                                     ('gray_jpeg', dict(encoding='jpeg', pixel_format='mono8', width=544,
                                       height=640, quality=90, frame_rate_mode='fixed', fps=60, sequence_step=1), color_payload(5))]:
            self.stream_route('/api/stream?channels=' + channel, stream_body(channel, config, [data]))
            out = Path(self.tempdir.name) / channel
            reply = device.capture(self.address, channel, output=str(out))
            self.assertEqual(reply['config']['fps'], config['fps'])
            self.assertEqual(reply['frames'][0]['header']['seq'], '5')
            self.assertTrue((out / reply['frames'][0]['file']).read_bytes().endswith(data[-16:] if channel == 'gray' else data[-4:]))

    def test_gray_jpeg_conflict_does_not_change_configuration_or_consume_the_output_path(self):
        self.json_route('GET', '/api/gray_jpeg/config', {'fps': 60, 'available_fps': [30]})
        self.json_route('GET', '/api/stream?channels=gray_jpeg', {'error': {'code': 'IMAGE_CONFLICT'}}, status=409)
        self.assertEqual(device.info(self.address, 'gray_jpeg')['gray_jpeg']['available_fps'], [30])
        out = Path(self.tempdir.name) / 'images'
        with self.assertRaisesRegex(RuntimeError, 'IMAGE_CONFLICT.*30 fps.*60 fps'):
            device.capture(self.address, 'gray_jpeg', output=str(out))
        self.assertFalse(out.exists())
        self.assertTrue(all(request['method'] == 'GET' for request in self.requests))

    def test_impossible_fixed_rate_is_not_accepted(self):
        config = dict(encoding='jpeg', pixel_format='mono8', width=544, height=640,
                      quality=90, frame_rate_mode='fixed', fps=60, sequence_step=2)
        self.stream_route('/api/stream?channels=gray_jpeg', stream_body('gray_jpeg', config, [color_payload(5)]))
        out = Path(self.tempdir.name) / 'invalid'
        with self.assertRaisesRegex(ValueError, 'configuration'):
            device.capture(self.address, 'gray_jpeg', output=str(out))
        self.assertFalse(out.exists())

    def test_incomplete_stream_reports_partial_evidence(self):
        self.stream_route('/api/stream?channels=imu',
                          stream_body('imu', None, [json.dumps(IMU_SAMPLE).encode()]))
        result = device.capture(self.address, 'imu', count=3)
        self.assertFalse(result['ok'])
        self.assertFalse(result['complete'])
        self.assertEqual(result['received'], 1)
        self.assertEqual(result['samples'], [IMU_SAMPLE])
        self.assertIn('error', result)

    def test_gray_heartbeats_do_not_reset_the_sample_idle_deadline(self):
        for channel, config, make in [
            ('gray', GRAY_CONFIG, gray_payload),
            ('gray_jpeg', dict(encoding='jpeg', pixel_format='mono8', width=544, height=640,
                              quality=90, frame_rate_mode='fixed', fps=30, sequence_step=1), color_payload),
        ]:
            with self.subTest(channel=channel):
                body = (stream_body(channel, config, [make(1)])
                        + rbh(0, 1, 2, b'{"type":"heartbeat"}')
                        + rbh(5 if channel == 'gray' else 6, 8 if channel == 'gray' else 7, 2, make(2)))
                self.stream_route('/api/stream?channels=' + channel, body)
                output = Path(self.tempdir.name) / channel
                with patch.object(device.time, 'monotonic', side_effect=[0, 1, 8, 9]):
                    report = device.capture(self.address, channel, count=2, output=str(output))
                self.assertFalse(report['complete'])
                self.assertFalse(report['ok'])
                self.assertEqual(report['received'], 1)
                self.assertEqual(report['frames'][0]['header']['seq'], '1')
                self.assertIn('idle', report['error'])
                self.assertEqual(json.loads((output / 'capture.json').read_bytes()), report)
                self.assertEqual(len(report['frames']), 1)

    def test_truncated_gray_preserves_completed_frames_and_original_headers(self):
        body = stream_body('gray', GRAY_CONFIG, [gray_payload(i) for i in (7, 8, 9)])
        self.stream_route('/api/stream?channels=gray', body[:-17])
        output = Path(self.tempdir.name) / 'partial'
        result = device.capture(self.address, 'gray', count=3, output=str(output))
        self.assertFalse(result['ok'])
        self.assertFalse(result['complete'])
        self.assertEqual(result['received'], 2)
        self.assertIn('Truncated fragment', result['error'])
        self.assertEqual([f['header']['seq'] for f in result['frames']], ['7', '8'])
        self.assertEqual(result['frames'][0]['header']['stamp'], {'sec': 7, 'nanosec': 125000000})
        self.assertEqual(json.loads((output / 'capture.json').read_bytes()), result)
        self.assertEqual(set(p.name for p in output.iterdir()), {'001.pgm', '002.pgm', 'capture.json'})
        self.stream_route('/api/stream?channels=gray', stream_body('gray', GRAY_CONFIG, [gray_payload(10)]))
        resumed = device.capture(self.address, 'gray', output=str(Path(self.tempdir.name) / 'resumed'))
        self.assertTrue(resumed['ok'])
        self.assertEqual(resumed['frames'][0]['header']['seq'], '10')

    def test_truncated_imu_retains_consumable_prefix_but_initial_damage_still_raises(self):
        body = stream_body('imu', None, [json.dumps(IMU_SAMPLE).encode()] * 2)
        self.stream_route('/api/stream?channels=imu', body[:-7])
        result = device.capture(self.address, 'imu', count=2)
        self.assertEqual(result['samples'], [IMU_SAMPLE])
        self.assertEqual(result['received'], 1)
        self.assertFalse(result['ok'])
        self.assertIn('Truncated fragment', result['error'])
        self.stream_route('/api/stream?channels=imu', body[:17])
        with self.assertRaisesRegex(ValueError, 'Truncated header'):
            device.capture(self.address, 'imu')

    def test_gray_requires_fresh_output_directory(self):
        with self.assertRaises(ValueError):
            device.capture(self.address, 'gray', count=1)
        with self.assertRaises(ValueError):
            device.capture(self.address, 'imu', count=1, output='somewhere')
        existing = Path(self.tempdir.name) / 'existing'
        existing.mkdir()
        with self.assertRaises(FileExistsError):
            device.capture(self.address, 'gray', count=1, output=str(existing))
        self.assertEqual(self.requests, [])

    def test_gray_writes_pgm_and_metadata(self):
        body = stream_body('gray', GRAY_CONFIG,
                           [gray_payload(7, b'\x01'), gray_payload(8, b'\x02')])
        self.stream_route('/api/stream?channels=gray', body)
        output = Path(self.tempdir.name) / 'gray'
        result = device.capture(self.address, 'gray', count=2, output=str(output))
        self.assertTrue(result['ok'])
        self.assertEqual(result['received'], 2)
        self.assertEqual(result['config'], GRAY_CONFIG)
        self.assertEqual([frame['file'] for frame in result['frames']],
                         ['001.pgm', '002.pgm'])
        self.assertEqual([frame['header']['seq'] for frame in result['frames']], ['7', '8'])
        first = (output / '001.pgm').read_bytes()
        self.assertTrue(first.startswith(b'P5\n544 640\n255\n'))
        self.assertEqual(first[-348160:], b'\x01' * 348160)

    def test_color_jpeg_is_saved_without_decoding(self):
        self.stream_route('/api/stream?channels=color',
                          stream_body('color', COLOR_STREAM_CONFIG, [color_payload(11)]))
        output = Path(self.tempdir.name) / 'color'
        result = device.capture(self.address, 'color', count=1, output=str(output))
        self.assertTrue(result['ok'])
        self.assertEqual(result['frames'][0]['file'], '001.jpg')
        self.assertIsNone(result['frames'][0]['pts_us'])
        self.assertTrue(result['frames'][0]['random_access'])
        self.assertEqual((output / '001.jpg').read_bytes(), b'\xff\xd8\xff\xd9')

    def test_mjpeg_jump_keeps_actual_sequence_and_does_not_claim_target_rate(self):
        self.stream_route('/api/stream?channels=color', stream_body('color', COLOR_STREAM_CONFIG,
                                                                   [color_payload(i) for i in (20, 21, 23)]))
        path = Path(self.tempdir.name) / 'mjpeg'
        result = device.capture(self.address, 'color', 3, str(path))
        self.assertEqual([frame['header']['seq'] for frame in result['frames']], ['20', '21', '23'])
        self.assertTrue(result['complete'])
        self.assertEqual(result['timing']['sequence_discontinuities'], 1)
        self.assertAlmostEqual(result['timing']['observed_hz'], 2 / 3)
        self.assertIn('warning', json.loads((path / 'capture.json').read_bytes()))

    def test_decimated_raw_gray_sensor_sequence_is_not_a_drop_counter(self):
        self.stream_route('/api/stream?channels=gray', stream_body('gray', GRAY_CONFIG,
                                                                 [gray_payload(1), gray_payload(13)]))
        result = device.capture(self.address, 'gray', 2, str(Path(self.tempdir.name) / 'raw'))
        self.assertIsNone(result['timing']['sequence_discontinuities'])
        self.assertNotIn('warning', result)

    def test_count_and_channel_validation(self):
        for channel, count in [('imu', 0), ('imu', 101), ('gray', 11),
                               ('gray', True), ('depth', 1), ('preview', 1)]:
            with self.subTest(channel=channel, count=count):
                with self.assertRaises(ValueError):
                    device.capture(self.address, channel, count=count)
        self.assertEqual(self.requests, [])


class RecordTests(DeviceFixture):
    def test_status_is_read_only(self):
        self.json_route('GET', '/api/recording', {'state': 'idle'})
        result = device.record(self.address)
        self.assertTrue(result['ok'])
        self.assertEqual(result['recording'], {'state': 'idle'})
        self.assertEqual([item['method'] for item in self.requests], ['GET'])
        with self.assertRaises(ValueError):
            device.record(self.address, 'status', channels=['gray'])

    def test_check_reads_preflight_and_reports_device_error(self):
        self.json_route('GET', '/api/recording/check?channels=gray,imu',
                        {'state': 'untested', 'active': None, 'result': None})
        result = device.record(self.address, 'check')
        self.assertTrue(result['ok'])
        self.assertEqual(result['channels'], ['gray', 'imu'])
        self.assertEqual(self.requests[-1]['method'], 'GET')

        self.routes[('GET', '/api/recording/check?channels=color')] = (
            409, b'{"error":{"code":"CHECK_ACTIVE"}}', 'application/json')
        rejected = device.record(self.address, 'check', channels=['color'])
        self.assertFalse(rejected['ok'])
        self.assertEqual(rejected['outcome'], 'rejected')
        self.assertEqual(rejected['error'], 'CHECK_ACTIVE')
        self.assertEqual(rejected['http_status'], 409)

    def test_start_requires_confirmation_channels_and_no_id(self):
        with self.assertRaises(ValueError):
            device.record(self.address, 'start', channels=['gray'])
        with self.assertRaises(ValueError):
            device.record(self.address, 'start', channels=['gray'], confirm=1)
        with self.assertRaises(ValueError):
            device.record(self.address, 'start', confirm=True)
        with self.assertRaises(ValueError):
            device.record(self.address, 'start', channels=['gray', 'gray'], confirm=True)
        with self.assertRaises(ValueError):
            device.record(self.address, 'start', channels=['gray'], confirm=True,
                          recording_id='a' * 32)
        self.assertEqual(self.requests, [])

    def test_start_sends_one_post_with_key(self):
        recording_id = 'a' * 32
        self.json_route('POST', '/api/recording',
                        {'action': 'start', 'accepted': True,
                         'recording_id': recording_id}, status=202)
        result = device.record(self.address, 'start', channels=['gray', 'imu'],
                               confirm=True)
        self.assertTrue(result['ok'])
        self.assertEqual(result['outcome'], 'accepted')
        self.assertEqual(result['recording_id'], recording_id)
        self.assertRegex(result['idempotency_key'],
                         r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request['method'], 'POST')
        self.assertEqual(json.loads(request['body']),
                         {'action': 'start', 'channels': ['gray', 'imu']})
        self.assertEqual(request['headers']['Idempotency-Key'],
                         result['idempotency_key'])

    def test_start_rejection_keeps_key_for_same_request(self):
        self.routes[('POST', '/api/recording')] = (
            409, b'{"error":{"code":"RECORDING_ACTIVE"}}', 'application/json')
        result = device.record(self.address, 'start', channels=['gray'], confirm=True)
        self.assertFalse(result['ok'])
        self.assertEqual(result['outcome'], 'rejected')
        self.assertEqual(result['error'], 'RECORDING_ACTIVE')
        self.assertIn('idempotency_key', result)
        self.assertEqual(len(self.requests), 1)

    def test_start_uncertain_outcome_is_not_retried(self):
        self.abort_route('POST', '/api/recording')
        result = device.record(self.address, 'start', channels=['gray'], confirm=True)
        self.assertFalse(result['ok'])
        self.assertEqual(result['outcome'], 'uncertain')
        self.assertIn('idempotency_key', result)
        self.assertEqual(len(self.requests), 1)

    def test_stop_validates_id_and_sends_one_post(self):
        recording_id = 'b' * 32
        with self.assertRaises(ValueError):
            device.record(self.address, 'stop', confirm=True)
        with self.assertRaises(ValueError):
            device.record(self.address, 'stop', recording_id='B' * 32, confirm=True)
        with self.assertRaises(ValueError):
            device.record(self.address, 'stop', recording_id=recording_id,
                          channels=['gray'], confirm=True)
        self.assertEqual(self.requests, [])

        self.json_route('POST', '/api/recording',
                        {'action': 'stop', 'accepted': True,
                         'recording_id': recording_id}, status=202)
        result = device.record(self.address, 'stop', recording_id=recording_id,
                               confirm=True)
        self.assertTrue(result['ok'])
        self.assertEqual(result['action'], 'stop')
        self.assertEqual(result['recording_id'], recording_id)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(json.loads(self.requests[0]['body']),
                         {'action': 'stop', 'recording_id': recording_id})
        self.assertEqual(self.requests[0]['headers']['Idempotency-Key'],
                         result['idempotency_key'])

    def test_stop_rejects_mismatched_acceptance_without_retry(self):
        recording_id = 'c' * 32
        self.json_route('POST', '/api/recording',
                        {'action': 'stop', 'accepted': True,
                         'recording_id': 'd' * 32}, status=202)
        result = device.record(self.address, 'stop', recording_id=recording_id,
                               confirm=True)
        self.assertFalse(result['ok'])
        self.assertEqual(result['outcome'], 'uncertain')
        self.assertIn('idempotency_key', result)
        self.assertEqual(len(self.requests), 1)


if __name__ == '__main__':
    unittest.main()
