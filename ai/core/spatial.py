"""Read-only spatial evidence and artifact indexing for RoboBaton Neo exports.

The module never opens a device, never reaches the network, never decodes an
image or video stream, and never optimizes or smooths a trajectory.  It reads
the files produced by the public recording exporter (or a single
``odometry.csv``) and reports what is actually present.  Null values, source
epochs and discontinuities are preserved instead of being filled in.

Public functions
----------------
``analyze(source, output)``
    Write ``spatial.json`` plus zero or more plan-view ``*trajectory.svg``
    files into a new output directory.  Returns the JSON-safe report.

``artifacts(inputs, output)``
    Write ``artifacts.json`` indexing explicitly supplied artifact files.
    Digests, sizes and structural header evidence are recorded; visual
    quality, codec playback and scene correctness are not claimed.

Timestamps are device monotonic values (``CLOCK_MONOTONIC_RAW``), represented
as separate integer ``sec``/``nanosec`` fields.  They are not UTC and values
from different source epochs are not compared.
"""
from __future__ import annotations

import csv
import hashlib
import html as html_lib
import json
import math
import os
import re
import struct
from collections import Counter
from pathlib import Path, PurePosixPath

from .camera import read_mono

__all__ = ['analyze', 'artifacts', 'SPATIAL_SCHEMA', 'ARTIFACTS_SCHEMA']

SPATIAL_SCHEMA = 'neo-spatial/1'
ARTIFACTS_SCHEMA = 'neo-artifacts/1'

MAX_ISSUE_SAMPLES = 50
MAX_BREAK_SAMPLES = 50
MAX_JSON_DOCUMENT = 16 * 1024 * 1024
MAX_HEADER_TEXT = 1024 * 1024
MAX_PREFIX = 64 * 1024

# These are preview heuristics, not VIO acceptance thresholds.  They prevent a
# plan view from drawing a straight line across an obviously broken sample run.
MAX_PLAUSIBLE_SPEED_MPS = 30.0
MIN_JUMP_DISTANCE_M = 0.5
MAX_TRAJECTORY_GAP_S = 5.0

_KNOWN_FILES = (
    'records.jsonl', 'imu.csv', 'odometry.csv', 'calibration.json',
    'mono.conf', 'manifest.json', 'result.json',
)
_RECORDING_CHANNELS = ('gray', 'color', 'imu', 'odometry')

_FRAME_NOTE = {
    'world': 'VIO local world: right-handed, Z up, arbitrary yaw fixed at initialization; not ENU/NED and not georeferenced.',
    'child': 'IMU origin and IMU sensor axes. pose.position is the world_from_imu translation of that origin.',
    'orientation': 'Unit quaternion world_from_imu (parent_from_child), named x/y/z/w. The SDK already reorders legacy wxyz.',
    'robot': 'No automatic IMU-to-robot FLU/FRD conversion and no mount compensation are applied.',
    'timestamps': 'Device monotonic timestamps; no UTC/Unix conversion and no comparison across source epochs.',
}

_SCOPE = (
    'Read-only evidence from exported files. Structural/metadata checks only: no VIO optimization, '
    'loop closure, interpolation, image/video decode, metric-accuracy proof or georeferencing.'
)

_ARTIFACT_SCOPE = (
    'Indexes explicitly supplied artifact files and records SHA-256, size and structural header evidence. '
    'Passing checks do not prove visual quality, geometry accuracy, animation correctness, codec playback or runtime behaviour.'
)


# ---------------------------------------------------------------------------
# Small shared helpers


def _tool() -> dict:
    version = None
    try:
        version = (Path(__file__).resolve().parents[1] / 'VERSION').read_text(encoding='utf8').strip()
    except OSError:
        pass
    return {'name': 'RoboBaton Neo AI Toolkit', 'version': version or None}


def _fresh_directory(output: str) -> Path:
    if not isinstance(output, str) or not output:
        raise ValueError('output must be a non-empty path string')
    target = Path(output)
    if target.exists():
        raise FileExistsError('Output already exists: ' + target.name)
    target.mkdir(parents=True, exist_ok=False)
    return target


