"""Read-only device information, bounded capture and recording control.

Every operation needs an explicit HTTP device origin such as
``http://192.168.11.1``.  Query operations never change device state; the
recording start/stop operations require ``confirm=True`` and send exactly one
request with a caller-visible idempotency key.
"""
from __future__ import annotations

import http.client
import json
import re
import struct
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from robobaton_sdk.client import Device as _Device, decode_color
from robobaton_sdk.transport import records

__all__ = ['info', 'capture', 'record']

_SECTIONS = ('status', 'calibration', 'recording', 'color', 'gray', 'gray_jpeg', 'version')
_CAPTURE_CHANNELS = ('imu', 'odometry', 'gray', 'gray_jpeg', 'color')
_RECORD_ACTIONS = ('status', 'check', 'start', 'stop')
_RECORDING_CHANNELS = ('gray', 'imu', 'color', 'odometry')
_CAPTURE_LIMITS = {'imu': 100, 'odometry': 100, 'gray': 10, 'gray_jpeg': 10, 'color': 10}
_IMAGE_EXTENSION = {'mjpeg': '.jpg', 'h264': '.h264', 'h265': '.h265'}
_RECORDING_ID = re.compile(r'[0-9a-f]{32}')


def _device(address):
    """Validate an explicit HTTP(S) origin and return a fresh SDK client."""
    if not isinstance(address, str):
        raise ValueError('Device address must be a string')
    if not address or address != address.strip() or any(character.isspace() for character in address):
        raise ValueError('Device address must be a non-empty URL without whitespace')
    try:
        parts = urlsplit(address)
    except ValueError as error:
        raise ValueError('Invalid device address') from error
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('Use an explicit HTTP device base address such as http://192.168.11.1')
    if parts.username is not None or parts.password is not None:
        raise ValueError('Device address must not contain credentials')
    if parts.path not in ('', '/') or parts.query or parts.fragment or '?' in address or '#' in address:
        raise ValueError('Device address must not contain a path, query or fragment')
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError('Invalid device port') from error
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('Invalid device port')
    return _Device(address)


def _mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f'Invalid {label} response')
    return value


def _monitor(device):
    return _mapping(device.monitor(), 'monitor')


def _get_json(device, path):
    """Small read-only GET; the checked-in SDK validator rejects documented
    color fields such as supported_fps, so the raw JSON is validated here."""
    connection = device.connection(12)
    try:
        connection.request('GET', '/api' + path)
        response = connection.getresponse()
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError('Device response too large')
        body = json.loads(raw) if raw else None
        if response.status != 200:
            raise RuntimeError(response.status, body)
        return body
    finally:
        connection.close()


def _color_config(device):
    value = _mapping(_get_json(device, '/color/config'), 'color configuration')
    codec = value.get('codec')
    if codec not in ('mjpeg', 'h264', 'h265') or value.get('width') != 1080 or value.get('height') != 1280:
        raise ValueError('Invalid color configuration')
    if type(value.get('fps')) is not int or not 1 <= value['fps'] <= 60:
        raise ValueError('Invalid color configuration')
    specific = 'quality' if codec == 'mjpeg' else 'bitrate_kbps'
    other = 'bitrate_kbps' if codec == 'mjpeg' else 'quality'
    allowed = {'codec', 'width', 'height', 'fps', specific,
               'fps_max', 'supported_fps', 'available_fps'}
    if specific not in value or other in value or set(value) - allowed:
        raise ValueError('Invalid color configuration')
    limits = {'fps_max': (1, 60),
              specific: (1, 90) if codec == 'mjpeg' else (64, 20000)}
    for name, (low, high) in limits.items():
        if name in value and (type(value[name]) is not int or not low <= value[name] <= high):
            raise ValueError('Invalid color configuration')
    for name in ('supported_fps', 'available_fps'):
        if name in value and not (
                isinstance(value[name], list)
                and all(type(item) is int and 1 <= item <= 60 for item in value[name])):
            raise ValueError('Invalid color configuration')
    return value


def _error_details(error):
    """Extract the public error code from an SDK ``RuntimeError(status, body)``."""
    status = error.args[0] if error.args and isinstance(error.args[0], int) else None
    body = error.args[1] if len(error.args) > 1 else None
    code = None
    if isinstance(body, dict):
        detail = body.get('error')
        if isinstance(detail, dict) and isinstance(detail.get('code'), str):
            code = detail['code']
    return status, code, body if isinstance(body, (dict, list)) else None


def info(address: str, section: str = 'status') -> dict:
    """Read one device section without changing any state.

    ``status`` combines the VIO process state, current recording task, color
    configuration and TF-card status.  ``calibration`` returns the effective
    DS parameters (never writes them), ``recording`` returns the current task
    plus card status and ``color`` returns the effective color configuration.
    """
    if not isinstance(section, str) or section not in _SECTIONS:
        raise ValueError('Unknown device information section')
    device = _device(address)
    if section == 'version':
        update = _mapping(_get_json(device, '/update'), 'running version')
        return {'address': address, 'section': section,
                'version': (update.get('running') or {}).get('version'),
                'gateway_version': (update.get('gateway_running') or {}).get('version'),
                'maintenance': update.get('maintenance')}
    if section in ('gray', 'gray_jpeg'):
        return {'address': address, 'section': section,
                section: _mapping(_get_json(device, f'/{section}/config'), section + ' configuration')}
    if section == 'calibration':
        return {
            'address': address,
            'section': 'calibration',
            'calibration': device.calibration_parameters(),
        }
    if section == 'recording':
        return {
            'address': address,
            'section': 'recording',
            'recording': _mapping(device.recording(), 'recording'),
            'tf_card': _monitor(device).get('tf_card'),
        }
    if section == 'color':
        return {
            'address': address,
            'section': 'color',
            'color': _color_config(device),
        }
    return {
        'address': address,
        'section': 'status',
        'vio': device.vio_status(),
        'recording': _mapping(device.recording(), 'recording'),
        'color': _color_config(device),
        'tf_card': _monitor(device).get('tf_card'),
    }


def _output_directory(output):
    if output is None:
        raise ValueError('gray and color capture require a fresh output directory')
    if not isinstance(output, str) or not output:
        raise ValueError('output must be a non-empty directory path string')
    path = Path(output)
    if path.exists() or path.is_symlink():
        raise FileExistsError('Output already exists: ' + str(path))
    return path


def _write(path, *parts):
    total = 0
    with path.open('xb') as handle:
        for part in parts:
            handle.write(part)
            total += len(part)
    return total