def _write_json(path: Path, value: dict) -> None:
    with path.open('x', encoding='utf8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            block = stream.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _reject_nonfinite(value):
    raise ValueError('non-finite JSON number: ' + value)


def _load_json(path: Path):
    try:
        text = path.read_text(encoding='utf8')
        return json.loads(text, parse_constant=_reject_nonfinite), None
    except (OSError, UnicodeError, ValueError) as error:
        return None, type(error).__name__


def _data_header(data) -> dict:
    if not isinstance(data, dict):
        return {}
    header = data.get('header')
    return header if isinstance(header, dict) else {}


def _int_token(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r'[0-9]+', value):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _number(value):
    if type(value) is int or type(value) is float:
        try:
            number = float(value)
        except (OverflowError, ValueError):
            return None
        if math.isfinite(number):
            return number
    return None


def _epoch_label(value):
    if isinstance(value, str) and value:
        return value
    if type(value) is int:
        return str(value)
    return None


def _normalise_seq(value):
    if value is None:
        return None, 'null'
    number = _int_token(value)
    if number is None or number < 0 or number > 2 ** 64 - 1:
        return None, 'invalid'
    return str(number), 'valid'


def _normalise_stamp(value):
    if value is None:
        return None, 'null'
    if not isinstance(value, dict):
        return None, 'invalid'
    sec = _int_token(value.get('sec'))
    nanosec = _int_token(value.get('nanosec'))
    if sec is None or nanosec is None or sec < 0 or not 0 <= nanosec < 1_000_000_000:
        return None, 'invalid'
    if sec * 1_000_000_000 + nanosec > 2 ** 63 - 1:
        return None, 'invalid'
    return {'sec': sec, 'nanosec': nanosec}, 'valid'


def _csv_stamp(row: dict):
    sec = row.get('stamp_sec')
    nanosec = row.get('stamp_nanosec')
    if (sec is None or str(sec).strip() == '') and (nanosec is None or str(nanosec).strip() == ''):
        return None
    return {'sec': sec, 'nanosec': nanosec}


def _make_row(*, source_epoch, header, data, line, stream_epoch=None, subscription_index=None,
              segment=None, csv_seq=None, csv_stamp=None):
    header = header if isinstance(header, dict) else {}
    seq_raw = header['seq'] if 'seq' in header else csv_seq
    seq, seq_status = _normalise_seq(seq_raw)
    if 'stamp' in header:
        stamp_raw = header['stamp']
    elif csv_stamp is not None:
        stamp_raw = csv_stamp
    else:
        stamp_raw = None
    stamp, stamp_status = _normalise_stamp(stamp_raw)
    return {
        'line': line,
        'source_epoch': _epoch_label(source_epoch),
        'stream_epoch': _epoch_label(stream_epoch),
        'subscription_index': _epoch_label(subscription_index),
        'seq': seq,
        'seq_value': int(seq) if seq is not None else None,
        'seq_status': seq_status,
        'stamp': stamp,
        'stamp_ns': stamp['sec'] * 1_000_000_000 + stamp['nanosec'] if stamp else None,
        'stamp_status': stamp_status,
        'recording_segment': segment if isinstance(segment, str) else None,
        'data': data if isinstance(data, dict) else {},
    }


def _safe_child(root: Path, value, line: int) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError(f'Invalid payload path at line {line}')
    relative = PurePosixPath(value)
    if relative.is_absolute() or '..' in relative.parts or '\\' in value or ':' in value:
        raise ValueError(f'Unsafe payload path at line {line}')
    target = root.joinpath(*relative.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'Payload outside recording at line {line}')
    return target


def _file_ref(path: Path, *, digest: bool = False) -> dict:
    present = path.is_file() and not path.is_symlink()
    item = {'file': path.name, 'present': present, 'size_bytes': None}
    if present:
        item['size_bytes'] = path.stat().st_size
        if digest:
            item['sha256'] = _sha256(path)
    return item


def _filesystem_stats(directory: Path) -> dict:
    formats = Counter()
    files = 0
    size = 0
    directory_present = directory.is_dir()
    if directory_present:
        for path in sorted(directory.iterdir()):
            if path.is_file() and not path.is_symlink():
                files += 1
                size += path.stat().st_size
                suffix = path.suffix.lower() or '<none>'
                formats[suffix.lstrip('.') or '<none>'] += 1
    return {
        'directory': directory_present,
        'files': files,
        'bytes': size,
        'formats': {key: formats[key] for key in sorted(formats)},
    }


def _check(name: str, passed: bool, detail: str | None = None) -> dict:
    item = {'name': name, 'passed': bool(passed)}
    if detail is not None:
        item['detail'] = detail
    return item


# ---------------------------------------------------------------------------
# Timestamp and continuity diagnostics


class _TimeStats:
    """Streaming per-channel time/sequence diagnostics; no sample buffering."""

    def __init__(self):
        self.rows = 0
        self.valid_stamps = 0
        self.null_stamps = 0
        self.invalid_stamps = 0
        self.missing_sequences = 0
        self.invalid_sequences = 0
        self.sequence_gaps = 0
        self.timestamp_regressions = 0
        self.duplicate_timestamps = 0
        self.epoch_changes = 0
        self.issue_counts = Counter()
        self.issues = []
        self.epochs = {}
        self.epoch_order = []
        self._previous_epoch = object()

    def _issue(self, kind: str, row: dict, **detail) -> None:
        self.issue_counts[kind] += 1
        if len(self.issues) < MAX_ISSUE_SAMPLES:
            item = {'type': kind, 'line': row['line'],
                    **{key: row[key] for key in ('source_epoch', 'stream_epoch', 'subscription_index')}}
            item.update(detail)
            self.issues.append(item)

    def _epoch(self, label):
        state = self.epochs.get(label)
        if state is None:
            state = {
                'rows': 0, 'valid_stamps': 0, 'null_stamps': 0, 'invalid_stamps': 0,
                'first_line': None, 'last_line': None,
                'min_ns': None, 'max_ns': None, 'min_stamp': None, 'max_stamp': None,
                'previous_ns': None, 'previous_seq': None,
                'gap_count': 0, 'gap_sum_ns': 0, 'max_gap_ns': None,
                'sequence_gaps': 0, 'timestamp_regressions': 0, 'duplicate_timestamps': 0,
                'missing_sequences': 0, 'invalid_sequences': 0,
            }
            self.epochs[label] = state
            self.epoch_order.append(label)
        return state

    def add(self, row: dict) -> None:
        label = tuple(row[key] for key in ('source_epoch', 'stream_epoch', 'subscription_index'))
        state = self._epoch(label)
        if self.rows == 0:
            self._previous_epoch = label
        elif label != self._previous_epoch:
            self.epoch_changes += 1
            self._previous_epoch = label
        self.rows += 1
        state['rows'] += 1
        state['last_line'] = row['line']
        if state['first_line'] is None:
            state['first_line'] = row['line']

        seq_status = row['seq_status']
        if seq_status == 'null':
            self.missing_sequences += 1
            state['missing_sequences'] += 1
            self._issue('missing_sequence', row)
        elif seq_status == 'invalid':
            self.invalid_sequences += 1
            state['invalid_sequences'] += 1
            self._issue('invalid_sequence', row)
        else:
            number = row['seq_value']
            previous = state['previous_seq']
            if previous is not None and number != previous + 1:
                self.sequence_gaps += 1
                state['sequence_gaps'] += 1
                self._issue('sequence_gap_or_reset', row, previous=str(previous), current=str(number))
            state['previous_seq'] = number

        stamp_status = row['stamp_status']
        if stamp_status == 'null':
            self.null_stamps += 1
            state['null_stamps'] += 1
            self._issue('missing_timestamp', row)
            return
        if stamp_status == 'invalid':
            self.invalid_stamps += 1
            state['invalid_stamps'] += 1
            self._issue('invalid_timestamp', row)
            return

        nanosec = row['stamp_ns']
        self.valid_stamps += 1
        state['valid_stamps'] += 1
        if state['min_ns'] is None or nanosec < state['min_ns']:
            state['min_ns'] = nanosec
            state['min_stamp'] = row['stamp']
        if state['max_ns'] is None or nanosec > state['max_ns']:
            state['max_ns'] = nanosec
            state['max_stamp'] = row['stamp']
        if state['previous_ns'] is not None:
            previous = state['previous_ns']
            if nanosec < previous:
                self.timestamp_regressions += 1
                state['timestamp_regressions'] += 1
                self._issue('timestamp_regression', row, previous_ns=str(previous), current_ns=str(nanosec))
            elif nanosec == previous:
                self.duplicate_timestamps += 1
                state['duplicate_timestamps'] += 1
                self._issue('duplicate_timestamp', row, ns=str(nanosec))
            else:
                gap = nanosec - previous
                state['gap_count'] += 1
                state['gap_sum_ns'] += gap
                if state['max_gap_ns'] is None or gap > state['max_gap_ns']:
                    state['max_gap_ns'] = gap
        state['previous_ns'] = nanosec

    def report(self) -> dict:
        epochs = []
        for label in self.epoch_order:
            state = self.epochs[label]
            duration = None
            mean_period = None
            max_gap = None
            if state['min_ns'] is not None and state['max_ns'] is not None:
                duration = (state['max_ns'] - state['min_ns']) / 1_000_000_000
            if state['gap_count']:
                mean_period = state['gap_sum_ns'] / state['gap_count'] / 1_000_000_000
            if state['max_gap_ns'] is not None:
                max_gap = state['max_gap_ns'] / 1_000_000_000
            epochs.append({
                'source_epoch': label[0],
                'stream_epoch': label[1],
                'subscription_index': label[2],
                'rows': state['rows'],
                'valid_stamps': state['valid_stamps'],
                'null_stamps': state['null_stamps'],
                'invalid_stamps': state['invalid_stamps'],
                'start': state['min_stamp'],
                'end': state['max_stamp'],
                'duration_s': duration,
                'mean_period_s': mean_period,
                'max_gap_s': max_gap,
                'first_line': state['first_line'],
                'last_line': state['last_line'],
                'missing_sequences': state['missing_sequences'],
                'invalid_sequences': state['invalid_sequences'],
                'sequence_gaps': state['sequence_gaps'],
                'timestamp_regressions': state['timestamp_regressions'],
                'duplicate_timestamps': state['duplicate_timestamps'],
            })
        counts = {key: self.issue_counts[key] for key in sorted(self.issue_counts)}
        issue_total = sum(counts.values())
        return {
            'timestamps': {
                'rows': self.rows,
                'valid_stamps': self.valid_stamps,
                'null_stamps': self.null_stamps,
                'invalid_stamps': self.invalid_stamps,
                'missing_sequences': self.missing_sequences,
                'invalid_sequences': self.invalid_sequences,
                'sequence_gaps': self.sequence_gaps,
                'timestamp_regressions': self.timestamp_regressions,
                'duplicate_timestamps': self.duplicate_timestamps,
                'epoch_changes': self.epoch_changes,
                'source_epochs': epochs,
                'note': 'Ranges are per source/stream/subscription identity; domains are not cross-compared. Missing stream fields in standalone CSV remain unknown. Nulls and regressions are retained.',
            },
            'continuity': {
                'issue_counts': counts,
                'issues': self.issues,
                'issue_total': issue_total,
                'issues_truncated': issue_total > len(self.issues),
            },
        }


# ---------------------------------------------------------------------------
# Recording discovery and source parsing


def _is_recording_directory(path: Path) -> bool:
    if not path.is_dir():
        return False
    if any((path / name).is_file() for name in _KNOWN_FILES):
        return True
    return (path / 'gray').is_dir() or (path / 'color').is_dir()


def _discover(source: Path):
    if source.is_file():
        if source.name == 'odometry.csv':
            return [('odometry', source.parent, source)]
        if source.name == 'records.jsonl':
            return [(source.parent.name or 'recording', source.parent, None)]
        raise ValueError('Expected an export root, a recording-NNN directory, odometry.csv or records.jsonl')
    if _is_recording_directory(source):
        return [(source.name or 'recording', source, None)]
    children = sorted(
        path for path in source.iterdir()
        if path.is_dir() and re.fullmatch(r'recording-[0-9]+', path.name) and not path.is_symlink()
        and path.resolve().is_relative_to(source.resolve())
    )
    if not children:
        raise ValueError('No recording-NNN directories or recording files found in source')
    return [(path.name, path, None) for path in children]


def _parse_data_json(raw, filename: str, line: int) -> dict:
    if not isinstance(raw, str) or not raw:
        raise ValueError(f'{filename} line {line}: empty data_json')
    try:
        value = json.loads(raw, parse_constant=_reject_nonfinite)
    except ValueError as error:
        raise ValueError(f'{filename} line {line}: invalid data_json ({error})') from error
    if not isinstance(value, dict):
        raise ValueError(f'{filename} line {line}: data_json must be an object')
    return value


def _scan_csv(path: Path, stats: _TimeStats, *, collect: bool) -> tuple[list[dict], int]:
    rows = []
    invalid_vectors = 0
    try:
        with path.open('r', encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames or 'data_json' not in reader.fieldnames:
                raise ValueError(f'{path.name} has no data_json column')
            for raw in reader:
                line = reader.line_num
                data = _parse_data_json(raw.get('data_json'), path.name, line)
                row = _make_row(
                    source_epoch=raw.get('source_epoch'),
                    stream_epoch=raw.get('stream_epoch'),
                    subscription_index=raw.get('subscription_index'),
                    header=_data_header(data),
                    data=data,
                    line=line,
                    segment=raw.get('segment'),
                    csv_seq=raw.get('seq'),
                    csv_stamp=_csv_stamp(raw),
                )
                stats.add(row)
                if collect:
                    rows.append(row)
                elif not _imu_vectors_valid(data):
                    invalid_vectors += 1
    except csv.Error as error:
        raise ValueError(f'{path.name}: invalid CSV ({error})') from error
    return rows, invalid_vectors


def _scan_records(path: Path, *, image_stats: dict, odometry_stats: _TimeStats | None = None,
                  imu_stats: _TimeStats | None = None, collect_odometry: bool = False):
    counts = Counter()
    image_payloads = {
        'gray': {'referenced': 0, 'present': 0, 'missing': 0, 'bytes': 0, 'random_access': 0, 'not_random_access': 0},
        'color': {'referenced': 0, 'present': 0, 'missing': 0, 'bytes': 0, 'random_access': 0, 'not_random_access': 0},
    }
    streams = {'gray': {}, 'color': {}}
    odometry_rows = []
    invalid_imu = 0
    with path.open('r', encoding='utf8') as stream:
        for line, text in enumerate(stream, 1):
            if not text.strip():
                continue
            try:
                record = json.loads(text, parse_constant=_reject_nonfinite)
            except ValueError as error:
                raise ValueError(f'records.jsonl line {line}: invalid JSON ({error})') from error
            if not isinstance(record, dict):
                raise ValueError(f'records.jsonl line {line}: record must be an object')
            if record.get('type') != 'data':
                continue
            channel = record.get('channel')
            counts[channel if isinstance(channel, str) else '<unknown>'] += 1
            metadata = record.get('metadata') if isinstance(record.get('metadata'), dict) else {}
            data = metadata.get('data')
            if channel not in image_stats and not (channel == 'odometry' and odometry_stats is not None
                                                   or channel == 'imu' and imu_stats is not None):
                continue
            row = _make_row(
                source_epoch=metadata.get('source_epoch'),
                stream_epoch=metadata.get('stream_epoch'),
                subscription_index=metadata.get('subscription_index'),
                header=_data_header(data),
                data=data,
                line=line,
                segment=record.get('segment'),
            )
            if channel in image_stats:
                image_stats[channel].add(row)
                payload = image_payloads[channel]
                payload_file = record.get('payload_file')
                if payload_file is not None:
                    payload['referenced'] += 1
                    target = _safe_child(path.parent, payload_file, line)
                    if target.is_file() and not target.is_symlink():
                        payload['present'] += 1
                        payload['bytes'] += target.stat().st_size
                    else:
                        payload['missing'] += 1
                if isinstance(data, dict):
                    if data.get('random_access') is True:
                        payload['random_access'] += 1
                    elif data.get('random_access') is False:
                        payload['not_random_access'] += 1
                stream_file = record.get('stream_file')
                if isinstance(stream_file, str) and stream_file:
                    item = streams[channel].setdefault(stream_file, {
                        'file': stream_file, 'access_units': 0, 'declared_bytes': 0,
                    })
                    item['access_units'] += 1
                    declared = record.get('stream_bytes')
                    if type(declared) is int and declared >= 0:
                        item['declared_bytes'] += declared
            elif channel == 'odometry':
                if odometry_stats is not None:
                    odometry_stats.add(row)
                if collect_odometry:
                    odometry_rows.append(row)
            elif channel == 'imu':
                if imu_stats is not None:
                    imu_stats.add(row)
                if not _imu_vectors_valid(data):
                    invalid_imu += 1
    for channel, entries in streams.items():
        for relative, item in entries.items():
            target = _safe_child(path.parent, relative, 0)
            item['present'] = target.is_file() and not target.is_symlink()
            item['size_bytes'] = target.stat().st_size if item['present'] else None
    return {
        'counts': dict(counts),
        'image_payloads': image_payloads,
        'streams': streams,
        'odometry_rows': odometry_rows,
        'invalid_imu': invalid_imu,
    }


def _vector3(value):
    if not isinstance(value, dict):
        return None
    x, y, z = _number(value.get('x')), _number(value.get('y')), _number(value.get('z'))
    if x is None or y is None or z is None:
        return None
    return {'x': x, 'y': y, 'z': z}


def _quaternion(value):
    if not isinstance(value, dict):
        return None
    x, y, z, w = (_number(value.get(key)) for key in ('x', 'y', 'z', 'w'))
    if x is None or y is None or z is None or w is None:
        return None
    return {'x': x, 'y': y, 'z': z, 'w': w}


def _exact_keys(value, keys) -> bool:
    return isinstance(value, dict) and set(value) == set(keys)


def _quaternion_unit(value) -> bool:
    return abs(math.hypot(value['x'], value['y'], value['z'], value['w']) - 1.0) <= 1e-5


def _imu_vectors_valid(data) -> bool:
    if not isinstance(data, dict) or not _exact_keys(data.get('header'), ('seq', 'stamp')):
        return False
    for key in ('linear_acceleration', 'angular_velocity'):
        vector = data.get(key)
        if not _exact_keys(vector, ('x', 'y', 'z')):
            return False
        if any(_number(vector[axis]) is None for axis in ('x', 'y', 'z')):
            return False
    return True


# ---------------------------------------------------------------------------
# Trajectory evidence and SVG preview


def _pose_evidence(data) -> tuple[dict, dict, list[str]]:
    position = None
    orientation = None
    reasons = []
    extras = {}
    if isinstance(data, dict):
        extras = {
            'confidence': _number(data.get('confidence')),
            'trip_distance_m': _number(data.get('trip_distance_m')),
        }
        if extras['confidence'] is not None and not 0 <= extras['confidence'] <= 1:
            extras['confidence'] = None
        if extras['trip_distance_m'] is not None and extras['trip_distance_m'] < 0:
            extras['trip_distance_m'] = None
    if not isinstance(data, dict):
        return {'position': None, 'orientation': None}, extras, ['invalid_data']
    pose = data.get('pose')
    if pose is None:
        return {'position': None, 'orientation': None}, extras, ['null_pose']
    if not isinstance(pose, dict):
        return {'position': None, 'orientation': None}, extras, ['invalid_pose']
    raw_position = pose.get('position')
    raw_orientation = pose.get('orientation')
    position = _vector3(raw_position)
    orientation = _quaternion(raw_orientation)
    if position is None:
        reasons.append('position_missing_or_invalid')
    elif not _exact_keys(raw_position, ('x', 'y', 'z')):
        reasons.append('position_extra_fields')
    if orientation is None:
        reasons.append('orientation_missing_or_invalid')
    elif not _exact_keys(raw_orientation, ('x', 'y', 'z', 'w')):
        reasons.append('orientation_extra_fields')
    elif not _quaternion_unit(orientation):
        reasons.append('orientation_not_unit')
    return {'position': position, 'orientation': orientation}, extras, reasons


def _yaw_deg(orientation):
    if orientation is None:
        return None
    x, y, z, w = orientation['x'], orientation['y'], orientation['z'], orientation['w']
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return math.degrees(yaw)


def _distance3(a, b) -> float:
    return math.sqrt((b['x'] - a['x']) ** 2 + (b['y'] - a['y']) ** 2 + (b['z'] - a['z']) ** 2)


def _distance2(a, b) -> float:
    return math.hypot(b['x'] - a['x'], b['y'] - a['y'])


def _pose_ns(pose: dict) -> int:
    return pose['stamp']['sec'] * 1_000_000_000 + pose['stamp']['nanosec']


def _pose_seq(pose: dict):
    return int(pose['seq']) if pose['seq'] is not None else None


def _step_break(previous: dict, current: dict):
    for key in ('source_epoch', 'stream_epoch', 'subscription_index'):
        if current[key] != previous[key]:
            return key + '_change', {'previous': previous[key], 'current': current[key]}
    previous_ns, current_ns = _pose_ns(previous), _pose_ns(current)
    if current_ns <= previous_ns:
        return 'timestamp_non_increasing', {
            'previous_ns': previous_ns, 'current_ns': current_ns,
        }
    previous_seq, current_seq = _pose_seq(previous), _pose_seq(current)
    if (current_seq is not None and previous_seq is not None
            and current_seq != previous_seq + 1):
        return 'sequence_discontinuity', {
            'previous': previous['seq'], 'current': current['seq'],
        }
    dt = (current_ns - previous_ns) / 1_000_000_000
    distance = _distance3(previous['position'], current['position'])
    if dt > MAX_TRAJECTORY_GAP_S:
        return 'time_gap', {'gap_s': dt, 'distance_m': distance}
    speed = distance / dt
    if distance >= MIN_JUMP_DISTANCE_M and speed > MAX_PLAUSIBLE_SPEED_MPS:
        return 'implausible_step', {
            'distance_m': distance, 'dt_s': dt, 'implied_speed_mps': speed,
        }
    return None, {}


def _segment_summary(index: int, rows: list[dict]) -> dict:
    first, last = rows[0], rows[-1]
    length = 0.0
    plan_length = 0.0
    for previous, current in zip(rows, rows[1:]):
        length += _distance3(previous['position'], current['position'])
        plan_length += _distance2(previous['position'], current['position'])
    zs = [row['position']['z'] for row in rows]
    duration = (_pose_ns(last) - _pose_ns(first)) / 1_000_000_000
    return {
        'index': index,
        'source_epoch': first['source_epoch'],
        'stream_epoch': first['stream_epoch'],
        'subscription_index': first['subscription_index'],
        'points': len(rows),
        'start_line': first['line'],
        'end_line': last['line'],
        'start_stamp': first['stamp'],
        'end_stamp': last['stamp'],
        'duration_s': duration,
        'length_m': length,
        'plan_length_m': plan_length,
        'net_displacement_m': _distance3(first['position'], last['position']),
        'height_range_m': max(zs) - min(zs),
        'start_yaw_deg': _yaw_deg(first['orientation']),
        'end_yaw_deg': _yaw_deg(last['orientation']),
    }


def _trajectory(rows: list[dict], preview_name: str, recording_name: str):
    poses = []
    for row in rows:
        pose, extras, reasons = _pose_evidence(row['data'])
        stamp = row['stamp'] if row['stamp_status'] == 'valid' else None
        if row['stamp_status'] == 'null':
            reasons.append('null_stamp')
        elif row['stamp_status'] == 'invalid':
            reasons.append('invalid_stamp')
        valid = not reasons
        pose_bad = any(reason in (
            'invalid_data', 'invalid_pose', 'position_missing_or_invalid',
            'position_extra_fields', 'orientation_missing_or_invalid',
            'orientation_extra_fields', 'orientation_not_unit',
        ) for reason in reasons)
        if 'null_pose' in reasons:
            status = 'null_pose'
        elif pose_bad:
            status = 'invalid_pose'
        elif 'null_stamp' in reasons:
            status = 'null_stamp'
        elif 'invalid_stamp' in reasons:
            status = 'invalid_stamp'
        else:
            status = 'valid'
        poses.append({
            'segment_file': row['recording_segment'],
            'line': row['line'],
            'source_epoch': row['source_epoch'],
            'stream_epoch': row['stream_epoch'],
            'subscription_index': row['subscription_index'],
            'seq': row['seq'],
            'stamp': stamp,
            'position': pose['position'],
            'orientation': pose['orientation'],
            'confidence': extras.get('confidence'),
            'trip_distance_m': extras.get('trip_distance_m'),
            'yaw_deg': _yaw_deg(pose['orientation']) if valid else None,
            'valid': valid,
            'status': status,
            'reasons': reasons,
            'segment': None,
        })

    segments = []
    breaks = []
    break_counts = Counter()
    current = None

    def close_current():
        nonlocal current
        if current is not None:
            segments.append(_segment_summary(len(segments) + 1, current['rows']))
            current = None

    def record_break(kind, pose, detail):
        break_counts[kind] += 1
        if len(breaks) < MAX_BREAK_SAMPLES:
            item = {
                'type': kind,
                'line': pose['line'],
                'source_epoch': pose['source_epoch'],
            }
            item.update(detail)
            breaks.append(item)

    for pose in poses:
        if not pose['valid']:
            if current is not None:
                record_break(pose['status'], pose, {'reasons': pose['reasons']})
                close_current()
            continue
        if current is None:
            current = {'rows': [pose]}
            pose['segment'] = len(segments) + 1
            continue
        previous = current['rows'][-1]
        reason, detail = _step_break(previous, pose)
        if reason:
            record_break(reason, pose, detail)
            close_current()
            current = {'rows': [pose]}
            pose['segment'] = len(segments) + 1
        else:
            pose['segment'] = current['rows'][0]['segment']
            current['rows'].append(pose)
    close_current()

    valid_count = sum(1 for pose in poses if pose['valid'])
    available = valid_count > 0
    if not rows:
        reason = 'no_odometry_rows'
    elif not valid_count:
        reason = 'no_valid_pose_rows'
    else:
        reason = None
    svg = _trajectory_svg(recording_name, poses, segments) if available else None
    trajectory = {
        'available': available,
        'reason': reason,
        'pose_rows': len(poses),
        'valid_pose_rows': valid_count,
        'segments': segments,
        'poses': poses,
        'frame': dict(_FRAME_NOTE),
        'split_policy': {
            'max_plausible_speed_mps': MAX_PLAUSIBLE_SPEED_MPS,
            'min_jump_distance_m': MIN_JUMP_DISTANCE_M,
            'max_time_gap_s': MAX_TRAJECTORY_GAP_S,
            'splits': ['source_epoch_change', 'stream_epoch_change', 'subscription_index_change',
                       'timestamp_non_increasing', 'sequence_discontinuity',
                       'time_gap', 'implausible_step', 'null_pose', 'null_stamp', 'invalid_pose', 'invalid_stamp'],
            'note': 'Break heuristics only; no pose is interpolated or replaced.',
        },
        'continuity': {
            'break_counts': {key: break_counts[key] for key in sorted(break_counts)},
            'breaks': breaks,
            'breaks_truncated': sum(break_counts.values()) > len(breaks),
        },
        'preview': {
            'file': preview_name,
            'kind': 'svg_plan_view',
            'shows': 'x-y plan of valid world_from_imu translations; heading ticks use yaw only',
        } if svg is not None else None,
        'note': 'Recorded pose evidence only. This tool does not optimize VIO or establish metric accuracy.',
    }
    return trajectory, svg


def _nice_length(value: float) -> float:
    if value <= 0:
        return 0.0
    exponent = math.floor(math.log10(value))
    base = 10.0 ** exponent
    for multiplier in (5.0, 2.0, 1.0):
        candidate = multiplier * base
        if candidate <= value:
            return candidate
    return base


def _trajectory_svg(name: str, poses: list[dict], segments: list[dict]):
    valid = [pose for pose in poses if pose['valid']]
    if not valid:
        return None
    xs = [pose['position']['x'] for pose in valid]
    ys = [pose['position']['y'] for pose in valid]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    span_x, span_y = max_x - min_x, max_y - min_y
    width, height = 960, 640
    left, right, top, bottom = 48, 310, 64, 112
    plot_w, plot_h = width - left - right, height - top - bottom
    centre_x, centre_y = (min_x + max_x) / 2, (min_y + max_y) / 2
    scale = None
    # A stationary device still emits tiny non-zero translations. Do not enlarge
    # sub-millimetre noise into an apparent walk. Keep all coordinates in JSON.
    if max(span_x, span_y) >= 0.001:
        pad = max(span_x, span_y) * 0.08
        padded_x = span_x + 2 * pad if span_x > 1e-12 else max(span_y * 0.16, 0.02)
        padded_y = span_y + 2 * pad if span_y > 1e-12 else max(span_x * 0.16, 0.02)
        scale = min(plot_w / padded_x, plot_h / padded_y)

    def point(position):
        if scale is None:
            return left + plot_w / 2, top + plot_h / 2
        return (
            left + plot_w / 2 + (position['x'] - centre_x) * scale,
            top + plot_h / 2 - (position['y'] - centre_y) * scale,
        )

    colours = ['#2f6fed', '#d97706', '#0f9d58', '#c026d3', '#0891b2', '#dc2626', '#4d7c0f', '#7c3aed']
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img">',
        f'<title>{html_lib.escape(name)} trajectory plan</title>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#172033} .muted{fill:#5b6577}</style>',
        f'<text x="{left}" y="30" font-size="20" font-weight="600">{html_lib.escape(name)} - trajectory plan</text>',
        f'<text x="{left}" y="50" font-size="12" class="muted">'
        f'{len(valid)} valid pose rows | {len(segments)} segments | x-y plan of world_from_imu</text>',
        f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" fill="#fbfcfe" stroke="#cbd5e1"/>',
    ]

    if scale is None:
        parts.append(f'<text x="{left + 12}" y="{top + 24}" font-size="13" class="muted">'
                     'X-Y extent &lt; 1 mm. Shown as a single location; raw samples are in spatial.json.</text>')
        parts.append(f'<circle cx="{left + plot_w / 2}" cy="{top + plot_h / 2}" r="6" fill="{colours[0]}"/>')
    else:
        # Light grid, intentionally unlabeled; the scale bar carries the extent.
        for step in range(1, 4):
            x = left + plot_w * step / 4
            y = top + plot_h * step / 4
            parts.append(f'<line x1="{x:.2f}" y1="{top}" x2="{x:.2f}" y2="{top + plot_h}" stroke="#eef2f7"/>')
            parts.append(f'<line x1="{left}" y1="{y:.2f}" x2="{left + plot_w}" y2="{y:.2f}" stroke="#eef2f7"/>')
        length = _nice_length(max(span_x, span_y) / 4)
        if length > 0:
            pixels = length * scale
            x0, y0 = left + 16, height - 80
            parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0 + pixels:.2f}" y2="{y0}" stroke="#172033" stroke-width="2"/>')
            parts.append(f'<text x="{x0}" y="{y0 - 8}" font-size="12">{length:g} m</text>')

    grouped = {}
    if scale is not None:
        for pose in valid:
            grouped.setdefault(pose['segment'], []).append(pose)
    for segment in segments:
        members = grouped.get(segment['index'], [])
        if not members:
            continue
        colour = colours[(segment['index'] - 1) % len(colours)]
        coordinates = [point(pose['position']) for pose in members]
        if len(coordinates) > 1:
            path = ' '.join(f'{x:.2f},{y:.2f}' for x, y in coordinates)
            parts.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2.4" '
                         'stroke-linejoin="round" stroke-linecap="round"/>')
        first_x, first_y = coordinates[0]
        last_x, last_y = coordinates[-1]
        parts.append(f'<circle cx="{first_x:.2f}" cy="{first_y:.2f}" r="4" fill="{colour}"/>')
        parts.append(f'<rect x="{last_x - 4:.2f}" y="{last_y - 4:.2f}" width="8" height="8" fill="#ffffff" '
                     f'stroke="{colour}" stroke-width="2"/>')
        if len(members) > 1:
            stride = max(1, len(members) // 12)
            for pose in members[::stride]:
                if pose['yaw_deg'] is None:
                    continue
                x, y = point(pose['position'])
                angle = math.radians(pose['yaw_deg'])
                dx, dy = math.cos(angle), -math.sin(angle)
                parts.append(f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{x + dx * 7:.2f}" y2="{y + dy * 7:.2f}" '
                             f'stroke="{colour}" stroke-width="1.4" opacity="0.8"/>')

    legend_x = width - right + 18
    legend_y = 84
    parts.append(f'<text x="{legend_x}" y="{legend_y}" font-size="13" font-weight="600">Segments</text>')
    for index, segment in enumerate(segments[:12]):
        colour = colours[(segment['index'] - 1) % len(colours)]
        y = legend_y + 22 + index * 20
        label = f"S{segment['index']} | {segment['points']} pts | {segment['length_m']:.2f} m"
        if segment['source_epoch'] is not None:
            label += f" | epoch {segment['source_epoch']}"
        parts.append(f'<line x1="{legend_x}" y1="{y - 4}" x2="{legend_x + 18}" y2="{y - 4}" stroke="{colour}" stroke-width="3"/>')
        parts.append(f'<text x="{legend_x + 26}" y="{y}" font-size="11" class="muted">{html_lib.escape(label)}</text>')
    if len(segments) > 12:
        parts.append(f'<text x="{legend_x + 26}" y="{legend_y + 22 + 12 * 20}" font-size="11" class="muted">'
                     f'+{len(segments) - 12} more; see spatial.json</text>')

    parts.append(f'<text x="{left}" y="{height - 54}" font-size="11" class="muted">'
                 'Plan view only. VIO local world x-y; positions are world_from_imu translations at the IMU origin.</text>')
    parts.append(f'<text x="{left}" y="{height - 36}" font-size="11" class="muted">'
                 'Local yaw reference, not ENU/NED or robot FLU. No optimization, interpolation or metric-accuracy claim.</text>')
    parts.append('</svg>')
    return '\n'.join(parts) + '\n'


# ---------------------------------------------------------------------------
# Camera / recording evidence


def _calibration_checks(data) -> tuple[str, list[dict]]:
    checks = []
    if not isinstance(data, dict):
        return 'invalid', [_check('object', False, 'expected a JSON object')]
    required = {'camera', 'T_cam_imu', 'camera_imu_time_offset_s', 'imu'}
    checks.append(_check('required_fields', required <= set(data),
                         'missing: ' + ', '.join(sorted(required - set(data))) if required - set(data) else None))
    source = data.get('source')
    checks.append(_check('source', source in (None, 'default', 'saved'), str(source)))
    camera = data.get('camera')
    camera_ok = isinstance(camera, dict) and camera.get('model') == 'ds' \
        and type(camera.get('width')) is int and camera.get('width') == 544 \
        and type(camera.get('height')) is int and camera.get('height') == 640
    checks.append(_check('camera_model', camera_ok, 'expects DS 544x640'))
    intrinsics = camera.get('intrinsics') if isinstance(camera, dict) else None
    keys = ('fx', 'fy', 'cx', 'cy', 'xi', 'alpha')
    intrinsics_ok = isinstance(intrinsics, dict) and set(intrinsics) == set(keys) \
        and all(_number(intrinsics[key]) is not None for key in keys) \
        and intrinsics['fx'] > 0 and intrinsics['fy'] > 0 and 0 < intrinsics['alpha'] < 1
    checks.append(_check('intrinsics', intrinsics_ok, 'fx/fy>0, 0<alpha<1'))
    offset = _number(data.get('camera_imu_time_offset_s'))
    checks.append(_check('camera_imu_time_offset_s', offset is not None and abs(offset) <= 0.1, '+/-0.1 s'))
    transform = data.get('T_cam_imu')
    transform_ok = isinstance(transform, list) and len(transform) == 4 \
        and all(isinstance(row, list) and len(row) == 4
                and all(_number(value) is not None for value in row) for row in transform)
    if transform_ok:
        rotation = [[transform[row][column] for column in range(3)] for row in range(3)]
        orthonormal = all(
            abs(sum(rotation[k][i] * rotation[k][j] for k in range(3)) - (1.0 if i == j else 0.0)) <= 1e-5
            for i in range(3) for j in range(3)
        )
        determinant = (
            rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
            - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
            + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
        )
        last_row = all(abs(transform[3][i] - (1.0 if i == 3 else 0.0)) <= 1e-9 for i in range(4))
        transform_ok = orthonormal and abs(determinant - 1) <= 1e-5 and last_row
    checks.append(_check('T_cam_imu', transform_ok, 'finite 4x4, orthonormal det=+1, last row 0,0,0,1'))
    imu = data.get('imu')
    noise = ('gyroscope_noise_density', 'gyroscope_random_walk',
             'accelerometer_noise_density', 'accelerometer_random_walk')
    imu_ok = isinstance(imu, dict) and imu.get('sample_rate_hz') == 200 \
        and all(_number(imu.get(key)) is not None and imu[key] > 0 for key in noise)
    checks.append(_check('imu_noise', imu_ok, '200 Hz and positive noise terms'))
    return ('ok' if all(item['passed'] for item in checks) else 'invalid'), checks


def _camera_evidence(directory: Path, configs: list[dict], manifest, result, files: dict) -> dict:
    calibration_path = directory / 'calibration.json'
    calibration = dict(files['calibration'])
    calibration.update({'valid_json': False, 'error': None, 'source': None, 'checks': [], 'check_status': 'missing',
                        'camera_model': None, 'width': None, 'height': None, 'intrinsics': None,
                        'T_cam_imu': None, 'camera_imu_time_offset_s': None, 'imu': None})
    model = None
    width = height = None
    intrinsics = None
    transform = None
    offset = None
    imu = None
    if calibration['present']:
        data, error = _load_json(calibration_path)
        if error is None:
            status, checks = _calibration_checks(data)
            calibration.update({
                'valid_json': True,
                'source': data.get('source') if isinstance(data, dict) else None,
                'checks': checks,
                'check_status': status,
            })
            if isinstance(data, dict):
                camera = data.get('camera') if isinstance(data.get('camera'), dict) else {}
                model = camera.get('model') if isinstance(camera.get('model'), str) else None
                width = camera.get('width') if type(camera.get('width')) is int else None
                height = camera.get('height') if type(camera.get('height')) is int else None
                intrinsics = camera.get('intrinsics') if isinstance(camera.get('intrinsics'), dict) else None
                transform = data.get('T_cam_imu')
                offset = _number(data.get('camera_imu_time_offset_s'))
                imu = data.get('imu') if isinstance(data.get('imu'), dict) else None
                calibration.update({
                    'camera_model': model, 'width': width, 'height': height,
                    'intrinsics': intrinsics, 'T_cam_imu': transform,
                    'camera_imu_time_offset_s': offset, 'imu': imu,
                })
        else:
            calibration['error'] = error
    source = None
    if isinstance(result, dict):
        source = result.get('calibration_source')
    if source is None and isinstance(manifest, dict):
        source = manifest.get('calibration_source')
    if source is None and isinstance(result, dict) and isinstance(result.get('calibration_parameters'), dict):
        source = result['calibration_parameters'].get('source')
    if source is None:
        source = calibration.get('source')
    mono_path = directory / 'mono.conf'
    mono = dict(files['mono_conf'])
    if mono['present'] and not calibration['present']:
        try:
            saved = read_mono(mono_path)
        except (ValueError, OSError) as error:
            mono.update(check_status='invalid', error=str(error))
        else:
            mono['check_status'] = 'ok'
            lens = saved['camera']
            model, width, height = lens['model'], lens['width'], lens['height']
            intrinsics = lens['intrinsics']
            transform = saved['T_cam_imu']
            offset = saved['camera_imu_time_offset_s']
            imu = saved['imu']
    streams = {}
    for config in configs:
        for channel, values in config.get('streams', {}).items():
            streams.setdefault(channel, values)
    return {
        'model': model,
        'width': width,
        'height': height,
        'intrinsics': intrinsics,
        'T_cam_imu': transform,
        'camera_imu_time_offset_s': offset,
        'imu': imu,
        'calibration': calibration,
        'calibration_source': source,
        'calibration_consistency': result.get('calibration_consistency') if isinstance(result, dict) else None,
        'mono_conf': mono,
        'stream_configs': streams,
        'note': 'Prefer calibration.json; otherwise invert mono.conf camera_T_BS to obtain T_cam_imu. Schema checks do not establish accuracy. The 200 Hz noise reference is not a measured sample rate.',
    }


def _config_evidence(path: Path) -> dict:
    item = _file_ref(path)
    item.update({'valid_json': False, 'error': None, 'format': None, 'recording_id': None,
                 'channels': None, 'streams': {}})
    data, error = _load_json(path)
    if error is not None:
        item['error'] = error
        return item
    item['valid_json'] = True
    if not isinstance(data, dict):
        item['error'] = 'not an object'
        return item
    item['format'] = data.get('format')
    item['recording_id'] = data.get('recording_id')
    if isinstance(data.get('channels'), list):
        item['channels'] = data['channels']
    fields = ('codec', 'encoding', 'pixel_format', 'width', 'height', 'fps',
              'quality', 'bitrate_kbps', 'sample_rate_hz', 'rate_hz')
    for channel in _RECORDING_CHANNELS:
        value = data.get(channel)
        if isinstance(value, dict):
            item['streams'][channel] = {key: value[key] for key in fields if key in value}
    return item


def _metadata_summary(manifest, result) -> dict:
    source = result if isinstance(result, dict) else manifest if isinstance(manifest, dict) else {}
    keys = ('recording_id', 'session_id', 'volume', 'end_reason', 'complete', 'source_complete',
            'calibration_source', 'calibration_file', 'duration_s', 'session_offset_s',
            'counts', 'session_counts', 'channel_issues', 'session_has_known_issues')
    summary = {key: source.get(key) for key in keys}
    if isinstance(manifest, dict):
        for key in ('calibration_source', 'calibration_file'):
            if summary[key] is None:
                summary[key] = manifest.get(key)
    summary['declared_complete'] = summary.pop('complete')
    return summary


# ---------------------------------------------------------------------------
# Spatial assembly


def _image_channel(stats: _TimeStats, filesystem: dict, payload: dict, count, streams: dict) -> dict:
    stream_list = [streams[key] for key in sorted(streams)]
    return {
        'available': bool(count or filesystem['files']),
        'samples': count or 0,
        'exported_files': filesystem,
        'payload_files': payload,
        'video_streams': stream_list,
        'encoded_stream_units': sum(item['access_units'] for item in stream_list),
        **stats.report(),
    }


def _next_steps(recording: dict, camera: dict, channels: dict, trajectory: dict, source_kind: str) -> list[str]:
    steps = []
    calibration = camera['calibration']
    if not calibration['present']:
        if camera['mono_conf'].get('check_status') == 'ok':
            steps.append('Using mono.conf. Check the image crop, resolution and projection against the saved DS intrinsics before reconstruction.')
        elif camera['mono_conf']['present']:
            steps.append('Cannot validate mono.conf. Recover a usable calibration from this recording before relying on camera geometry.')
        else:
            steps.append('No calibration snapshot is present. Re-export a recording that retained calibration.json; do not assume nominal intrinsics or extrinsics.')
    elif not calibration['valid_json']:
        steps.append('calibration.json exists but is not valid JSON. Recover a readable snapshot; do not use guessed calibration values.')
    elif calibration['check_status'] != 'ok':
        steps.append('calibration.json failed the public-schema shape check. Verify it on the device before using camera geometry.')
    elif calibration['source'] == 'default':
        steps.append('calibration.json declares source=default, not a measured calibration. Treat intrinsics/extrinsics as nominal and do not claim metric accuracy.')
    if not recording.get('records_present'):
        steps.append('No records.jsonl was found. Image/IMU evidence is limited to exported files and CSV samples that were present.')
    if recording.get('source_complete') is False:
        steps.append('result.json declares source_complete=false. Preserve that warning and inspect channel_issues before drawing conclusions.')
    elif recording.get('source_complete') is None:
        steps.append('Source completeness is null/unknown. Do not claim that no frames or samples were lost.')
    if not channels['gray']['available'] and not channels['color']['available']:
        steps.append('No image frames are available in this input. Provide the complete recording export if visual reconstruction is required.')
    if not channels['imu']['available']:
        steps.append('No IMU samples are available. Recover imu.csv or the original RBR export for timing/IMU evidence.')
    if not channels['odometry']['available']:
        steps.append('No odometry rows are available. Consider visual pose estimation if images overlap, or record with initialized VIO and odometry selected. No trajectory is synthesized here.')
    elif not trajectory['available']:
        steps.append('Odometry rows exist but none contain a complete valid pose and timestamp. Inspect VIO tracking/initialization; do not infer a trajectory from null poses.')
    else:
        steps.append('Use the pose rows and SVG as recorded spatial evidence only. Verify VIO tracking and calibration on the device; global optimization, loop closure and accuracy acceptance are separate work.')
    if trajectory['available']:
        positions = [pose['position'] for pose in trajectory['poses'] if pose['valid']]
        if all(max(p[axis] for p in positions) - min(p[axis] for p in positions) < 0.001 for axis in 'xyz'):
            steps.append('Recorded position spans less than 1 mm on each axis. This track alone does not establish parallax for 3D reconstruction. Check image motion before mapping.')
    if trajectory['available'] and trajectory['continuity']['break_counts']:
        kinds = ', '.join(trajectory['continuity']['break_counts'])
        steps.append('Trajectory discontinuities were split rather than interpolated: ' + kinds + '. Inspect the corresponding pose rows and source epochs.')
    video = (channels['gray']['video_streams'] or channels['color']['video_streams'])
    if video:
        steps.append('Encoded video access units/streams were indexed but not decoded. Verify codec/configuration and random-access boundaries before playback or fusion.')
    if source_kind == 'odometry_csv':
        steps.append('Input was odometry.csv directly; camera, IMU and recording-completeness evidence is limited to sibling files that were present.')
    if not recording.get('recording_id'):
        steps.append('No recording identity/result declaration was readable. Recover manifest.json and result.json for provenance.')
    return steps


def _limitations(source_kind: str) -> list[str]:
    items = [
        'Metadata/header evidence only; no VIO optimization, loop closure, bundle adjustment, image matching or pose interpolation is performed.',
        'VIO local world has an initialization-time yaw and no georeferencing. Positions are world_from_imu translations at the IMU origin, not camera or robot FLU positions.',
        'No metric-accuracy, drift, calibration-accuracy or tracking-quality acceptance is claimed.',
        'Null values, timestamp regressions, sequence discontinuities and source epochs are retained and reported; they are not repaired.',
        'Images and video are not decoded. H.264/H.265 files are Annex B access-unit streams, not playable MP4 files.',
    ]
    if source_kind == 'odometry_csv':
        items.append('Direct odometry.csv input: only sibling recording files present on disk were indexed.')
    return items


def _analyze_recording(directory: Path, name: str, override_csv: Path | None,
                       preview_name: str, source_kind: str):
    for path in [*(directory / name for name in (*_KNOWN_FILES, 'gray', 'color')), *directory.glob('config-*.json')]:
        if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError('Unexpected link in export: ' + path.name)
    files = {
        'records': _file_ref(directory / 'records.jsonl'),
        'imu_csv': _file_ref(directory / 'imu.csv'),
        'odometry_csv': _file_ref(directory / 'odometry.csv'),
        'calibration': _file_ref(directory / 'calibration.json', digest=True),
        'mono_conf': _file_ref(directory / 'mono.conf', digest=True),
        'manifest': _file_ref(directory / 'manifest.json'),
        'result': _file_ref(directory / 'result.json'),
    }
    configs = [_config_evidence(path) for path in sorted(directory.glob('config-*.json'))]
    files['configs'] = configs

    manifest, manifest_error = _load_json(directory / 'manifest.json') if files['manifest']['present'] else (None, None)
    result, result_error = _load_json(directory / 'result.json') if files['result']['present'] else (None, None)
    recording = _metadata_summary(manifest, result)
    recording.update({
        'manifest_json': 'ok' if files['manifest']['present'] and manifest_error is None
        else ('missing' if not files['manifest']['present'] else manifest_error),
        'result_json': 'ok' if files['result']['present'] and result_error is None
        else ('missing' if not files['result']['present'] else result_error),
        'counts_observed': None,
        'records_present': files['records']['present'],
    })
    camera = _camera_evidence(directory, configs, manifest, result, files)

    odometry_csv = override_csv or directory / 'odometry.csv'
    imu_csv = directory / 'imu.csv'
    odometry_stats = _TimeStats()
    imu_stats = _TimeStats()
    image_stats = {'gray': _TimeStats(), 'color': _TimeStats()}
    records = {
        'counts': {}, 'image_payloads': {'gray': {'referenced': 0, 'present': 0, 'missing': 0, 'bytes': 0, 'random_access': 0, 'not_random_access': 0},
                                          'color': {'referenced': 0, 'present': 0, 'missing': 0, 'bytes': 0, 'random_access': 0, 'not_random_access': 0}},
        'streams': {'gray': {}, 'color': {}}, 'odometry_rows': [], 'invalid_imu': 0,
    }
    if files['records']['present']:
        records = _scan_records(
            directory / 'records.jsonl',
            image_stats=image_stats,
            odometry_stats=odometry_stats,
            imu_stats=imu_stats,
            collect_odometry=True,
        )
    recording['counts_observed'] = records['counts']

    # JSONL retains stream/subscription epochs which the public CSV may omit.
    odometry_rows = records['odometry_rows']
    odometry_source = 'records.jsonl' if odometry_rows else None
    if not odometry_rows and odometry_csv.is_file():
        odometry_rows, _ = _scan_csv(odometry_csv, odometry_stats, collect=True)
        odometry_source = 'odometry.csv'

    invalid_imu = records['invalid_imu']
    imu_source = 'records.jsonl' if imu_stats.rows else None
    if not imu_stats.rows and imu_csv.is_file():
        _, invalid_imu = _scan_csv(imu_csv, imu_stats, collect=False)
        imu_source = 'imu.csv'

    trajectory, svg = _trajectory(odometry_rows, preview_name, name)

    gray_files = _filesystem_stats(directory / 'gray')
    color_files = _filesystem_stats(directory / 'color')
    gray_channel = _image_channel(
        image_stats['gray'], gray_files, records['image_payloads']['gray'],
        records['counts'].get('gray', 0), records['streams']['gray'],
    )
    color_channel = _image_channel(
        image_stats['color'], color_files, records['image_payloads']['color'],
        records['counts'].get('color', 0), records['streams']['color'],
    )
    imu_channel = {
        'available': imu_stats.rows > 0,
        'source': imu_source,
        'samples': imu_stats.rows,
        'vectors_available': imu_stats.rows > invalid_imu,
        'invalid_samples': invalid_imu,
        **imu_stats.report(),
        'note': 'Acceleration m/s^2 and angular velocity rad/s in IMU axes; IMU axes are not robot FLU.',
    }
    odometry_channel = {
        'available': bool(odometry_rows or odometry_stats.rows),
        'source': odometry_source,
        'samples': odometry_stats.rows,
        'pose_rows': trajectory['pose_rows'],
        'valid_pose_rows': trajectory['valid_pose_rows'],
        'trajectory_segments': len(trajectory['segments']),
        **odometry_stats.report(),
    }
    channels = {
        'gray': gray_channel,
        'color': color_channel,
        'imu': imu_channel,
        'odometry': odometry_channel,
    }
    timestamp_summary = {
        'channels': {
            channel: {
                'valid_stamps': channels[channel]['timestamps']['valid_stamps'],
                'null_stamps': channels[channel]['timestamps']['null_stamps'],
                'source_epochs': [entry['source_epoch'] for entry in channels[channel]['timestamps']['source_epochs']],
            }
            for channel in _RECORDING_CHANNELS
        },
        'comparable_across_epochs': False,
        'note': 'Full per-epoch ranges and gap statistics are in channels.<name>.timestamps.',
    }
    continuity = {
        'channels': {
            channel: channels[channel]['continuity']['issue_counts'] for channel in _RECORDING_CHANNELS
        },
        'trajectory': {
            'segments': len(trajectory['segments']),
            'break_counts': trajectory['continuity']['break_counts'],
        },
        'note': 'Counts of observed discontinuities; issues are sampled, pose rows retain every row.',
    }

    report = {
        'name': name,
        'files': files,
        'recording': recording,
        'camera': camera,
        'frames': dict(_FRAME_NOTE),
        'channels': channels,
        'timestamps': timestamp_summary,
        'continuity': continuity,
        'trajectory': trajectory,
        'limitations': _limitations(source_kind),
        'next_steps': _next_steps(recording, camera, channels, trajectory, source_kind),
    }
    return report, svg


def analyze(source: str, output: str) -> dict:
    """Analyze a Neo export and write ``spatial.json`` into a fresh directory.

    ``source`` may be an export root containing ``recording-NNN`` folders, one
    such folder, ``odometry.csv`` or ``records.jsonl``.  The returned dict is
    the exact content written to ``spatial.json`` (paths there are relative to
    the new output directory).
    """
    if not isinstance(source, str) or not source:
        raise ValueError('source must be a non-empty path string')
    source_path = Path(source)
    if not source_path.exists():
        raise ValueError('Source not found: ' + source_path.name)
    if source_path.is_symlink():
        raise ValueError('Symbolic links are not supported: ' + source_path.name)
    if not (source_path.is_file() or source_path.is_dir()):
        raise ValueError('Source must be a file or directory: ' + source_path.name)

    discovered = _discover(source_path)
    if source_path.is_file():
        source_kind = 'odometry_csv' if source_path.name == 'odometry.csv' else 'records_jsonl'
    elif _is_recording_directory(source_path):
        source_kind = 'recording'
    else:
        source_kind = 'export_root'
    if Path(output).exists():
        raise FileExistsError('Output already exists: ' + Path(output).name)
    recordings = []
    previews = []
    for index, (name, directory, override_csv) in enumerate(discovered, 1):
        safe = re.sub(r'[^A-Za-z0-9._-]+', '_', name).strip('._') or 'recording'
        preview_name = f'{index:03d}-{safe}-trajectory.svg'
        report, svg = _analyze_recording(directory, name, override_csv, preview_name, source_kind)
        recordings.append(report)
        if svg is not None:
            previews.append({'recording': name, 'file': preview_name, 'svg': svg})

    result = {
        'schema': SPATIAL_SCHEMA,
        'tool': _tool(),
        'scope': _SCOPE,
        'source': {
            'kind': source_kind,
            'name': source_path.name,
            'recording_count': len(recordings),
        },
        'totals': {
            'samples': {name: sum(r['channels'][name]['samples'] for r in recordings)
                        for name in _RECORDING_CHANNELS},
            'valid_poses': sum(r['trajectory']['valid_pose_rows'] for r in recordings),
            'scope': 'Sum of input rows, including single-pose volumes. Not a merged or optimized trajectory.',
        },
        'files': {
            'spatial': 'spatial.json',
            'trajectory_svgs': [item['file'] for item in previews],
        },
        'recordings': recordings,
    }
    target = _fresh_directory(output)
    for item in previews:
        (target / item['file']).write_text(item['svg'], encoding='utf8')
    _write_json(target / 'spatial.json', result)
    return result


# ---------------------------------------------------------------------------
# Artifact indexing


def _artifact_kind(suffix: str) -> str:
    if suffix in ('.glb', '.gltf'):
        return 'model_3d'
    if suffix in ('.ply', '.stl', '.obj'):
        return 'mesh_3d'
    if suffix in ('.blend',):
        return 'blender_scene'
    if suffix in ('.html', '.htm'):
        return 'web_page'
    if suffix == '.svg':
        return 'vector_image'
    if suffix in ('.mp4', '.m4v', '.mov', '.webm', '.mkv', '.avi'):
        return 'video'
    if suffix in ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.avif'):
        return 'image'
    if suffix in ('.json',):
        return 'data'
    if suffix in ('.zip', '.7z', '.tar', '.gz', '.tgz'):
        return 'archive'
    return 'file'


def _validation(status: str, checks: list[dict], limitations: list[str]) -> dict:
    return {'status': status, 'checks': checks, 'limitations': limitations}


def _glb_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['GLB header/chunk checks only; no rendering, animation or geometry-quality validation.']
    with path.open('rb') as stream:
        head = stream.read(12)
    if len(head) != 12:
        checks.append(_check('header', False, 'shorter than 12 bytes'))
        return _validation('error', checks, limitations), evidence
    magic, version, declared = struct.unpack('<4sII', head)
    evidence.update({'magic': magic.decode('ascii', 'replace'), 'version': version, 'declared_length': declared})
    checks.append(_check('magic', magic == b'glTF', magic.decode('ascii', 'replace')))
    checks.append(_check('version', version == 2, str(version)))
    checks.append(_check('declared_length', declared == size, f'{declared} vs {size}'))
    if magic != b'glTF' or version != 2 or declared != size:
        return _validation('error', checks, limitations), evidence
    chunks = []
    json_document = None
    json_limited = False
    external = 0
    offset = 12
    with path.open('rb') as stream:
        while offset < declared:
            stream.seek(offset)
            raw = stream.read(8)
            if len(raw) != 8:
                checks.append(_check('chunk_header', False, f'truncated at {offset}'))
                break
            length, kind = struct.unpack('<I4s', raw)
            chunks.append({'type': kind.decode('ascii', 'replace'), 'length': length})
            if length % 4:
                checks.append(_check('chunk_alignment', False, f'{kind!r} length {length}'))
            if offset + 8 + length > declared:
                checks.append(_check('chunk_bounds', False, f'{kind!r} exceeds declared length'))
                break
            if len(chunks) == 1 and kind == b'JSON':
                if length <= MAX_JSON_DOCUMENT:
                    stream.seek(offset + 8)
                    raw_json = stream.read(length)
                    try:
                        json_document = json.loads(raw_json.rstrip(b' \x00').decode('utf8'),
                                                   parse_constant=_reject_nonfinite)
                    except (UnicodeError, ValueError) as error:
                        checks.append(_check('json_chunk', False, type(error).__name__))
                else:
                    json_limited = True
                    checks.append(_check('json_chunk', True, 'not parsed (parser limit)'))
            offset += 8 + length
    checks.append(_check('chunks', bool(chunks) and chunks[0]['type'] == 'JSON', 'first chunk must be JSON'))
    checks.append(_check('chunk_complete', offset == declared, f'{offset} vs {declared}'))
    evidence['chunks'] = chunks[:32]
    evidence['chunk_count'] = len(chunks)
    if isinstance(json_document, dict):
        asset = json_document.get('asset') if isinstance(json_document.get('asset'), dict) else {}
        evidence['asset_version'] = asset.get('version')
        evidence['generator'] = asset.get('generator')
        evidence['meshes'] = len(json_document['meshes']) if isinstance(json_document.get('meshes'), list) else None
        evidence['nodes'] = len(json_document['nodes']) if isinstance(json_document.get('nodes'), list) else None
        evidence['materials'] = len(json_document['materials']) if isinstance(json_document.get('materials'), list) else None
        for key in ('buffers', 'images'):
            values = json_document.get(key)
            if isinstance(values, list):
                external += sum(
                    1 for item in values
                    if isinstance(item, dict) and isinstance(item.get('uri'), str)
                    and not item['uri'].startswith('data:')
                )
        checks.append(_check('json_asset', isinstance(asset, dict) and str(asset.get('version', '')).startswith('2'),
                             str(asset.get('version'))))
    elif not json_limited:
        checks.append(_check('json_asset', False, 'JSON chunk was not parsed as an object'))
    evidence['external_references'] = external
    passed = all(item['passed'] for item in checks)
    if external:
        limitations.append('External buffer/image URIs were not fetched or checked.')
    if json_limited:
        limitations.append('JSON chunk exceeded the parser limit; only chunk framing was checked.')
    return _validation('warning' if passed and (json_limited or external) else ('ok' if passed else 'error'),
                       checks, limitations), evidence


def _gltf_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['glTF JSON checks only; external buffers/images are not fetched and runtime rendering is not tested.']
    if size > MAX_JSON_DOCUMENT:
        checks.append(_check('size_limit', False, 'larger than JSON parser limit'))
        return _validation('warning', checks, limitations), evidence
    data, error = _load_json(path)
    if error is not None:
        checks.append(_check('json', False, error))
        return _validation('error', checks, limitations), evidence
    checks.append(_check('json', True))
    if not isinstance(data, dict):
        checks.append(_check('object', False, 'top level is not an object'))
        return _validation('error', checks, limitations), evidence
    asset = data.get('asset') if isinstance(data.get('asset'), dict) else {}
    checks.append(_check('asset_version', str(asset.get('version', '')).startswith('2'), str(asset.get('version'))))
    evidence['asset_version'] = asset.get('version')
    evidence['generator'] = asset.get('generator')
    for key in ('meshes', 'nodes', 'materials'):
        evidence[key] = len(data[key]) if isinstance(data.get(key), list) else None
    external = 0
    for key in ('buffers', 'images'):
        values = data.get(key)
        if isinstance(values, list):
            external += sum(
                1 for item in values
                if isinstance(item, dict) and isinstance(item.get('uri'), str)
                and not item['uri'].startswith('data:')
            )
    evidence['external_references'] = external
    status = 'ok' if all(item['passed'] for item in checks) else 'error'
    if external and status == 'ok':
        status = 'warning'
        limitations.append('External buffer/image URIs were not fetched or checked.')
    return _validation(status, checks, limitations), evidence


def _ply_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['PLY header checks only; vertex/face bodies are not decoded and no geometry quality is implied.']
    header = b''
    with path.open('rb') as stream:
        while len(header) <= MAX_HEADER_TEXT:
            line = stream.readline()
            if not line:
                break
            header += line
            if line.strip() == b'end_header':
                break
    if b'end_header' not in header:
        checks.append(_check('header_end', False, 'end_header not found within limit'))
        return _validation('error', checks, limitations), evidence
    text = header.decode('ascii', 'replace')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    checks.append(_check('magic', bool(lines) and lines[0] == 'ply', lines[0] if lines else None))
    format_parts = next((line.split() for line in lines if line.startswith('format ')), None)
    fmt = format_parts[1] if format_parts and len(format_parts) > 1 else None
    checks.append(_check('format', fmt in ('ascii', 'binary_little_endian', 'binary_big_endian'), fmt))
    version = format_parts[2] if format_parts and len(format_parts) > 2 else None
    checks.append(_check('version', version == '1.0', version))
    elements = []
    for line in lines:
        if line.startswith('element '):
            parts = line.split()
            if len(parts) >= 3 and parts[2].isdigit():
                elements.append({'name': parts[1], 'count': int(parts[2])})
    checks.append(_check('elements', bool(elements), str(len(elements))))
    header_bytes = len(header)
    evidence.update({'format': fmt, 'version': version, 'header_bytes': header_bytes,
                     'elements': elements, 'body_bytes': max(0, size - header_bytes)})
    body = size - header_bytes
    total_elements = sum(item['count'] for item in elements)
    checks.append(_check('body_present', body > 0 or total_elements == 0, f'{body} bytes'))
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _stl_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['STL container check only; triangles are not validated for manifoldness or quality.']
    with path.open('rb') as stream:
        head = stream.read(512)
    if len(head) >= 84:
        triangles = struct.unpack_from('<I', head, 80)[0]
        expected = 84 + 50 * triangles
        evidence['binary_triangle_count'] = triangles
        evidence['binary_expected_bytes'] = expected
        checks.append(_check('binary_length', expected == size, f'{expected} vs {size}'))
        if expected == size:
            return _validation('ok', checks, limitations), evidence
    prefix = head[:512].lstrip()
    ascii_ok = prefix.startswith(b'solid') and b'facet' in head
    checks.append(_check('ascii_header', ascii_ok))
    evidence['ascii_like'] = ascii_ok
    return _validation('warning' if ascii_ok else 'error', checks, limitations), evidence


def _obj_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['OBJ text prefix check only; materials and full geometry are not loaded.']
    with path.open('rb') as stream:
        raw = stream.read(MAX_PREFIX)
    if b'\x00' in raw:
        checks.append(_check('text', False, 'NUL byte in prefix'))
        return _validation('error', checks, limitations), evidence
    checks.append(_check('text', True, 'UTF-8/ASCII-like prefix'))
    text = raw.decode('utf8', 'replace')
    evidence['vertices_in_prefix'] = sum(1 for line in text.splitlines() if line.startswith('v '))
    evidence['faces_in_prefix'] = sum(1 for line in text.splitlines() if line.startswith('f '))
    evidence['prefix_bytes'] = len(raw)
    evidence['truncated_prefix'] = size > len(raw)
    return _validation('warning', checks, limitations), evidence


def _blend_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['Blender container header only; the scene is not opened and no bpy validation is performed.']
    with path.open('rb') as stream:
        head = stream.read(17)
    if head.startswith((b'\x1f\x8b', b'\x28\xb5\x2f\xfd')):
        checks.append(_check('container', True, 'compressed Blender container'))
        evidence['container'] = 'gzip' if head.startswith(b'\x1f\x8b') else 'zstd'
        return _validation('warning', checks, limitations), evidence
    magic = head[:7] == b'BLENDER'
    checks.append(_check('magic', magic, head[:7].decode('ascii', 'replace')))
    evidence['magic'] = head[:7].decode('ascii', 'replace')
    # Blender 5's format 1 writes length, format revision, endianness and
    # four version digits instead of the legacy pointer-size marker.
    if magic and head[7:8].isdigit():
        modern = re.fullmatch(rb'BLENDER17-01v([0-9]{4})', head)
        checks.append(_check('format_1_header', modern is not None, 'Expected BLENDER17-01v####'))
        if modern:
            evidence.update({'format_version': 1, 'header_bytes': len(head), 'endianness': 'v',
                             'version': modern[1].decode('ascii')})
    elif magic and len(head) >= 12:
        pointer = head[7:8].decode('ascii', 'replace')
        endian = head[8:9].decode('ascii', 'replace')
        version = head[9:12].decode('ascii', 'replace')
        checks.append(_check('pointer_size', pointer in ('_', '-'), pointer))
        checks.append(_check('endianness', endian in ('v', 'V'), endian))
        checks.append(_check('version', bool(re.fullmatch(r'[0-9]{3}', version)), version))
        evidence.update({'pointer_size': pointer, 'endianness': endian, 'version': version})
    else:
        checks.append(_check('header', False, 'shorter than 12 bytes'))
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _html_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['HTML prefix check only; scripts, styles, assets and runtime behaviour are not executed or fetched.']
    with path.open('rb') as stream:
        raw = stream.read(MAX_PREFIX)
    if b'\x00' in raw:
        checks.append(_check('text', False, 'NUL byte in prefix'))
        return _validation('error', checks, limitations), evidence
    text = raw.decode('utf8', 'replace')
    lowered = text.lower()
    checks.append(_check('html', '<html' in lowered or '<!doctype html' in lowered or '<head' in lowered or '<body' in lowered))
    title = re.search(r'<title[^>]*>(.*?)</title>', text, re.IGNORECASE | re.DOTALL)
    if title:
        evidence['title'] = title.group(1).strip()[:200]
    evidence.update({
        'doctype': '<!doctype html' in lowered,
        'has_head': '<head' in lowered,
        'has_body': '<body' in lowered,
        'scripts': lowered.count('<script'),
    })
    evidence['external_references'] = len(re.findall(r'(?:src|href)\s*=\s*["\'](?:https?:)?//', text, re.IGNORECASE))
    evidence['prefix_bytes'] = len(raw)
    evidence['truncated_prefix'] = size > len(raw)
    if evidence['external_references']:
        limitations.append('External URLs were not fetched.')
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _svg_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['SVG XML structure check only; rendering and external references are not verified.']
    with path.open('rb') as stream:
        raw = stream.read(MAX_PREFIX)
    if b'\x00' in raw:
        checks.append(_check('text', False, 'NUL byte in prefix'))
        return _validation('error', checks, limitations), evidence
    if size <= 8 * 1024 * 1024:
        import xml.etree.ElementTree as ElementTree
        try:
            root = ElementTree.fromstring(path.read_bytes())
            checks.append(_check('xml', True))
            checks.append(_check('svg_root', root.tag in ('svg', '{http://www.w3.org/2000/svg}svg')))
            evidence['root'] = root.tag
        except ElementTree.ParseError as error:
            checks.append(_check('xml', False, str(error)))
        status = 'ok' if all(c['passed'] for c in checks) else 'error'
    else:
        checks.append(_check('svg_prefix', b'<svg' in raw.lower()))
        limitations.append('XML exceeds the parser limit; only its text prefix was inspected.')
        status = 'warning' if checks[-1]['passed'] else 'error'
    return _validation(status, checks, limitations), evidence


def _isobmff_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['ISO-BMFF box structure only; codec configuration, frame decode and playability are not verified.']
    offset = 0
    boxes = []
    brands = []
    has_moov = has_mdat = has_ftyp = False
    with path.open('rb') as stream:
        while offset + 8 <= size and len(boxes) < 256:
            stream.seek(offset)
            head = stream.read(16)
            if len(head) < 8:
                checks.append(_check('box_header', False, f'truncated at {offset}'))
                break
            box_size = struct.unpack('>I', head[:4])[0]
            box_type = head[4:8]
            if box_size == 1:
                if len(head) < 16:
                    checks.append(_check('box_header', False, 'truncated extended box'))
                    break
                box_size = struct.unpack('>Q', head[8:16])[0]
            elif box_size == 0:
                box_size = size - offset
            if box_size < 8 or offset + box_size > size:
                checks.append(_check('box_bounds', False, f'{box_type!r} at {offset}'))
                break
            name = box_type.decode('ascii', 'replace')
            boxes.append(name)
            if box_type == b'ftyp':
                has_ftyp = True
                stream.seek(offset + 8)
                payload = stream.read(min(box_size - 8, 64))
                if len(payload) >= 4:
                    brands.append(payload[:4].decode('ascii', 'replace'))
            elif box_type == b'moov':
                has_moov = True
            elif box_type == b'mdat':
                has_mdat = True
            offset += box_size
    checks.append(_check('boxes', bool(boxes), str(len(boxes))))
    checks.append(_check('ftyp', has_ftyp, ', '.join(brands)))
    checks.append(_check('moov', has_moov))
    checks.append(_check('mdat', has_mdat))
    evidence.update({'top_level_boxes': boxes, 'brands': brands, 'has_moov': has_moov, 'has_mdat': has_mdat})
    ok = all(item['passed'] for item in checks)
    return _validation('warning' if ok else 'error', checks, limitations), evidence


def _video_validation(path: Path, size: int, suffix: str):
    with path.open('rb') as stream:
        head = stream.read(16)
    if suffix in ('.mp4', '.m4v', '.mov'):
        return _isobmff_validation(path, size)
    if head.startswith(b'\x1a\x45\xdf\xa3'):
        checks = [_check('ebml_magic', True, 'EBML/Matroska')]
        evidence = {'container': 'matroska/webm'}
    elif head.startswith(b'RIFF') and head[8:12] == b'AVI ':
        checks = [_check('riff_avi', True)]
        evidence = {'container': 'avi'}
    else:
        checks = [_check('container_magic', False, head[:8].hex())]
        evidence = {'magic_hex': head[:8].hex()}
    limitations = ['Container magic only; codec configuration, decode and playability are not verified.']
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _image_validation(path: Path, size: int, suffix: str):
    checks = []
    evidence = {}
    limitations = ['Image header/trailer check only; pixels are not decoded and visual quality is not judged.']
    with path.open('rb') as stream:
        head = stream.read(64)
        tail = b''
        if size <= 64:
            tail = head
        else:
            stream.seek(max(0, size - 16))
            tail = stream.read(16)
    if suffix == '.png':
        checks.append(_check('signature', head.startswith(b'\x89PNG\r\n\x1a\n')))
        if len(head) >= 24:
            width, height = struct.unpack('>II', head[16:24])
            evidence.update({'width': width, 'height': height})
        checks.append(_check('iend', b'IEND' in tail))
    elif suffix in ('.jpg', '.jpeg'):
        checks.append(_check('soi', head.startswith(b'\xff\xd8')))
        checks.append(_check('eoi', tail.rstrip(b'\x00').endswith(b'\xff\xd9')))
    elif suffix == '.gif':
        checks.append(_check('signature', head[:6] in (b'GIF87a', b'GIF89a')))
    elif suffix == '.webp':
        checks.append(_check('riff_webp', head.startswith(b'RIFF') and head[8:12] == b'WEBP'))
    else:
        checks.append(_check('magic', False, 'extension is indexed but no header check is implemented'))
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _json_validation(path: Path, size: int):
    checks = []
    evidence = {}
    limitations = ['JSON syntax check only; schema and semantics are not validated.']
    if size > MAX_JSON_DOCUMENT:
        checks.append(_check('size_limit', False, 'larger than parser limit'))
        return _validation('warning', checks, limitations), evidence
    data, error = _load_json(path)
    if error is not None:
        checks.append(_check('json', False, error))
        return _validation('error', checks, limitations), evidence
    checks.append(_check('json', True))
    evidence['top_level_type'] = type(data).__name__
    if isinstance(data, dict):
        evidence['top_level_keys'] = sorted(str(key) for key in data)[:32]
    return _validation('ok', checks, limitations), evidence


def _archive_validation(path: Path, size: int, suffix: str):
    checks = []
    evidence = {}
    limitations = ['Archive container only; members are not listed, extracted or indexed (nested artifact inclusion is disabled).']
    with path.open('rb') as stream:
        head = stream.read(512)
    if suffix == '.zip' or head.startswith(b'PK'):
        checks.append(_check('zip_magic', head.startswith(b'PK')))
    elif suffix in ('.tar',) or head[257:262] == b'ustar':
        checks.append(_check('tar_magic', head[257:262] == b'ustar', 'tar container'))
    elif suffix in ('.gz', '.tgz') or head.startswith(b'\x1f\x8b'):
        checks.append(_check('gzip_magic', head.startswith(b'\x1f\x8b')))
    elif suffix == '.7z' or head.startswith(b'7z\xbc\xaf\x27\x1c'):
        checks.append(_check('7z_magic', head.startswith(b'7z\xbc\xaf\x27\x1c')))
    else:
        checks.append(_check('archive_magic', False, head.hex()))
    evidence['container'] = suffix.lstrip('.')
    return _validation('warning' if all(item['passed'] for item in checks) else 'error', checks, limitations), evidence


def _inspect_artifact(path: Path) -> dict:
    size = path.stat().st_size
    suffix = path.suffix.lower()
    kind = _artifact_kind(suffix)
    if kind == 'model_3d' and suffix == '.glb':
        validation, evidence = _glb_validation(path, size)
    elif kind == 'model_3d':
        validation, evidence = _gltf_validation(path, size)
    elif kind == 'mesh_3d':
        if suffix == '.ply':
            validation, evidence = _ply_validation(path, size)
        elif suffix == '.stl':
            validation, evidence = _stl_validation(path, size)
        else:
            validation, evidence = _obj_validation(path, size)
    elif kind == 'blender_scene':
        validation, evidence = _blend_validation(path, size)
    elif kind == 'web_page':
        validation, evidence = _html_validation(path, size)
    elif kind == 'vector_image':
        validation, evidence = _svg_validation(path, size)
    elif kind == 'video':
        validation, evidence = _video_validation(path, size, suffix)
    elif kind == 'image':
        validation, evidence = _image_validation(path, size, suffix)
    elif kind == 'data':
        validation, evidence = _json_validation(path, size)
    elif kind == 'archive':
        validation, evidence = _archive_validation(path, size, suffix)
    else:
        validation = _validation('unsupported', [_check('recognised_format', False, suffix or '<none>')],
                                 ['Unknown file type; only size and digest were recorded.'])
        evidence = {}
    return {
        'name': path.name,
        'path': path.as_posix(),
        'extension': suffix,
        'kind': kind,
        'size_bytes': size,
        'sha256': _sha256(path),
        'validation': validation,
        'evidence': evidence,
    }


def artifacts(inputs: list[str], output: str) -> dict:
    """Index explicitly supplied artifact files and write ``artifacts.json``.

    Directories are rejected so that no nested set of files is silently
    included.  Each entry records size, SHA-256 and format-specific structural
    evidence, never a quality verdict.
    """
    if not isinstance(inputs, (list, tuple)) or not inputs:
        raise ValueError('inputs must be a non-empty list of file paths')
    paths = []
    seen = set()
    for value in inputs:
        if not isinstance(value, str) or not value:
            raise ValueError('Every artifact input must be a non-empty path string')
        path = Path(value)
        if not path.exists():
            raise ValueError('Artifact not found: ' + path.name)
        if path.is_symlink():
            raise ValueError('Symbolic-link artifacts are not supported: ' + path.name)
        if not path.is_file():
            raise ValueError('Artifacts must be files; directories are not traversed: ' + path.name)
        key = os.path.normcase(str(path.resolve()))
        if key in seen:
            raise ValueError('Duplicate artifact: ' + path.name)
        seen.add(key)
        paths.append(path)

    entries = [_inspect_artifact(path) for path in paths]
    summary = Counter(entry['validation']['status'] for entry in entries)
    structural_ok = summary.get('error', 0) == 0 and summary.get('unsupported', 0) == 0
    result = {
        'schema': ARTIFACTS_SCHEMA,
        'tool': _tool(),
        'scope': _ARTIFACT_SCOPE,
        'valid': structural_ok,
        'input_count': len(entries),
        'artifacts': entries,
        'summary': {
            'ok': summary.get('ok', 0),
            'warning': summary.get('warning', 0),
            'error': summary.get('error', 0),
            'unsupported': summary.get('unsupported', 0),
            'all_structural_checks_passed': structural_ok,
        },
        'files': {'artifacts': 'artifacts.json'},
    }
    target = _fresh_directory(output)
    _write_json(target / 'artifacts.json', result)
    return result