def _gray_stream(device, channel):
    """Use the SDK's RBH1 reassembler with the newer 5/30 raw and fixed-rate JPEG descriptors."""
    jpeg = channel == 'gray_jpeg'
    channel_id, expected_format = (6, 7) if jpeg else (5, 8)
    connection = device.connection(10)
    try:
        connection.request('GET', '/api/stream?channels=' + channel)
        with connection.getresponse() as response:
            if response.status != 200:
                detail = response.read(4096).decode(errors='replace')
                if response.status == 409 and 'IMAGE_CONFLICT' in detail:
                    hint = 'Check for another subscriber and the available_fps in info --section ' + channel + '.'
                    if jpeg:
                        hint += ' With VIO active, use 30 fps instead of 60 fps for JPEG gray.'
                    else:
                        hint += ' Raw gray at 30 fps conflicts with full color and JPEG gray.'
                    raise RuntimeError(f'HTTP 409 IMAGE_CONFLICT: {hint} No settings were changed.')
                raise RuntimeError(response.status, detail)
            if response.getheader('Content-Type', '').replace(' ', '') != 'application/vnd.robobaton.stream':
                raise ValueError('Unsupported stream version')
            config = None
            previous_seq = previous_ns = None
            for number, fmt, seq, payload in records(response, formats=(1, expected_format)):
                if number == 0 and fmt == 1:
                    control = json.loads(payload)
                    if control.get('type') == 'error':
                        raise RuntimeError(control)
                    if control.get('type') != 'metadata':
                        yield 'control', fmt, seq, control
                        continue
                    expected = [{'id': channel_id, 'name': channel, 'format': expected_format}]
                    if config is not None or control.get('stream', {}).get('channels') != expected:
                        raise ValueError('Unexpected grayscale stream descriptor')
                    config = _mapping(control.get('config'), 'gray configuration')
                    if (config.get('width'), config.get('height'), config.get('pixel_format')) != (544, 640, 'mono8'):
                        raise ValueError('Expected a 544x640 mono8 stream')
                    if jpeg:
                        mode = config.get('frame_rate_mode')
                        step = config.get('sequence_step')
                        if (config.get('encoding') != 'jpeg' or config.get('quality') != 90
                                or mode not in ('fixed', 'source') or mode == 'fixed' and (
                                    config.get('fps') not in (30, 60) or type(step) is not int
                                    or step not in (1, 2) or config['fps'] * step > 60)):
                            raise ValueError('Unsupported grayscale JPEG configuration')
                    elif config.get('encoding') != 'raw' or config.get('stride') != 544 or config.get('fps') not in (5, 30):
                        raise ValueError('Unsupported raw grayscale configuration')
                    continue
                if config is None or (number, fmt) != (channel_id, expected_format):
                    raise ValueError('Missing or mismatched grayscale metadata')
                if jpeg:
                    # Gray JPEG and color MJPEG share format 7, but not the rate descriptor.
                    frame = decode_color(payload, {'codec': 'mjpeg'})
                    pixels = frame['data']
                    if len(pixels) > 1048576 or not pixels.startswith(b'\xff\xd8') or not pixels.endswith(b'\xff\xd9'):
                        raise ValueError('Invalid grayscale JPEG payload')
                    frame['config'] = config
                else:
                    if not 348165 <= len(payload) <= 348416:
                        raise ValueError('Invalid grayscale frame length')
                    length = struct.unpack_from('<I', payload)[0]
                    if len(payload) != 4 + length + 544 * 640:
                        raise ValueError('Invalid grayscale pixel count')
                    head = _mapping(json.loads(payload[4:4+length]), 'gray frame')
                    frame = {'header': head.get('header'), 'config': config, 'data': memoryview(payload)[4+length:]}
                header = _mapping(frame.get('header'), 'gray header')
                value = header.get('seq')
                if (not isinstance(value, str) or not re.fullmatch('[1-9][0-9]{0,19}', value)
                        or int(value) >= 2**64 or previous_seq is not None and int(value) <= previous_seq):
                    raise ValueError('Invalid or regressing gray sequence')
                previous_seq = int(value)
                if 'stamp' not in header:
                    raise ValueError('Missing gray timestamp field')
                stamp = header['stamp']
                if stamp is not None:
                    if (not isinstance(stamp, dict) or type(stamp.get('sec')) is not int
                            or type(stamp.get('nanosec')) is not int or not 0 <= stamp['nanosec'] < 10**9):
                        raise ValueError('Invalid gray timestamp')
                    ns = stamp['sec'] * 10**9 + stamp['nanosec']
                    if not 0 <= ns < 2**63 or previous_ns is not None and ns <= previous_ns:
                        raise ValueError('Invalid or regressing gray timestamp')
                    previous_ns = ns
                yield channel, fmt, seq, frame
    finally:
        connection.close()


def _capture_image(directory, channel, item, index):
    data = item.get('data')
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError('Image frame without binary data')
    config = _mapping(item.get('config'), 'image configuration')
    if channel == 'gray':
        if not isinstance(config.get('width'), int) or not isinstance(config.get('height'), int):
            raise ValueError('Gray frame without dimensions')
        extension = '.pgm'
        parts = (b'P5\n%d %d\n255\n' % (config['width'], config['height']), data)
    else:
        extension = '.jpg' if channel == 'gray_jpeg' else _IMAGE_EXTENSION.get(config.get('codec'))
        if extension is None:
            raise ValueError('Unsupported color codec')
        parts = (data,)
    name = '%03d%s' % (index, extension)
    written = _write(directory / name, *parts)
    metadata = {key: value for key, value in item.items() if key not in ('data', 'config')}
    metadata.update(file=name, bytes=written)
    return metadata, config


def _sample_timing(items, channel, config):
    # Raw gray uses the sensor sequence, not a renumbered 5 or 30 Hz counter.
    # Only compare strides when the sender defines the expected sequence step.
    step = None if channel == 'gray' else (config or {}).get('sequence_step', 1)
    previous_seq = first_ns = previous_ns = None
    gaps = missing_stamps = regressions = 0
    for item in items:
        header = item['header']
        seq = int(header['seq'])
        if previous_seq is not None and step is not None and seq - previous_seq != step:
            gaps += 1
        previous_seq = seq
        stamp = header['stamp']
        if stamp is None:
            missing_stamps += 1
            continue
        ns = stamp['sec'] * 1_000_000_000 + stamp['nanosec']
        if first_ns is None:
            first_ns = ns
        if previous_ns is not None and ns <= previous_ns:
            regressions += 1
        previous_ns = ns
    hz = None
    if len(items) > 1 and not missing_stamps and not regressions:
        hz = (len(items) - 1) * 1_000_000_000 / (previous_ns - first_ns)
    return {'observed_hz': hz, 'null_stamps': missing_stamps, 'non_increasing_stamps': regressions,
            'sequence_discontinuities': gaps if step is not None and len(items) > 1 else None,
            'note': 'Short sample only. Complete means requested count received, not lossless delivery.'}


def capture(address: str, channel: str, count: int = 1, output: str | None = None) -> dict:
    """Capture a bounded number of records from one live stream channel.

    ``imu`` and ``odometry`` return their original JSON samples in memory.
    ``gray``, ``gray_jpeg`` and ``color`` require a non-existing ``output``
    directory; each unit is written once (never overwritten) and metadata keeps
    the device sequence, timestamps and nulls unchanged.  Raw gray is stored as
    an 8-bit PGM; color units use the configured JPEG/H.264/H.265 extension.
    """
    if not isinstance(channel, str) or channel not in _CAPTURE_CHANNELS:
        raise ValueError('channel must be imu, odometry, gray, gray_jpeg or color')
    limit = _CAPTURE_LIMITS[channel]
    if type(count) is not int or not 1 <= count <= limit:
        raise ValueError('count must be an integer from 1 to %d for %s' % (limit, channel))
    if channel in ('imu', 'odometry') and output is not None:
        raise ValueError('output is only used by image capture')
    device = _device(address)
    directory = _output_directory(output) if channel in ('gray', 'gray_jpeg', 'color') else None
    if channel == 'odometry':
        vio = device.vio_status()
        if vio['state'] != 'running':
            return {'ok': False, 'complete': False, 'address': address, 'channel': channel,
                    'requested': count, 'received': 0, 'samples': [], 'valid_poses': 0, 'vio': vio,
                    'error': 'VIO is not running. Start it explicitly and check tracking before sampling poses.'}

    items = []
    config = None
    complete = False
    stream_error = None
    stream = _gray_stream(device, channel) if channel in ('gray', 'gray_jpeg') else device.observe([channel])
    last_sample = time.monotonic()
    try:
        for name, _format, _sequence, item in stream:
            if name == 'control':
                # VIO can stop after the status read. Heartbeats keep the HTTP socket alive indefinitely.
                if time.monotonic() - last_sample >= 6:
                    break
                continue
            last_sample = time.monotonic()
            if directory is not None:
                if not items:
                    directory.mkdir(parents=True, exist_ok=False)
                metadata, frame_config = _capture_image(directory, channel, item, len(items) + 1)
                if config is None:
                    config = frame_config
                items.append(metadata)
            else:
                items.append(_mapping(item, channel))
            if len(items) >= count:
                complete = True
                break
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
        if not items:
            raise
        stream_error = '%s: %s' % (type(error).__name__, error)
    finally:
        stream.close()

    result = {
        'ok': complete,
        'complete': complete,
        'address': address,
        'channel': channel,
        'requested': count,
        'received': len(items),
        'timing': _sample_timing(items, channel, config),
    }
    timing = result['timing']
    if timing['sequence_discontinuities'] or timing['null_stamps'] or timing['non_increasing_stamps']:
        result['warning'] = 'Sample timing or sequence is discontinuous. Inspect timing and source headers before fusion.'
    if directory is not None:
        result['output'] = str(directory)
        result['config'] = config
        result['frames'] = items
    else:
        result['samples'] = items
    if channel == 'odometry':
        result['vio'] = vio
        result['valid_poses'] = sum(row['pose'] is not None and row['header']['stamp'] is not None for row in items)
        if complete and not result['valid_poses']:
            result.update(ok=False, error='Received no timestamped poses. Check VIO initialization and tracking.')
    if not complete:
        result['error'] = stream_error or 'Stream ended or stayed idle before the requested count'
    if directory is not None and items:
        (directory / 'capture.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    return result


def _record_channels(channels, required):
    if channels is None:
        if required:
            raise ValueError('start requires explicit channels')
        return ['gray', 'imu']
    if not isinstance(channels, (list, tuple)):
        raise ValueError('channels must be a list of channel names')
    channels = list(channels)
    if any(not isinstance(channel, str) for channel in channels):
        raise ValueError('channels must be unique names from gray, imu, color, odometry')
    if not channels or len(set(channels)) != len(channels) or not set(channels) <= set(_RECORDING_CHANNELS):
        raise ValueError('channels must be unique names from gray, imu, color, odometry')
    return channels


def _recording_id(value):
    if not isinstance(value, str) or not _RECORDING_ID.fullmatch(value):
        raise ValueError('recording_id must be 32 lowercase hexadecimal characters')
    return value


def _rejected(action, error, key=None, detail=None):
    status, code, body = _error_details(error)
    result = {
        'ok': False,
        'action': action,
        'outcome': 'rejected',
        'http_status': status,
        'error': code or 'DEVICE_ERROR',
        'response': body if body is not None else detail,
    }
    if key is not None:
        result['idempotency_key'] = key
    return result


def record(address: str, action: str = 'status', channels: list[str] | None = None,
           recording_id: str | None = None, confirm: bool = False) -> dict:
    """Read recording state, read preflight state, or start/stop one recording.

    Only ``start`` and ``stop`` change the device and both require
    ``confirm=True``.  ``start`` requires explicit channels; ``stop`` requires
    the recording id returned by the device.  Each change sends one POST with
    an idempotency key.  If the response is lost the result is ``uncertain`` and
    carries that key: query the device, and only reuse the key for the same
    request.  Nothing is retried automatically.
    """
    if not isinstance(action, str) or action not in _RECORD_ACTIONS:
        raise ValueError('action must be status, check, start or stop')
    if type(confirm) is not bool:
        raise ValueError('confirm must be an explicit boolean')
    if recording_id is not None:
        _recording_id(recording_id)

    if action == 'status':
        if channels is not None:
            raise ValueError('status does not accept channels')
        if recording_id is not None:
            raise ValueError('status does not accept a recording_id')
        device = _device(address)
        try:
            recording = _mapping(device.recording(), 'recording')
        except RuntimeError as error:
            return _rejected('status', error)
        return {'ok': True, 'action': 'status', 'recording': recording}

    if action == 'check':
        if recording_id is not None:
            raise ValueError('check does not accept a recording_id')
        selected = _record_channels(channels, required=False)
        device = _device(address)
        try:
            check = _mapping(device.recording_check(selected), 'preflight')
        except RuntimeError as error:
            return _rejected('check', error)
        return {'ok': True, 'action': 'check', 'channels': selected, 'check': check}

    if confirm is not True:
        raise ValueError('start and stop require confirm=True')

    if action == 'start':
        if recording_id is not None:
            raise ValueError('start does not accept a recording_id')
        selected = _record_channels(channels, required=True)
    else:
        if channels is not None:
            raise ValueError('stop does not accept channels')
        if recording_id is None:
            raise ValueError('stop requires a recording_id')
        selected = None

    device = _device(address)
    key = str(uuid.uuid4())
    try:
        if action == 'start':
            response = device.start_recording(selected, key=key)
        else:
            response = device.stop_recording(recording_id, key=key)
    except RuntimeError as error:
        return _rejected(action, error, key)
    except (ValueError, OSError, http.client.HTTPException) as error:
        return {
            'ok': False,
            'action': action,
            'outcome': 'uncertain',
            'idempotency_key': key,
            'error': '%s: %s' % (type(error).__name__, error),
            **({'channels': selected} if selected is not None else {'recording_id': recording_id}),
        }

    if not isinstance(response, dict):
        return {
            'ok': False,
            'action': action,
            'outcome': 'uncertain',
            'idempotency_key': key,
            'error': 'Malformed device response',
            'response': None,
        }
    response_id = response.get('recording_id')
    if response.get('accepted') is not True or response.get('action') != action or (
            action == 'start'
            and (not isinstance(response_id, str) or not _RECORDING_ID.fullmatch(response_id))
    ) or (action == 'stop' and response_id != recording_id):
        return {
            'ok': False,
            'action': action,
            'outcome': 'uncertain',
            'idempotency_key': key,
            'error': 'Malformed device response',
            'response': response,
        }
    result = {
        'ok': True,
        'action': action,
        'outcome': 'accepted',
        'accepted': True,
        'idempotency_key': key,
        'response': response,
    }
    if action == 'start':
        result['channels'] = selected
        result['recording_id'] = response_id
    else:
        result['recording_id'] = recording_id
    return result
