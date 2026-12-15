"""Read-only RoboBaton Neo recording inspection, export and bounded previews.

The official ``neo_recording`` reader remains the only parser for RBR1 inputs.
This module adds a stable, JSON-safe summary, per-recording relative manifests,
and previews that never invent timestamps and never return payload bytes.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tarfile
import zipfile
from collections import Counter
from itertools import chain
from pathlib import Path, PurePosixPath

CHANNELS = ('gray', 'imu', 'color', 'odometry')
IMAGE_CHANNELS = ('color', 'gray')
IMAGE_SUFFIXES = frozenset({'.jpg', '.jpeg', '.jpe'})
VIDEO_SUFFIXES = frozenset({
    '.mp4', '.m4v', '.mov', '.mkv', '.avi', '.webm', '.ts', '.m2ts',
    '.h264', '.h265', '.hevc', '.mjpeg', '.mjpg',
})
TAR_SUFFIXES = ('.tar', '.tar.gz', '.tgz', '.tar.bz2', '.tbz2', '.tar.xz', '.txz')
MAX_PREVIEW_COUNT = 24
DEFAULT_SCOPE = 'V2.0.0; structural checks do not prove lossless source capture'
FFMPEG_TIMEOUT = 30
FFPROBE_TIMEOUT = 30


def _sdk():
    import neo_recording
    return neo_recording


# ---------------------------------------------------------------------------
# Inputs and classification


def _normalise_inputs(inputs):
    if isinstance(inputs, (str, Path)):
        inputs = [inputs]
    if not isinstance(inputs, (list, tuple)) or not inputs:
        raise ValueError('inputs must be a non-empty list of local paths')
    result = []
    for value in inputs:
        if not isinstance(value, (str, Path)):
            raise ValueError('inputs must contain only local path strings')
        try:
            text = os.fspath(value)
        except TypeError as error:
            raise ValueError('inputs must contain only local path strings') from error
        if not isinstance(text, str) or not text:
            raise ValueError('inputs must contain only non-empty local path strings')
        if re.match(r'^[A-Za-z][A-Za-z0-9+.-]*://', text):
            raise ValueError('Only local filesystem inputs are supported: ' + text)
        path = Path(text)
        if not path.exists():
            raise ValueError('Input not found: ' + text)
        if path.is_symlink():
            raise ValueError('Symbolic links are not supported: ' + text)
        result.append(path)
    return result


def _is_tar_name(name):
    lower = name.lower()
    return any(lower.endswith(suffix) for suffix in TAR_SUFFIXES)


def _inside(root, target):
    try:
        root = Path(root).resolve()
        target = Path(target).resolve()
    except OSError:
        return False
    try:
        return os.path.commonpath([str(root), str(target)]) == str(root)
    except ValueError:
        return False


def _regular_file(path, root=None):
    if not isinstance(path, Path):
        path = Path(path)
    if path.is_symlink() or not path.is_file():
        return None
    if root is not None:
        if Path(root).is_symlink() or not _inside(root, path):
            return None
    return path


def _walk_files(directory, suffixes=None):
    directory = Path(directory)
    if directory.is_symlink():
        return
    for current, folders, files in os.walk(directory, followlinks=False):
        current_path = Path(current)
        folders[:] = [
            name for name in folders
            if not (current_path / name).is_symlink()
            and _inside(directory, current_path / name)
        ]
        for name in files:
            path = current_path / name
            if path.is_symlink() or not path.is_file():
                continue
            if suffixes is not None and path.suffix.lower() not in suffixes:
                continue
            if _inside(directory, path):
                yield path


def _first_rbr(directory):
    for item in _walk_files(directory):
        if item.name.endswith(('.rbr', '.rbr.part')):
            return item
    return None


def _recording_dirs(root):
    found = []
    for item in root.iterdir():
        if item.is_symlink() or not item.is_dir():
            continue
        if re.fullmatch(r'recording-[0-9]+', item.name) and _inside(root, item):
            found.append(item)
    return sorted(found, key=lambda p: int(p.name.rsplit('-', 1)[1]))


def _natural_key(path):
    parts = re.split(r'([0-9]+)', path.as_posix().lower())
    return [(0, int(part)) if part.isdigit() else (1, part) for part in parts]


def _image_files(directory):
    return sorted(_walk_files(directory, IMAGE_SUFFIXES), key=_natural_key)


def _kind_of(path):
    name = path.name.lower()
    if path.is_dir():
        # Check the cheap export markers before walking payload trees for RBR1.
        if _regular_file(path / 'records.jsonl', root=path) is not None:
            return 'export_recording'
        if _regular_file(path / 'report.json', root=path) is not None or _recording_dirs(path):
            return 'export_root'
        if _first_rbr(path) is not None:
            return 'recording'
        if next(_walk_files(path, IMAGE_SUFFIXES), None) is not None:
            return 'jpeg_sequence'
        return 'unsupported'
    if name.endswith(('.rbr', '.rbr.part')):
        return 'recording'
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as archive:
                for item in archive.infolist():
                    if item.filename.endswith(('.rbr', '.rbr.part')):
                        return 'recording'
        except (OSError, zipfile.BadZipFile):
            pass
        return 'unsupported'
    if tarfile.is_tarfile(path):
        try:
            with tarfile.open(path, 'r:*') as archive:
                for member in archive:
                    if member.isfile() and member.name.endswith(('.rbr', '.rbr.part')):
                        return 'recording'
        except (OSError, tarfile.TarError):
            pass
        return 'unsupported'
    if _is_tar_name(name) or name.endswith('.zip'):
        return 'unsupported'
    suffix = path.suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        return 'video'
    if suffix in IMAGE_SUFFIXES:
        return 'jpeg_sequence'
    return 'unsupported'


def _check_recording_tree(root):
    # The reused SDK walks directories itself. In particular, Windows junctions
    # are not symlinks: reject redirects before it can open any companion/data.
    root = root.resolve()
    for current, folders, files in os.walk(root, followlinks=False):
        for name in chain(folders, files):
            child = Path(current) / name
            if child.is_symlink() or child.resolve() != child:
                raise ValueError('Redirected path in recording input: ' + str(child))


def _classified(inputs):
    paths = _normalise_inputs(inputs)
    kinds = [_kind_of(path) for path in paths]
    for path, kind in zip(paths, kinds):
        if kind == 'unsupported':
            raise ValueError('Unsupported input: ' + str(path))
        if kind == 'recording' and path.is_dir():
            _check_recording_tree(path)
    return paths, kinds


# ---------------------------------------------------------------------------
# JSON and value helpers


def _json_loads(text):
    return json.loads(
        text,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('non-finite JSON value')),
    )


def _read_json(path, label):
    if _regular_file(path) is None:
        raise ValueError('Invalid ' + label + ': not a regular file')
    try:
        value = _json_loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError('Invalid ' + label + ': ' + str(error)) from error
    if not isinstance(value, dict):
        raise ValueError('Invalid ' + label + ': expected a JSON object')
    return value


def _optional_json(path):
    if _regular_file(path) is None:
        return None, None
    try:
        value = _json_loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as error:
        return None, str(error)
    if not isinstance(value, dict):
        return None, 'expected a JSON object'
    return value, None


def _iter_jsonl(path):
    if _regular_file(path) is None:
        raise ValueError('Missing or unsafe JSON Lines index: ' + str(path))
    with path.open('r', encoding='utf-8') as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            if len(line) > 16 * 1024 * 1024:
                raise ValueError('Invalid records.jsonl at line %d: line is too large' % number)
            try:
                value = _json_loads(line)
            except ValueError as error:
                raise ValueError(
                    'Invalid records.jsonl at line %d: %s' % (number, error)
                ) from error
            if not isinstance(value, dict):
                raise ValueError('Invalid records.jsonl at line %d: expected an object' % number)
            yield value


def _write_json(path, value):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + '\n', encoding='utf-8')


def _as_int(value, default=0):
    if type(value) is int:
        return value
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _counts(value):
    result = dict.fromkeys(CHANNELS, 0)
    if not isinstance(value, dict):
        return result
    for key, number in value.items():
        if not isinstance(key, str):
            continue
        result[key] = _as_int(number, 0)
    return result


def _issue_counts(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, number in value.items():
        if not isinstance(key, str):
            continue
        count = _as_int(number, -1)
        if count >= 0:
            result[key] = count
    return result


def _stamp(value):
    if not isinstance(value, dict):
        return None
    sec = value.get('sec')
    nanosec = value.get('nanosec')
    if type(sec) is int and type(nanosec) is int and 0 <= nanosec < 1_000_000_000:
        return {'sec': sec, 'nanosec': nanosec}
    return None


def _row_data(row):
    metadata = row.get('metadata')
    if isinstance(metadata, dict):
        data = metadata.get('data')
        if isinstance(data, dict):
            return data
    return {}


def _row_header(row):
    header = _row_data(row).get('header')
    return header if isinstance(header, dict) else {}


def _row_stamp(row):
    return _stamp(_row_header(row).get('stamp'))


def _row_sequence(row):
    sequence = _row_header(row).get('seq')
    if type(sequence) is int:
        return sequence
    if isinstance(sequence, str) and sequence.isdigit():
        return sequence
    return None


def _row_random_access(row):
    value = _row_data(row).get('random_access')
    return value if type(value) is bool else None


def _row_payload_file(row):
    value = row.get('payload_file')
    return value if isinstance(value, str) and value else None


def _normalise_codec(value):
    if not isinstance(value, str):
        return None
    codec = value.strip().lower()
    if codec in ('jpeg', 'mjpg', 'mjpeg'):
        return 'mjpeg'
    if codec in ('h264', 'avc', 'h.264'):
        return 'h264'
    if codec in ('h265', 'hevc', 'h.265'):
        return 'h265'
    return codec or None


def _config_codec(config, channel):
    if not isinstance(config, dict):
        return None
    section = config.get(channel)
    if isinstance(section, dict):
        codec = _normalise_codec(section.get('codec'))
        if codec:
            return codec
    codecs = config.get('codecs')
    if isinstance(codecs, dict):
        return _normalise_codec(codecs.get(channel))
    return None


def _annexb_offset(payload):
    if not isinstance(payload, (bytes, bytearray)):
        return None
    for prefix in (b'\x00\x00\x00\x01', b'\x00\x00\x01'):
        if payload.startswith(prefix) and len(payload) > len(prefix):
            return len(prefix)
    return None


def _annexb_codec(payload):
    offset = _annexb_offset(payload)
    if offset is None:
        return None
    first = payload[offset]
    h265_type = (first >> 1) & 0x3f
    if h265_type in (19, 20, 32, 33, 34, 35, 39, 40):
        return 'h265'
    h264_type = first & 0x1f
    if h264_type in (1, 5, 6, 7, 8, 9):
        return 'h264'
    return None


def _sniff_codec(payload):
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        return None
    data = bytes(payload)
    if data.startswith(b'\xff\xd8'):
        return 'mjpeg'
    return _annexb_codec(data)


def _select_positions(total, count):
    if total <= 0 or count <= 0:
        return []
    if count >= total:
        return list(range(total))
    if count == 1:
        return [total // 2]
    return sorted({round(i * (total - 1) / (count - 1)) for i in range(count)})


def _allocate(count, number):
    if number <= 0 or count <= 0:
        return [0] * max(0, number)
    if count < number:
        chosen = set(_select_positions(number, count))
        return [1 if index in chosen else 0 for index in range(number)]
    base, remainder = divmod(count, number)
    return [base + (1 if index < remainder else 0) for index in range(number)]


def _relative(target, base):
    target = Path(target).resolve()
    base = Path(base).resolve()
    if target.drive != base.drive:
        return target.as_posix()
    return Path(os.path.relpath(str(target), str(base))).as_posix()


def _safe_join(root, relative):
    if not isinstance(relative, str) or not relative:
        return None
    if Path(root).is_symlink():
        return None
    posix = PurePosixPath(relative)
    if posix.is_absolute() or '..' in posix.parts or '\\' in relative or ':' in relative:
        return None
    candidate = root.joinpath(*posix.parts)
    if candidate.is_symlink():
        return None
    try:
        candidate = candidate.resolve(strict=True)
    except OSError:
        return None
    if not _inside(root, candidate) or not candidate.is_file():
        return None
    return candidate


def _validate_output(output):
    if not isinstance(output, (str, Path)):
        raise ValueError('output must be a local directory path')
    path = Path(output)
    if path.is_symlink():
        raise FileExistsError('Output directory is a symbolic link: ' + str(path))
    if path.exists():
        raise FileExistsError('Output directory already exists: ' + str(path))
    return path


def _validate_preview(count, channel):
    if type(count) is not int or count < 1:
        raise ValueError('count must be a positive integer')
    if channel not in IMAGE_CHANNELS:
        raise ValueError('channel must be color or gray')
    effective = min(count, MAX_PREVIEW_COUNT)
    return effective


# ---------------------------------------------------------------------------
# Inspection summaries


_ISSUE_DIAGNOSTICS = {
    'missing_timestamp': ('missing_timestamp', 'error',
                          'Samples without a timestamp remain null; no time is inferred.'),
    'missing_sequence': ('missing_sequence', 'error',
                         'Samples without a sequence number remain unknown.'),
    'sequence_gap_or_reset': ('sequence_gap_or_reset', 'error',
                             'A channel has a sequence gap or reset.'),
    'timestamp_regression': ('timestamp_regression', 'error',
                             'A channel timestamp moves backwards.'),
    'missing_manifest': ('missing_manifest', 'error',
                         'The original manifest.json is missing.'),
    'missing_result': ('incomplete_input', 'error',
                       'result.json is missing; completeness is unknown.'),
    'missing_calibration': ('missing_calibration', 'error',
                            'mono.conf calibration is missing.'),
    'invalid_companion': ('invalid_companion', 'error',
                          'A companion JSON file is invalid.'),
    'source_incomplete': ('source_incomplete', 'error',
                          'The recording declares incomplete source capture.'),
    'session_has_known_issues': ('session_has_known_issues', 'error',
                                 'The recorder reported known session issues.'),
    'unfinished_part': ('incomplete_input', 'error',
                        'One or more .rbr.part segments are unfinished.'),
    'reference_export_only': ('reference_export_only', 'info',
                              'This directory references an earlier export; it contains no copied '
                              'payloads or indexes.'),
}

_SESSION_DIAGNOSTICS = {
    'missing_or_duplicate_volume': ('missing_volume', 'error',
                                    'A browser session has missing or duplicate volumes.'),
    'session_end_not_observed': ('incomplete_session', 'error',
                                 'No user-stop terminal volume was observed.'),
}


def _normalise_segment(value):
    if not isinstance(value, dict):
        return {'file': None, 'ended': False, 'valid_bytes': 0}
    item = {
        'file': value.get('file') if isinstance(value.get('file'), str) else None,
        'ended': value.get('ended') is True,
        'valid_bytes': _as_int(value.get('valid_bytes'), 0),
    }
    if value.get('error') is not None:
        item['error'] = str(value.get('error'))
    return item


def _normalise_recording(value):
    if not isinstance(value, dict):
        value = {}
    counts = _counts(value.get('counts'))
    issue_counts = _issue_counts(value.get('issue_counts'))
    issues = []
    for item in value.get('issues') or []:
        if isinstance(item, dict):
            issues.append(item)
    source_complete = value.get('source_complete')
    if source_complete not in (True, False, None):
        source_complete = None
    declared = value.get('declared_complete')
    if declared not in (True, False, None):
        declared = None
    complete = value.get('complete')
    if complete not in (True, False, None):
        complete = None
    closed = value.get('structurally_closed')
    if closed not in (True, False, None):
        closed = None
    result = value.get('result')
    if not isinstance(result, dict):
        result = None
    recording = {
        'input': value.get('input') if isinstance(value.get('input'), str) else None,
        'recording_id': value.get('recording_id') if isinstance(value.get('recording_id'), str) else None,
        'counts': counts,
        'segments': [_normalise_segment(s) for s in (value.get('segments') or []) if isinstance(s, dict)],
        'issue_counts': issue_counts,
        'issue_total': sum(issue_counts.values()),
        'issues': issues,
        'structurally_closed': closed,
        'declared_complete': declared,
        'source_complete': source_complete,
        'complete': complete,
        'result': result,
    }
    warnings = value.get('export_warnings')
    if isinstance(warnings, list):
        recording['export_warnings'] = [w for w in warnings if isinstance(w, dict)]
    return recording


def _diagnostic_entries(recordings, session_warnings, raw_valid, derived):
    entries = {}

    def add(code, severity, message, count=1, recording=None, session=None, details=None):
        item = entries.get(code)
        if item is None:
            item = entries[code] = {
                'code': code,
                'severity': severity,
                'message': message,
                'count': 0,
                'recordings': [],
                'sessions': [],
            }
        item['count'] += max(0, count)
        if recording and recording not in item['recordings']:
            item['recordings'].append(recording)
        if session and session not in item['sessions']:
            item['sessions'].append(session)
        if details:
            item.setdefault('details', []).extend(details)

    for recording in recordings:
        identifier = recording.get('recording_id') or recording.get('input') or '<recording>'
        for issue_type, count in recording.get('issue_counts', {}).items():
            mapping = _ISSUE_DIAGNOSTICS.get(issue_type)
            if mapping:
                code, severity, message = mapping
            else:
                code, severity, message = issue_type, 'error', 'Recording issue: ' + issue_type
            add(code, severity, message, count=count, recording=identifier)
        segment_errors = [s for s in recording.get('segments', []) if s.get('error')]
        if segment_errors:
            add('damaged_or_truncated_segment', 'error',
                'A segment is truncated or damaged; only its valid prefix is available.',
                count=len(segment_errors), recording=identifier)
        final = recording.get('result') or {}
        if final.get('missing_volume_ranges'):
            add('missing_volume', 'error', 'The combined browser download reports missing volumes.',
                recording=identifier, details=[final['missing_volume_ranges']])
        if final.get('final_volume_unconfirmed'):
            add('incomplete_session', 'error', 'The last browser volume could not be confirmed.', recording=identifier)
        for volume in final.get('volumes') or []:
            if isinstance(volume, dict) and volume.get('complete') is False:
                add('incomplete_volume', 'error', 'The browser marked a volume incomplete. Check its channel counts and segment configuration; a later volume cannot repair it.',
                    recording=identifier, details=[{key: volume.get(key) for key in (
                        'volume', 'first_segment', 'last_segment', 'end_reason', 'color', 'channel_issues')}])
        if recording.get('structurally_closed') is False:
            add('incomplete_input', 'error',
                'The recording is not structurally closed.', recording=identifier)
        if recording.get('declared_complete') is False:
            add('declared_incomplete', 'error',
                'The recorder declared the recording incomplete.', recording=identifier)
        if recording.get('complete') is False:
            add('incomplete_recording', 'error',
                'The supplied data does not establish a complete recording.', recording=identifier)
        if recording.get('source_complete') is False:
            if 'source_incomplete' not in recording.get('issue_counts', {}):
                add('source_incomplete', 'error',
                    'The recording declares incomplete source capture.', recording=identifier)
        elif recording.get('source_complete') is None:
            add('unknown_source_complete', 'info',
                'Source completeness is unknown (null); it is not treated as lossless.',
                recording=identifier)
        for warning in recording.get('export_warnings', []) or []:
            if warning.get('type') == 'video_requires_previous_volume_or_next_random_access':
                add('non_random_access_video_start', 'warning',
                    'A video stream starts before a random-access frame; retain the previous volume '
                    'or start at the next random-access frame.', recording=identifier,
                    details=[warning])

    for warning in session_warnings:
        if not isinstance(warning, dict):
            continue
        kind = warning.get('type')
        mapping = _SESSION_DIAGNOSTICS.get(kind)
        session = warning.get('session_id')
        if mapping:
            code, severity, message = mapping
            add(code, severity, message, session=session, details=[warning])
        else:
            add(kind or 'session_warning', 'error',
                'Session warning: ' + str(kind or 'unknown'), session=session, details=[warning])

    if not derived and raw_valid is False:
        if not any(item['severity'] == 'error' for item in entries.values()):
            add('invalid_recording', 'error',
                'The official reader did not validate the supplied recording inputs.')
    source_values = [recording.get('source_complete') for recording in recordings]
    if True in source_values and False in source_values:
        add('mixed_source_completeness', 'warning',
            'The supplied recordings disagree about source completeness; no value is inferred.')
    if derived:
        add('validity_not_rechecked', 'info',
            'This is a prior export; original RBR1 segments were not supplied, so structural '
            'validity is not re-evaluated.')

    rank = {'error': 0, 'warning': 1, 'info': 2}
    result = []
    for item in entries.values():
        item['recordings'] = sorted(item['recordings'])
        item['sessions'] = sorted(str(s) for s in item['sessions'])
        result.append(item)
    return sorted(result, key=lambda item: (rank.get(item['severity'], 9), item['code']))


def _summary(recordings, derived):
    channels = dict.fromkeys(CHANNELS, 0)
    for recording in recordings:
        for channel, count in recording.get('counts', {}).items():
            channels[channel] = channels.get(channel, 0) + count
    source_values = [recording.get('source_complete') for recording in recordings]
    if not source_values:
        source_complete = None
    elif all(value is source_values[0] for value in source_values):
        source_complete = source_values[0]
    else:
        source_complete = None
    if derived:
        complete = None
        incomplete = None
    else:
        complete = all(recording.get('complete') is True for recording in recordings) if recordings else None
        incomplete = any(recording.get('complete') is not True for recording in recordings) if recordings else None
    return {
        'recordings': len(recordings),
        'channels': channels,
        'issues': sum(recording.get('issue_total', 0) for recording in recordings),
        'complete': complete,
        'incomplete': incomplete,
        'source_complete': source_complete,
    }


def _adapt_report(report, derived=False):
    if not isinstance(report, dict):
        raise ValueError('Invalid recording report')
    raw_valid = report.get('valid')
    if type(raw_valid) is not bool:
        raw_valid = None
    recordings = [
        _normalise_recording(value)
        for value in (report.get('recordings') or [])
        if isinstance(value, dict)
    ]
    sessions = [value for value in (report.get('sessions') or []) if isinstance(value, dict)]
    session_warnings = [
        value for value in (report.get('session_warnings') or []) if isinstance(value, dict)
    ]
    summary = _summary(recordings, derived)
    diagnostics = _diagnostic_entries(recordings, session_warnings, raw_valid, derived)
    result = {
        'valid': None if derived else raw_valid,
        'kind': 'export' if derived else 'recording',
        'validity_scope': 'not_rechecked' if derived else 'checked',
        'scope': report.get('scope') if isinstance(report.get('scope'), str) else DEFAULT_SCOPE,
        'recordings': recordings,
        'sessions': sessions,
        'session_warnings': session_warnings,
        'channels': summary['channels'],
        'summary': summary,
        'diagnostics': diagnostics,
    }
    return result


def _inspect_raw(paths):
    try:
        report = _sdk().inspect([str(path) for path in paths])
    except (ValueError, OSError):
        raise
    except Exception as error:
        raise ValueError('Recording input is not readable: ' + str(error)) from error
    result = _adapt_report(report)
    result['inputs'] = [str(path) for path in paths]
    return result


def _sessions_from_recordings(recordings):
    groups = {}
    for recording in recordings:
        final = recording.get('result')
        if not isinstance(final, dict):
            continue
        session = final.get('session_id')
        volume = final.get('volume')
        if session is None or volume is None:
            continue
        try:
            volume = int(volume)
        except (TypeError, ValueError):
            continue
        groups.setdefault(str(session), []).append({
            'volume': volume,
            'end_reason': final.get('end_reason'),
        })
    sessions = []
    for session, volumes in sorted(groups.items()):
        values = sorted(item['volume'] for item in volumes)
        sessions.append({
            'session_id': session,
            'volumes': values,
            'terminal_volume_present': any(
                item.get('end_reason') == 'user_stop' for item in volumes
            ),
            'source_complete': None,
        })
    return sessions


def _recording_from_export_dir(directory):
    records_path = directory / 'records.jsonl'
    if _regular_file(records_path, root=directory) is None:
        reference, _ = _optional_json(directory / 'recording.json')
        if isinstance(reference, dict) and reference.get('reference') is True:
            return {
                'input': str(directory),
                'directory': directory.name,
                'recording_id': reference.get('recording_id')
                if isinstance(reference.get('recording_id'), str) else None,
                'counts': _counts(reference.get('counts')),
                'segments': [],
                'issue_counts': {'reference_export_only': 1},
                'issue_total': 1,
                'issues': [],
                'structurally_closed': None,
                'declared_complete': None,
                'source_complete': reference.get('source_complete')
                if reference.get('source_complete') in (True, False, None) else None,
                'complete': None,
                'result': None,
            }
        raise ValueError('Missing records.jsonl in exported recording: ' + str(directory))
    counts = dict.fromkeys(CHANNELS, 0)
    missing_timestamps = 0
    missing_sequences = 0
    missing_payloads = 0
    recording_id = None
    for row in _iter_jsonl(records_path):
        kind = row.get('type')
        if kind == 'config':
            config = row.get('config')
            if isinstance(config, dict) and recording_id is None:
                value = config.get('recording_id')
                if isinstance(value, str):
                    recording_id = value
            continue
        if kind != 'data':
            continue
        channel = row.get('channel')
        if isinstance(channel, str):
            counts[channel] = counts.get(channel, 0) + 1
        if _row_stamp(row) is None:
            missing_timestamps += 1
        if _row_sequence(row) is None:
            missing_sequences += 1
        if channel in IMAGE_CHANNELS and not _row_payload_file(row) and not row.get('stream_file'):
            missing_payloads += 1

    result, result_error = _optional_json(directory / 'result.json')
    manifest, manifest_error = _optional_json(directory / 'manifest.json')
    issue_counts = {}
    if missing_timestamps:
        issue_counts['missing_timestamp'] = missing_timestamps
    if missing_sequences:
        issue_counts['missing_sequence'] = missing_sequences
    if missing_payloads:
        issue_counts['missing_payload_file'] = missing_payloads
    if result is None:
        issue_counts['missing_result'] = 1
    if result_error:
        issue_counts['invalid_companion'] = 1
    if manifest is None:
        issue_counts['missing_manifest'] = 1
    if manifest_error:
        issue_counts['invalid_companion'] = 1
    if _regular_file(directory / 'mono.conf', root=directory) is None:
        issue_counts['missing_calibration'] = 1

    if recording_id is None:
        for value in (result, manifest):
            if isinstance(value, dict) and isinstance(value.get('recording_id'), str):
                recording_id = value['recording_id']
                break
    source_complete = None
    declared_complete = None
    if isinstance(result, dict):
        if result.get('source_complete') in (True, False, None):
            source_complete = result.get('source_complete')
        if result.get('complete') in (True, False, None):
            declared_complete = result.get('complete')
    if source_complete is False:
        issue_counts['source_incomplete'] = issue_counts.get('source_incomplete', 0) + 1
    return {
        'input': str(directory),
        'directory': directory.name,
        'recording_id': recording_id,
        'counts': counts,
        'segments': [],
        'issue_counts': issue_counts,
        'issue_total': sum(issue_counts.values()),
        'issues': [],
        'structurally_closed': None,
        'declared_complete': declared_complete,
        'source_complete': source_complete,
        'complete': None,
        'result': result,
    }


def _add_diagnostic(result, code, severity, message, count=1, **extra):
    item = {
        'code': code,
        'severity': severity,
        'message': message,
        'count': count,
        'recordings': [],
        'sessions': [],
    }
    item.update(extra)
    result['diagnostics'].append(item)
    rank = {'error': 0, 'warning': 1, 'info': 2}
    result['diagnostics'].sort(
        key=lambda entry: (rank.get(entry.get('severity'), 9), entry.get('code', ''))
    )


def _inspect_export(paths, kinds):
    reports = []
    recdirs = []
    root_input = len(paths) == 1 and kinds[0] == 'export_root'
    for path, kind in zip(paths, kinds):
        if kind == 'export_root':
            report_path = path / 'report.json'
            report = None
            if _regular_file(report_path, root=path) is not None:
                report = _read_json(report_path, 'report.json')
            else:
                report_path = None
            reports.append((report_path, report))
            recdirs.extend(_recording_dirs(path))
        else:
            recdirs.append(path)
    seen = set()
    unique_dirs = []
    for directory in recdirs:
        key = str(directory)
        if key not in seen:
            seen.add(key)
            unique_dirs.append(directory)
    recdirs = unique_dirs

    if root_input and reports and reports[0][1] is not None:
        report_path, report = reports[0]
        result = _adapt_report(report, derived=True)
        result['kind'] = 'export'
        result['inputs'] = [str(path) for path in paths]
        original_valid = report.get('valid')
        result['original_valid'] = original_valid if type(original_valid) is bool else None
        result['valid'] = result['original_valid']
        original_complete = [
            item.get('complete') for item in result['recordings']
        ]
        result['original_complete'] = (
            all(value is True for value in original_complete) if original_complete else None
        )
        result['original_report'] = str(report_path) if report_path else None
        result['validity_note'] = (
            'Prior export inspected; original RBR1 segments were not supplied, so structural '
            'validity is not re-evaluated.'
        )
        missing_indexes = 0
        for recording, directory in zip(result['recordings'], recdirs):
            recording['directory'] = directory.name
            if _regular_file(directory / 'records.jsonl', root=directory) is None:
                missing_indexes += 1
        if missing_indexes:
            _add_diagnostic(
                result, 'missing_export_index', 'error',
                'A prior export recording directory has no readable records.jsonl index.',
                count=missing_indexes,
            )
        if len(result['recordings']) != len(recdirs):
            missing = max(0, len(result['recordings']) - len(recdirs))
            extra = max(0, len(recdirs) - len(result['recordings']))
            if missing:
                _add_diagnostic(
                    result, 'missing_export_directory', 'error',
                    'The prior export report lists recording directories that are absent.',
                    count=missing,
                )
            if extra:
                _add_diagnostic(
                    result, 'extra_export_directory', 'warning',
                    'Extra recording directories are present beside the prior export report.',
                    count=extra,
                )
        return result

    recordings = [_recording_from_export_dir(directory) for directory in recdirs]
    merged_sessions = []
    merged_warnings = []
    original_values = []
    original_completes = []
    for _, report in reports:
        if not isinstance(report, dict):
            continue
        merged_sessions.extend(
            value for value in (report.get('sessions') or []) if isinstance(value, dict)
        )
        merged_warnings.extend(
            value for value in (report.get('session_warnings') or []) if isinstance(value, dict)
        )
        value = report.get('valid')
        if type(value) is bool:
            original_values.append(value)
        complete_values = [
            item.get('complete') for item in (report.get('recordings') or [])
            if isinstance(item, dict)
        ]
        if complete_values:
            original_completes.append(all(item is True for item in complete_values))
    sessions = merged_sessions or _sessions_from_recordings(recordings)
    report = {
        'valid': None,
        'recordings': recordings,
        'sessions': sessions,
        'session_warnings': merged_warnings,
        'scope': DEFAULT_SCOPE,
    }
    result = _adapt_report(report, derived=True)
    result['kind'] = 'export'
    result['inputs'] = [str(path) for path in paths]
    if original_values:
        if any(value is False for value in original_values):
            result['original_valid'] = False
        elif all(value is True for value in original_values):
            result['original_valid'] = True
        else:
            result['original_valid'] = None
    else:
        result['original_valid'] = None
    result['valid'] = result['original_valid']
    if original_completes:
        if any(value is False for value in original_completes):
            result['original_complete'] = False
        elif all(value is True for value in original_completes):
            result['original_complete'] = True
        else:
            result['original_complete'] = None
    else:
        result['original_complete'] = None
    result['validity_note'] = (
        'Prior export inspected; original RBR1 segments were not supplied, so structural '
        'validity is not re-evaluated.'
    )
    return result


# ---------------------------------------------------------------------------
# Local media probing


def _ffprobe(path):
    executable = shutil.which('ffprobe')
    path = Path(path).resolve()
    if not executable:
        return None, {
            'code': 'ffprobe_unavailable',
            'severity': 'warning',
            'message': 'ffprobe is not available; media metadata could not be read.',
            'count': 1,
        }
    command = [
        executable, '-v', 'error', '-protocol_whitelist', 'file',
        '-show_entries',
        'format=duration,format_name:stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames,duration',
        '-of', 'json', str(path),
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=FFPROBE_TIMEOUT,
            encoding='utf-8', errors='replace',
        )
    except (OSError, subprocess.SubprocessError) as error:
        return None, {
            'code': 'ffprobe_failed',
            'severity': 'warning',
            'message': 'ffprobe could not read this local media file: ' + str(error),
            'count': 1,
        }
    if completed.returncode != 0:
        detail = (completed.stderr or '').strip().replace('\n', ' ')[:300]
        return None, {
            'code': 'ffprobe_failed',
            'severity': 'warning',
            'message': 'ffprobe could not read this local media file.',
            'detail': detail,
            'count': 1,
        }
    try:
        value = json.loads(completed.stdout or '{}')
    except ValueError:
        return None, {
            'code': 'ffprobe_failed',
            'severity': 'warning',
            'message': 'ffprobe returned malformed metadata.',
            'count': 1,
        }
    if not isinstance(value, dict):
        return None, {
            'code': 'ffprobe_failed',
            'severity': 'warning',
            'message': 'ffprobe returned malformed metadata.',
            'count': 1,
        }
    format_info = value.get('format') if isinstance(value.get('format'), dict) else {}
    streams = value.get('streams') if isinstance(value.get('streams'), list) else []
    video = next(
        (stream for stream in streams
         if isinstance(stream, dict) and stream.get('codec_type') == 'video'),
        None,
    )
    duration = None
    try:
        candidate = float((video or {}).get('duration') or format_info.get('duration'))
        if math.isfinite(candidate) and candidate >= 0:
            duration = candidate
    except (TypeError, ValueError, OverflowError):
        pass
    info = {
        'format': format_info.get('format_name') if isinstance(format_info.get('format_name'), str) else None,
        'duration_seconds': duration,
        'codec': None,
        'width': None,
        'height': None,
        'avg_frame_rate': None,
        'frame_count': None,
    }
    if isinstance(video, dict):
        info['codec'] = video.get('codec_name') if isinstance(video.get('codec_name'), str) else None
        if type(video.get('width')) is int:
            info['width'] = video.get('width')
        if type(video.get('height')) is int:
            info['height'] = video.get('height')
        if isinstance(video.get('avg_frame_rate'), str):
            info['avg_frame_rate'] = video.get('avg_frame_rate')
        frames = _as_int(video.get('nb_frames'), -1)
        if frames >= 0:
            info['frame_count'] = frames
    return info, None


def _inspect_media(paths, kinds):
    media = []
    diagnostics = []
    total_bytes = 0
    all_video = all(kind == 'video' for kind in kinds)
    all_images = all(kind == 'jpeg_sequence' for kind in kinds)
    for path, kind in zip(paths, kinds):
        if kind == 'video':
            probe, warning = _ffprobe(path)
            if warning:
                diagnostics.append(warning)
            size = path.stat().st_size if path.is_file() else 0
            total_bytes += size
            media.append({
                'path': str(path),
                'kind': 'video',
                'bytes': size,
                'probe': probe,
            })
        elif kind == 'jpeg_sequence':
            files = [path] if path.is_file() else _image_files(path)
            size = sum(item.stat().st_size for item in files)
            total_bytes += size
            media.append({
                'path': str(path),
                'kind': 'jpeg_sequence',
                'frames': len(files),
                'bytes': size,
            })
        else:
            size = path.stat().st_size if path.is_file() else 0
            total_bytes += size
            media.append({'path': str(path), 'kind': kind, 'bytes': size})
    if all_video:
        kind = 'video'
    elif all_images:
        kind = 'jpeg_sequence'
    else:
        kind = 'media'
    diagnostics.append({
        'code': 'validity_not_applicable',
        'severity': 'info',
        'message': 'Recording structural validity does not apply to standalone media.',
        'count': 1,
        'recordings': [],
        'sessions': [],
    })
    for diagnostic in diagnostics:
        diagnostic.setdefault('recordings', [])
        diagnostic.setdefault('sessions', [])
    rank = {'error': 0, 'warning': 1, 'info': 2}
    diagnostics.sort(key=lambda item: (rank.get(item.get('severity'), 9), item.get('code', '')))
    return {
        'valid': None,
        'kind': kind,
        'validity_scope': 'not_applicable',
        'inputs': [str(path) for path in paths],
        'recordings': [],
        'sessions': [],
        'session_warnings': [],
        'channels': {},
        'media': media,
        'bytes': total_bytes,
        'summary': {
            'recordings': 0,
            'channels': {},
            'issues': 0,
            'complete': None,
            'incomplete': None,
            'source_complete': None,
        },
        'diagnostics': diagnostics,
    }


# ---------------------------------------------------------------------------
# Public inspection


def inspect(inputs):
    """Inspect recordings, prior exports or standalone media without modifying them."""
    paths, kinds = _classified(inputs)
    if all(kind == 'recording' for kind in kinds):
        return _inspect_raw(paths)
    if all(kind in ('export_root', 'export_recording') for kind in kinds):
        return _inspect_export(paths, kinds)
    if all(kind in ('video', 'jpeg_sequence') for kind in kinds):
        return _inspect_media(paths, kinds)
    raise ValueError('Inputs mix recording, prior export and media sources')


# ---------------------------------------------------------------------------
# Export


def _config_files(directory):
    files = [
        p for p in directory.glob('config-*.json')
        if _regular_file(p, root=directory) is not None
    ]
    return sorted(files, key=_natural_key)


def _stream_files(directory):
    found = []
    for pattern in ('*/*.h264', '*/*.h265'):
        found.extend(
            p for p in directory.glob(pattern)
            if _regular_file(p, root=directory) is not None
        )
    return sorted(found, key=_natural_key)


def _recording_manifest(recording, directory, report_link):
    configs = [_relative(path, directory) for path in _config_files(directory)]
    indexes = {}
    for name, key in (('records.jsonl', 'records'), ('imu.csv', 'imu'), ('odometry.csv', 'odometry')):
        candidate = _regular_file(directory / name, root=directory)
        if candidate is not None:
            indexes[key] = _relative(candidate, directory)
    companions = {}
    for name, key in (
        ('manifest.json', 'manifest'),
        ('result.json', 'result'),
        ('mono.conf', 'calibration'),
        ('calibration.json', 'calibration_json'),
    ):
        candidate = _regular_file(directory / name, root=directory)
        if candidate is not None:
            companions[key] = _relative(candidate, directory)
    payload_directories = [
        name for name in CHANNELS
        if (directory / name).is_dir()
        and not (directory / name).is_symlink()
        and _inside(directory, directory / name)
    ]
    return {
        'schema': 'neo-recording/1',
        'recording_id': recording.get('recording_id'),
        'input': recording.get('input'),
        'directory': directory.name,
        'integrity': {key: recording.get(key) for key in ('complete', 'structurally_closed', 'declared_complete', 'issue_counts')},
        'time': {'index': 'records.jsonl', 'stamp': 'metadata.data.header.stamp', 'clock': 'monotonic_raw'},
        'report': report_link,
        'config': configs,
        'indexes': indexes,
        'companions': companions,
        'payload_directories': payload_directories,
        'streams': [_relative(path, directory) for path in _stream_files(directory)],
        'counts': recording.get('counts'),
        'source_complete': recording.get('source_complete'),
    }


def _reference_manifest(directory, destination, fallback_report=None):
    report = _regular_file(directory.parent / 'report.json', root=directory.parent)
    if report is None:
        report = fallback_report
    indexes = {}
    for name, key in (('records.jsonl', 'records'), ('imu.csv', 'imu'), ('odometry.csv', 'odometry')):
        candidate = _regular_file(directory / name, root=directory)
        if candidate is not None:
            indexes[key] = _relative(candidate, destination)
    companions = {}
    for name, key in (
        ('manifest.json', 'manifest'),
        ('result.json', 'result'),
        ('mono.conf', 'calibration'),
        ('calibration.json', 'calibration_json'),
    ):
        candidate = _regular_file(directory / name, root=directory)
        if candidate is not None:
            companions[key] = _relative(candidate, destination)
    payload_directories = {
        name: _relative(directory / name, destination)
        for name in CHANNELS
        if (directory / name).is_dir()
        and not (directory / name).is_symlink()
        and _inside(directory, directory / name)
    }
    streams = [_relative(path, destination) for path in _stream_files(directory)]
    return {
        'schema': 'neo-recording/1',
        'reference': True,
        'recording_id': None,
        'input': str(directory),
        'directory': directory.name,
        'report': _relative(report, destination) if report and report.is_file() else None,
        'source_directory': _relative(directory, destination),
        'config': [_relative(path, destination) for path in _config_files(directory)],
        'indexes': indexes,
        'companions': companions,
        'payload_directories': payload_directories,
        'streams': streams,
    }


def _export_raw(paths, output):
    try:
        report = _sdk().export([str(path) for path in paths], str(output))
    except (ValueError, OSError):
        raise
    except Exception as error:
        raise ValueError('Recording export failed: ' + str(error)) from error
    result = _adapt_report(report)
    result['kind'] = 'recording'
    result['output'] = str(output)
    result['inputs'] = [str(path) for path in paths]
    directories = _recording_dirs(output)
    report_path = output / 'report.json'
    for recording, directory in zip(result['recordings'], directories):
        manifest = _recording_manifest(
            recording, directory,
            _relative(report_path, directory) if report_path.is_file() else None,
        )
        _write_json(directory / 'recording.json', manifest)
        recording['directory'] = directory.name
        recording['export'] = manifest
    if len(result['recordings']) != len(directories):
        _add_diagnostic(
            result, 'missing_export_directory', 'error',
            'The official export created a different number of recording directories than reported.',
            count=abs(len(result['recordings']) - len(directories)),
        )
    return result


def _export_reference(paths, kinds, output):
    result = _inspect_export(paths, kinds)
    recdirs = []
    for path, kind in zip(paths, kinds):
        if kind == 'export_root':
            recdirs.extend(_recording_dirs(path))
        else:
            recdirs.append(path)
    seen = set()
    unique = []
    for directory in recdirs:
        key = str(directory)
        if key not in seen:
            seen.add(key)
            unique.append(directory)
    recdirs = unique
    fallback_report = None
    for path, kind in zip(paths, kinds):
        if kind == 'export_root':
            candidate = _regular_file(path / 'report.json', root=path)
            if candidate is not None:
                fallback_report = candidate
                break
    if not recdirs:
        raise ValueError('No exported recording directories found')
    output.mkdir(parents=True, exist_ok=False)
    for index, directory in enumerate(recdirs):
        name = 'recording-%03d' % (index + 1)
        destination = output / name
        destination.mkdir()
        manifest = _reference_manifest(directory, destination, fallback_report)
        if index < len(result['recordings']):
            manifest['recording_id'] = result['recordings'][index].get('recording_id')
            manifest['counts'] = result['recordings'][index].get('counts')
            manifest['source_complete'] = result['recordings'][index].get('source_complete')
            result['recordings'][index]['directory'] = name
            result['recordings'][index]['export'] = manifest
        _write_json(destination / 'recording.json', manifest)
    result['output'] = str(output)
    result['kind'] = 'export'
    result['inputs'] = [str(path) for path in paths]
    return result


def export(inputs, output):
    """Export original RBR1 inputs, or reference a prior export without copying it."""
    paths, kinds = _classified(inputs)
    destination = _validate_output(output)
    if all(kind == 'recording' for kind in kinds):
        return _export_raw(paths, destination)
    if all(kind in ('export_root', 'export_recording') for kind in kinds):
        return _export_reference(paths, kinds, destination)
    raise ValueError('export expects recording inputs; use preview for media')


# ---------------------------------------------------------------------------
# Raw recording previews


def _independent_frame(codec, random_access):
    # JPEGs are independent even if there is no random_access flag. Video
    # access units without that flag cannot be decoded at their own timestamp.
    return codec not in ('h264', 'h265') or random_access is True


def _scan_raw(inputs, channel):
    info = {
        'channels': Counter(),
        'records': 0,
        'random_access': 0,
        'missing_timestamps': 0,
        'codecs': Counter(),
        'segment_codec': {},
        'first_random_access': None,
        'first_payload_head': None,
        'candidates': 0,
        'error': None,
    }
    try:
        for segment, row in _sdk().iter_records([str(path) for path in inputs]):
            kind = row.get('type')
            if kind == 'config':
                config = row.get('config')
                codec = _config_codec(config, channel)
                if codec:
                    info['segment_codec'][segment] = codec
                continue
            if kind != 'data':
                continue
            row_channel = row.get('channel')
            if isinstance(row_channel, str):
                info['channels'][row_channel] += 1
            if row_channel != channel:
                continue
            info['records'] += 1
            random_access = _row_random_access(row)
            if info['first_random_access'] is None:
                info['first_random_access'] = random_access
            if random_access is True:
                info['random_access'] += 1
            if _row_stamp(row) is None:
                info['missing_timestamps'] += 1
            payload = row.get('payload')
            codec = info['segment_codec'].get(segment)
            if not codec and payload:
                codec = _sniff_codec(payload)
            if codec:
                info['codecs'][codec] += 1
            if _independent_frame(codec, random_access):
                info['candidates'] += 1
            if info['first_payload_head'] is None and isinstance(payload, (bytes, bytearray)) and payload:
                info['first_payload_head'] = bytes(payload[:32])
    except (ValueError, OSError, UnicodeError, tarfile.TarError,
            zipfile.BadZipFile, KeyError, TypeError) as error:
        info['error'] = str(error)
    for name in CHANNELS:
        info['channels'].setdefault(name, 0)
    return info


def _primary_codec(info):
    known = [codec for codec in info['codecs'] if codec in ('mjpeg', 'h264', 'h265')]
    if known:
        return Counter({codec: info['codecs'][codec] for codec in known}).most_common(1)[0][0]
    sniffed = _sniff_codec(info.get('first_payload_head'))
    if sniffed:
        return sniffed
    for codec in info['codecs']:
        if codec != 'unknown':
            return codec
    return 'unknown'


def _decode_access_unit(payload, codec, destination, frames_dir, ffmpeg):
    if ffmpeg is None:
        return False, 'ffmpeg_unavailable', 'FFmpeg is not available for video preview.'
    suffix = '.h264' if codec == 'h264' else '.h265'
    temporary = frames_dir / (destination.stem + '.au' + suffix)
    demuxer = 'h264' if codec == 'h264' else 'hevc'
    command = [
        ffmpeg, '-nostdin', '-v', 'error', '-f', demuxer, '-i', str(temporary),
        '-frames:v', '1', '-q:v', '3', '-y', str(destination),
    ]
    try:
        temporary.write_bytes(payload)
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT,
            encoding='utf-8', errors='replace',
        )
        if completed.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
            destination.unlink(missing_ok=True)
            detail = (completed.stderr or completed.stdout or '').strip().replace('\n', ' ')
            return False, 'decode_failed', detail[:300] or 'FFmpeg could not decode this access unit.'
        return True, 'ok', None
    except (OSError, subprocess.SubprocessError) as error:
        destination.unlink(missing_ok=True)
        return False, 'decode_failed', str(error)[:300]
    finally:
        temporary.unlink(missing_ok=True)


def _frame_entry(index, timestamp, sequence, segment, recording_id, codec, random_access, size):
    return {
        'index': index,
        'file': None,
        'timestamp': timestamp,
        'timestamp_missing': timestamp is None,
        'pts_us': None,
        'source_epoch': None,
        'stream_epoch': None,
        'sequence': sequence,
        'segment': segment,
        'recording_id': recording_id,
        'codec': codec,
        'random_access': random_access,
        'bytes': size,
        'status': 'ok',
        'note': None,
    }


def _simple_value(value):
    if isinstance(value, str) or type(value) is int:
        return value
    return None


def _augment_frame(entry, row):
    metadata = row.get('metadata')
    if not isinstance(metadata, dict):
        return
    entry['source_epoch'] = _simple_value(metadata.get('source_epoch'))
    entry['stream_epoch'] = _simple_value(metadata.get('stream_epoch'))
    data = _row_data(row)
    entry['pts_us'] = _simple_value(data.get('pts_us'))


def _write_jpeg(payload, destination):
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        return 'missing_payload', 'The payload is empty.'
    data = bytes(payload)
    if not data.startswith(b'\xff\xd8'):
        return 'corrupt_jpeg', 'The payload does not start with a JPEG SOI marker.'
    if b'\xff\xd9' not in data[-64:]:
        return 'corrupt_jpeg', 'The JPEG end marker is missing; the bitstream may be truncated.'
    destination.write_bytes(data)
    return 'ok', None


def _status_warnings(frames):
    mapping = {
        'corrupt_jpeg': ('corrupt_jpeg', 'error',
                         'JPEG payloads were empty, malformed or truncated and were not written.'),
        'missing_payload': ('missing_payload', 'error',
                            'Selected records had no binary payload.'),
        'not_independently_decodable': ('not_independently_decodable', 'warning',
                                        'Video access units are not random access; earlier frames '
                                        'are required for decoding.'),
        'ffmpeg_unavailable': ('ffmpeg_unavailable', 'warning',
                               'FFmpeg is unavailable; encoded video previews are metadata only.'),
        'decode_failed': ('decode_failed', 'warning',
                          'FFmpeg could not decode some access units.'),
        'unsupported_codec': ('unsupported_codec', 'warning',
                              'Some selected payloads use an unsupported codec.'),
        'invalid_annexb': ('invalid_annexb', 'error',
                           'Some video payloads are not Annex B access units.'),
    }
    counts = Counter(frame['status'] for frame in frames if frame.get('status') != 'ok')
    warnings = []
    for status, count in counts.items():
        code, severity, message = mapping.get(
            status, (status, 'warning', 'Preview status: ' + status)
        )
        warnings.append({
            'code': code,
            'severity': severity,
            'message': message,
            'count': count,
        })
    return warnings


def _merge_warnings(warnings):
    merged = {}
    for warning in warnings:
        if not isinstance(warning, dict) or not warning.get('code'):
            continue
        code = warning['code']
        current = merged.get(code)
        if current is None:
            current = merged[code] = {
                'code': code,
                'severity': warning.get('severity', 'warning'),
                'message': warning.get('message', ''),
                'count': 0,
            }
        current['count'] += _as_int(warning.get('count'), 1)
        if warning.get('detail') and not current.get('detail'):
            current['detail'] = warning['detail']
    rank = {'error': 0, 'warning': 1, 'info': 2}
    return sorted(
        merged.values(),
        key=lambda item: (rank.get(item.get('severity'), 9), item['code']),
    )


def _preview_raw(paths, output, count, channel):
    frames_dir = output / 'frames'
    frames_dir.mkdir()
    first = _scan_raw(paths, channel)
    codec = _primary_codec(first)
    warnings = []
    if first['error']:
        warnings.append({
            'code': 'input_corrupt_or_incomplete', 'severity': 'error',
            'message': 'The official reader stopped at a damaged or incomplete prefix.',
            'detail': first['error'], 'count': 1,
        })
    if first['missing_timestamps']:
        warnings.append({
            'code': 'missing_timestamp', 'severity': 'warning',
            'message': 'Candidate records without timestamps keep null timestamps.',
            'count': first['missing_timestamps'],
        })
    if codec in ('h264', 'h265') and first['first_random_access'] is False:
        warnings.append({
            'code': 'non_random_access_start', 'severity': 'warning',
            'message': 'The video stream starts before a random-access frame; earlier frames are '
                       'required for decoding.',
            'count': 1,
        })
    if codec in ('h264', 'h265') and first['random_access'] == 0 and first['records']:
        warnings.append({
            'code': 'no_random_access_units', 'severity': 'warning',
            'message': 'No random-access video access unit was found; encoded previews are '
                       'metadata only.',
            'count': 1,
        })
    if len(first['codecs']) > 1:
        warnings.append({
            'code': 'codec_mismatch', 'severity': 'warning',
            'message': 'The selected channel changes codec across segments.',
            'count': len(first['codecs']),
        })
    if first['records'] == 0:
        warnings.append({
            'code': 'channel_empty', 'severity': 'warning',
            'message': 'No data records were found for channel ' + channel + '.',
            'count': 1,
        })

    # If none are independent, retain metadata for the undecodable units.
    candidates = first['candidates'] or first['records']
    mode = 'records'
    if first['candidates'] and any(c in first['codecs'] for c in ('h264', 'h265')):
        mode = 'independent' if 'mjpeg' in first['codecs'] else 'random_access'
    selected = set(_select_positions(candidates, count))

    frames = []
    segment_codec = {}
    segment_recording = {}
    record_index = 0
    candidate_index = 0
    ffmpeg = shutil.which('ffmpeg')
    try:
        for segment, row in _sdk().iter_records([str(path) for path in paths]):
            kind = row.get('type')
            if kind == 'config':
                config = row.get('config')
                value = _config_codec(config, channel)
                if value:
                    segment_codec[segment] = value
                if (isinstance(config, dict)
                        and isinstance(config.get('recording_id'), str)
                        and isinstance(segment, str)):
                    segment_recording[segment] = config['recording_id']
                continue
            if kind != 'data' or row.get('channel') != channel:
                continue
            index = record_index
            record_index += 1
            random_access = _row_random_access(row)
            payload = row.get('payload')
            segment_code = segment_codec.get(segment) or _sniff_codec(payload) or codec
            if first['candidates'] and not _independent_frame(segment_code, random_access):
                continue
            candidate_index += 1
            if candidate_index - 1 not in selected:
                continue
            if not isinstance(payload, (bytes, bytearray)):
                payload = b''
            else:
                payload = bytes(payload)
            stamp = _row_stamp(row)
            sequence = _row_sequence(row)
            sniffed = _sniff_codec(payload)
            effective = 'mjpeg' if payload.startswith(b'\xff\xd8') else (
                sniffed or segment_code
            )
            if sniffed in ('h264', 'h265'):
                effective = sniffed if segment_code not in ('h264', 'h265') else segment_code
            entry = _frame_entry(
                index, stamp, sequence, segment,
                segment_recording.get(segment), effective, random_access, len(payload),
            )
            _augment_frame(entry, row)
            if effective == 'mjpeg':
                destination = frames_dir / ('frame-%06d.jpg' % (len(frames) + 1))
                status, note = _write_jpeg(payload, destination)
                entry['status'] = status
                entry['note'] = note
                if status == 'ok':
                    entry['file'] = _relative(destination, output)
            elif effective in ('h264', 'h265'):
                if not payload:
                    entry['status'] = 'missing_payload'
                    entry['note'] = 'The access unit is empty.'
                elif _annexb_offset(payload) is None:
                    entry['status'] = 'invalid_annexb'
                    entry['note'] = 'The access unit does not start with an Annex B NAL unit.'
                elif random_access is not True:
                    entry['status'] = 'not_independently_decodable'
                    entry['note'] = ('The access unit is not marked random access; decoder '
                                     'output would not correspond to this timestamp.')
                else:
                    destination = frames_dir / ('frame-%06d.jpg' % (len(frames) + 1))
                    success, status, note = _decode_access_unit(
                        payload, effective, destination, frames_dir, ffmpeg,
                    )
                    entry['status'] = status
                    entry['note'] = note
                    if success:
                        entry['file'] = _relative(destination, output)
            else:
                entry['status'] = 'unsupported_codec'
                entry['note'] = 'No preview decoder is defined for codec ' + str(effective) + '.'
            if stamp is None:
                entry['note'] = _append_note(entry['note'], 'Timestamp is missing or invalid; null retained.')
            frames.append(entry)
    except (ValueError, OSError, UnicodeError, tarfile.TarError,
            zipfile.BadZipFile, KeyError, TypeError) as error:
        warnings.append({
            'code': 'input_corrupt_or_incomplete', 'severity': 'error',
            'message': 'The official reader stopped at a damaged or incomplete prefix.',
            'detail': str(error), 'count': 1,
        })

    warnings.extend(_status_warnings(frames))
    result = {
        'valid': None,
        'kind': 'recording',
        'validity_scope': 'not_evaluated',
        'output': str(output),
        'inputs': [str(path) for path in paths],
        'channel': channel,
        'requested_count': count,
        'count': len(frames),
        'selection': {
            'mode': mode,
            'candidates': candidates,
        },
        'channels': dict(first['channels']),
        'frames': frames,
        'warnings': _merge_warnings(warnings),
        'source_complete': None,
    }
    return result


def _append_note(note, extra):
    return extra if not note else note + ' ' + extra


# ---------------------------------------------------------------------------
# Exported recording previews


def _codec_for_export_row(row, segment_codec):
    segment = row.get('segment')
    if isinstance(segment, str) and segment in segment_codec:
        return segment_codec[segment]
    for key in ('payload_file', 'stream_file'):
        value = row.get(key)
        if not isinstance(value, str):
            continue
        suffix = PurePosixPath(value).suffix.lower()
        if suffix in ('.jpg', '.jpeg', '.jpe'):
            return 'mjpeg'
        if suffix == '.h264':
            return 'h264'
        if suffix in ('.h265', '.hevc'):
            return 'h265'
    return 'unknown'


def _scan_export_recording(directory, channel):
    records_path = _regular_file(directory / 'records.jsonl', root=directory)
    info = {
        'channels': Counter(),
        'records': 0,
        'random_access': 0,
        'missing_timestamps': 0,
        'codecs': Counter(),
        'segment_codec': {},
        'recording_id': None,
        'first_random_access': None,
        'candidates': 0,
        'error': None,
    }
    if records_path is None:
        info['error'] = 'Missing records.jsonl in exported recording.'
        return info
    try:
        # The public SDK writes config-N.json separately, not as records.jsonl rows.
        for filename in ('manifest.json', 'result.json', 'config-1.json'):
            data, _ = _optional_json(directory / filename)
            if data and isinstance(data.get('recording_id'), str):
                info['recording_id'] = data['recording_id']
                break
        for row in _iter_jsonl(records_path):
            kind = row.get('type')
            if kind == 'config':
                config = row.get('config')
                codec = _config_codec(config, channel)
                segment = row.get('segment')
                if codec and isinstance(segment, str):
                    info['segment_codec'][segment] = codec
                if isinstance(config, dict):
                    value = config.get('recording_id')
                    if isinstance(value, str):
                        info['recording_id'] = value
                continue
            if kind != 'data':
                continue
            row_channel = row.get('channel')
            if isinstance(row_channel, str):
                info['channels'][row_channel] += 1
            if row_channel != channel:
                continue
            info['records'] += 1
            random_access = _row_random_access(row)
            if info['first_random_access'] is None:
                info['first_random_access'] = random_access
            if random_access is True:
                info['random_access'] += 1
            if _row_stamp(row) is None:
                info['missing_timestamps'] += 1
            codec = _codec_for_export_row(row, info['segment_codec'])
            if _independent_frame(codec, random_access):
                info['candidates'] += 1
            if codec:
                info['codecs'][codec] += 1
    except (ValueError, OSError, UnicodeError, tarfile.TarError,
            zipfile.BadZipFile, KeyError, TypeError) as error:
        info['error'] = str(error)
    for name in CHANNELS:
        info['channels'].setdefault(name, 0)
    return info


def _copy_jpeg(source, destination):
    try:
        size = source.stat().st_size
        with source.open('rb') as stream:
            head = stream.read(2)
            if head != b'\xff\xd8':
                return False, size, 'The payload does not start with a JPEG SOI marker.'
            if size > 64:
                stream.seek(size - 64)
            tail = stream.read()
        if b'\xff\xd9' not in tail:
            return False, size, 'The JPEG end marker is missing; the bitstream may be truncated.'
        shutil.copyfile(source, destination)
        return True, size, None
    except OSError as error:
        return False, 0, str(error)


def _read_stream_unit(directory, row):
    stream = row.get('stream_file')
    offset = row.get('stream_offset')
    length = row.get('stream_bytes')
    if not isinstance(stream, str):
        return b''
    if (type(offset) is not int or type(length) is not int
            or offset < 0 or length < 0 or length > 2 * 1024 * 1024):
        return b''
    path = _safe_join(directory, stream)
    if path is None:
        return b''
    try:
        if offset + length > path.stat().st_size:
            return b''
        with path.open('rb') as stream_handle:
            stream_handle.seek(offset)
            return stream_handle.read(length)
    except OSError:
        return b''


def _export_source_complete(directory):
    result, _ = _optional_json(directory / 'result.json')
    if isinstance(result, dict) and result.get('source_complete') in (True, False, None):
        return result.get('source_complete')
    return None


def _preview_export_recording(directory, info, output, frames, selected, independent, channel, ffmpeg):
    source_complete = _export_source_complete(directory)
    warnings = []
    if info['error']:
        warnings.append({
            'code': 'input_corrupt_or_incomplete', 'severity': 'error',
            'message': 'The exported index could not be read completely.',
            'detail': info['error'], 'count': 1,
        })
    if info['missing_timestamps']:
        warnings.append({
            'code': 'missing_timestamp', 'severity': 'warning',
            'message': 'Exported records without timestamps keep null timestamps.',
            'count': info['missing_timestamps'],
        })
    if info['records'] == 0:
        images = info['images']
        if images:
            warnings.append({
                'code': 'timestamps_unavailable', 'severity': 'info',
                'message': 'Exported image files have no record index; timestamps remain null.',
                'count': len(images),
            })
            for index in sorted(selected):
                source = images[index]
                destination = output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1))
                success, size, note = _copy_jpeg(source, destination)
                entry = _frame_entry(
                    index, None, None, None, info['recording_id'], 'mjpeg', None, size,
                )
                entry['status'] = 'ok' if success else 'corrupt_jpeg'
                entry['note'] = note
                entry['source_file'] = _relative(source, directory)
                if success:
                    entry['file'] = _relative(destination, output)
                frames.append(entry)
        else:
            warnings.append({
                'code': 'channel_empty', 'severity': 'warning',
                'message': 'No ' + channel + ' samples in one or more export directories.',
                'count': 1,
            })
        return warnings, source_complete

    video = any(c in info['codecs'] for c in ('h264', 'h265'))
    if video and info['first_random_access'] is False:
        warnings.append({
            'code': 'non_random_access_start', 'severity': 'warning',
            'message': 'The exported video stream starts before a random-access frame.',
            'count': 1,
        })
    if video and info['random_access'] == 0:
        warnings.append({
            'code': 'no_random_access_units', 'severity': 'warning',
            'message': 'No random-access video access unit was found in this export.',
            'count': 1,
        })
    if len(info['codecs']) > 1:
        warnings.append({
            'code': 'codec_mismatch', 'severity': 'warning',
            'message': 'The selected channel changes codec across exported segments.',
            'count': len(info['codecs']),
        })
    if not selected:
        return warnings, source_complete
    record_index = 0
    candidate_index = 0
    segment_codec = {}
    segment_recording = {}
    try:
        for row in _iter_jsonl(directory / 'records.jsonl'):
            kind = row.get('type')
            if kind == 'config':
                config = row.get('config')
                value = _config_codec(config, channel)
                segment = row.get('segment')
                if value and isinstance(segment, str):
                    segment_codec[segment] = value
                if (isinstance(config, dict)
                        and isinstance(config.get('recording_id'), str)
                        and isinstance(segment, str)):
                    segment_recording[segment] = config['recording_id']
                continue
            if kind != 'data' or row.get('channel') != channel:
                continue
            index = record_index
            record_index += 1
            random_access = _row_random_access(row)
            code = _codec_for_export_row(row, segment_codec)
            if independent and not _independent_frame(code, random_access):
                continue
            candidate_index += 1
            if candidate_index - 1 not in selected:
                continue
            stamp = _row_stamp(row)
            sequence = _row_sequence(row)
            segment = row.get('segment')
            payload_file = _row_payload_file(row)
            source_file = None
            source = None
            payload = b''
            size = 0
            if payload_file:
                source = _safe_join(directory, payload_file)
                if source is not None:
                    source_file = payload_file
                    size = source.stat().st_size
                    if code in ('h264', 'h265') and size <= 2 * 1024 * 1024:
                        payload = source.read_bytes()
            if code in ('h264', 'h265') and not payload:
                payload = _read_stream_unit(directory, row)
                size = len(payload) if payload else size
            entry = _frame_entry(
                index, stamp, sequence, segment,
                segment_recording.get(segment) or info.get('recording_id'),
                code, random_access, size,
            )
            _augment_frame(entry, row)
            entry['source_file'] = source_file
            if code == 'mjpeg':
                destination = output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1))
                if source is not None:
                    success, size, note = _copy_jpeg(source, destination)
                    status = 'ok' if success else 'corrupt_jpeg'
                    entry['bytes'] = size
                else:
                    status, note = _write_jpeg(payload, destination)
                entry['status'] = status
                entry['note'] = note
                if status == 'ok':
                    entry['file'] = _relative(destination, output)
            elif code in ('h264', 'h265'):
                if not payload:
                    entry['status'] = 'missing_payload'
                    entry['note'] = 'No access-unit bytes were found in the export.'
                elif _annexb_offset(payload) is None:
                    entry['status'] = 'invalid_annexb'
                    entry['note'] = 'The access unit does not start with an Annex B NAL unit.'
                elif random_access is not True:
                    entry['status'] = 'not_independently_decodable'
                    entry['note'] = ('The access unit is not marked random access; decoder '
                                     'output would not correspond to this timestamp.')
                else:
                    destination = output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1))
                    success, status, note = _decode_access_unit(
                        payload, code, destination, output / 'frames', ffmpeg,
                    )
                    entry['status'] = status
                    entry['note'] = note
                    if success:
                        entry['file'] = _relative(destination, output)
            else:
                entry['status'] = 'unsupported_codec'
                entry['note'] = 'No preview decoder is defined for codec ' + str(code) + '.'
            if stamp is None:
                entry['note'] = _append_note(entry['note'], 'Timestamp is missing or invalid; null retained.')
            frames.append(entry)
    except (ValueError, OSError, UnicodeError) as error:
        warnings.append({
            'code': 'input_corrupt_or_incomplete', 'severity': 'error',
            'message': 'The exported index could not be read completely.',
            'detail': str(error), 'count': 1,
        })

    return warnings, source_complete


def _preview_export(paths, kinds, output, count, channel):
    recdirs = []
    for path, kind in zip(paths, kinds):
        if kind == 'export_root':
            recdirs.extend(_recording_dirs(path))
        else:
            recdirs.append(path)
    seen = set()
    unique = []
    for directory in recdirs:
        key = str(directory)
        if key not in seen:
            seen.add(key)
            unique.append(directory)
    recdirs = unique
    if not recdirs:
        raise ValueError('No exported recording directories found')
    frames_dir = output / 'frames'
    frames_dir.mkdir()
    frames = []
    warnings = []
    channels = Counter()
    source_values = []
    ffmpeg = shutil.which('ffmpeg')
    # Sample the whole session, not equal quotas per directory. A browser
    # rollover can leave a very short first volume with no color at all.
    scans = []
    for directory in recdirs:
        info = _scan_export_recording(directory, channel)
        if not info['records']:
            folder = directory / channel
            info['images'] = (_image_files(folder) if folder.is_dir()
                              and not folder.is_symlink() and _inside(directory, folder) else [])
            info['candidates'] = len(info['images'])
        scans.append(info)
    total = sum(info['candidates'] for info in scans)
    independent = total > 0
    if not independent:
        total = sum(info['records'] for info in scans)
    positions = _select_positions(total, count)
    offset = 0
    for directory, info in zip(recdirs, scans):
        end = offset + (info['candidates'] if independent else info['records'])
        selected = {i - offset for i in positions if offset <= i < end}
        offset = end
        local_warnings, source_complete = _preview_export_recording(
            directory, info, output, frames, selected, independent, channel, ffmpeg,
        )
        warnings.extend(local_warnings)
        channels.update(info['channels'])
        source_values.append(source_complete)
    warnings.extend(_status_warnings(frames))
    if not frames:
        warnings.append({
            'code': 'no_previewable_frames', 'severity': 'warning',
            'message': 'No previewable frames were produced from the prior export.',
            'count': 1,
        })
    if source_values and all(value is source_values[0] for value in source_values):
        source_complete = source_values[0]
    else:
        source_complete = None
    for name in CHANNELS:
        channels.setdefault(name, 0)
    result = {
        'valid': None,
        'kind': 'export',
        'validity_scope': 'not_evaluated',
        'output': str(output),
        'inputs': [str(path) for path in paths],
        'channel': channel,
        'requested_count': count,
        'count': len(frames),
        'channels': dict(channels),
        'frames': frames,
        'warnings': _merge_warnings(warnings),
        'source_complete': source_complete,
    }
    return result


# ---------------------------------------------------------------------------
# Ordinary video and JPEG sequence previews


def _clear_first_frames(output):
    for path in output.joinpath('frames').glob('frame-first-*.jpg'):
        try:
            path.unlink()
        except OSError:
            pass


def _preview_one_video(path, output, frames, count, ffmpeg):
    warnings = []
    path = Path(path).resolve()
    probe, warning = _ffprobe(path)
    if warning:
        warnings.append(warning)
    media = {
        'path': str(path), 'kind': 'video',
        'bytes': path.stat().st_size if path.is_file() else 0,
        'probe': probe,
    }
    if count <= 0:
        return media, warnings
    if ffmpeg is None:
        warnings.append({
            'code': 'ffmpeg_unavailable', 'severity': 'warning',
            'message': 'FFmpeg is unavailable; no video frames were extracted.',
            'count': 1,
        })
        return media, warnings
    duration = probe.get('duration_seconds') if isinstance(probe, dict) else None
    if duration and duration > 0:
        # Duration is the end of the last frame, not a seekable timestamp. In
        # particular, a 1 s / 5 fps clip has no frame at or after 0.833 s.
        frame_count = probe['frame_count']
        if frame_count:
            offsets = [math.floor(duration * i * 1e6 / frame_count) / 1e6
                       for i in _select_positions(frame_count, count)]
        else:
            offsets = [duration * i / count for i in range(count)]
        for offset in offsets:
            destination = output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1))
            command = [
                ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file', '-ss', str(offset),
                '-i', str(path), '-frames:v', '1', '-an', '-sn', '-dn',
                '-q:v', '3', '-y', str(destination),
            ]
            try:
                completed = subprocess.run(
                    command, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT,
                    encoding='utf-8', errors='replace',
                )
            except (OSError, subprocess.SubprocessError) as error:
                destination.unlink(missing_ok=True)
                warnings.append({
                    'code': 'decode_failed', 'severity': 'warning',
                    'message': 'FFmpeg could not extract a frame.', 'detail': str(error),
                    'count': 1,
                })
                continue
            if completed.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
                destination.unlink(missing_ok=True)
                detail = (completed.stderr or '').strip().replace('\n', ' ')[:300]
                warnings.append({
                    'code': 'decode_failed', 'severity': 'warning',
                    'message': 'FFmpeg could not extract a frame.', 'detail': detail,
                    'count': 1,
                })
                continue
            entry = _frame_entry(
                len(frames), None, None, None, None, None, None,
                destination.stat().st_size,
            )
            entry.update({
                'file': _relative(destination, output),
                'source_file': str(path),
                'source': 'ffmpeg',
                'offset_seconds': offset,
                'status': 'ok',
                'note': 'Container preview position; no sensor timestamp is fabricated.',
            })
            frames.append(entry)
        return media, warnings

    warnings.append({
        'code': 'duration_unknown', 'severity': 'warning',
        'message': 'Duration is unknown; only the first frames are previewed and no timestamps are inferred.',
        'count': 1,
    })
    pattern = str(output / 'frames' / 'frame-first-%06d.jpg')
    command = [
        ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file', '-i', str(path),
        '-frames:v', str(count), '-an', '-sn', '-dn', '-q:v', '3', '-y', pattern,
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT,
            encoding='utf-8', errors='replace',
        )
    except (OSError, subprocess.SubprocessError) as error:
        _clear_first_frames(output)
        warnings.append({
            'code': 'decode_failed', 'severity': 'warning',
            'message': 'FFmpeg could not extract frames.', 'detail': str(error),
            'count': 1,
        })
        return media, warnings
    if completed.returncode != 0:
        _clear_first_frames(output)
        detail = (completed.stderr or '').strip().replace('\n', ' ')[:300]
        warnings.append({
            'code': 'decode_failed', 'severity': 'warning',
            'message': 'FFmpeg could not extract frames.', 'detail': detail,
            'count': 1,
        })
        return media, warnings
    generated = sorted(
        output.joinpath('frames').glob('frame-first-*.jpg'), key=_natural_key,
    )
    for source in generated:
        # Another duration-less video in this request will use the same FFmpeg pattern.
        source = source.rename(output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1)))
        entry = _frame_entry(
            len(frames), None, None, None, None, None, None,
            source.stat().st_size,
        )
        entry.update({
            'file': _relative(source, output),
            'source_file': str(path),
            'source': 'ffmpeg',
            'offset_seconds': None,
            'status': 'ok',
            'note': 'Duration unknown; first frames only. No timestamps are inferred.',
        })
        frames.append(entry)
    return media, warnings


def _preview_videos(paths, output, count):
    (output / 'frames').mkdir()
    frames = []
    warnings = []
    media = []
    allocations = _allocate(count, len(paths))
    ffmpeg = shutil.which('ffmpeg')
    for path, allocation in zip(paths, allocations):
        item, local_warnings = _preview_one_video(path, output, frames, allocation, ffmpeg)
        media.append(item)
        warnings.extend(local_warnings)
    if not frames:
        warnings.append({
            'code': 'no_previewable_frames', 'severity': 'warning',
            'message': 'No video preview frames were produced.',
            'count': 1,
        })
    result = {
        'valid': None,
        'kind': 'video',
        'validity_scope': 'not_evaluated',
        'output': str(output),
        'inputs': [str(path) for path in paths],
        'channel': None,
        'requested_count': count,
        'count': len(frames),
        'channels': {},
        'media': media,
        'frames': frames,
        'warnings': _merge_warnings(warnings),
        'source_complete': None,
    }
    return result


def _preview_images(paths, output, count):
    (output / 'frames').mkdir()
    files = []
    for path in paths:
        if path.is_file():
            files.append((path, path.parent))
        else:
            files.extend((item, path) for item in _image_files(path))
    positions = set(_select_positions(len(files), count))
    frames = []
    warnings = []
    corrupt = 0
    for index, (source, root) in enumerate(files):
        if index not in positions:
            continue
        destination = output / 'frames' / ('frame-%06d.jpg' % (len(frames) + 1))
        success, size, note = _copy_jpeg(source, destination)
        if not success:
            corrupt += 1
        entry = _frame_entry(
            index, None, None, None, None, 'mjpeg', None, size,
        )
        entry['status'] = 'ok' if success else 'corrupt_jpeg'
        entry['note'] = note
        entry['source_file'] = _relative(source, root)
        if success:
            entry['file'] = _relative(destination, output)
        frames.append(entry)
    if corrupt:
        warnings.append({
            'code': 'corrupt_jpeg', 'severity': 'error',
            'message': 'Some JPEG sequence files were malformed and were not written.',
            'count': corrupt,
        })
    if frames:
        warnings.append({
            'code': 'timestamps_unavailable', 'severity': 'info',
            'message': 'JPEG sequence files carry no recording timestamps; timestamps remain null.',
            'count': len(frames),
        })
    if not frames:
        warnings.append({
            'code': 'no_previewable_frames', 'severity': 'warning',
            'message': 'No JPEG preview frames were produced.',
            'count': 1,
        })
    result = {
        'valid': None,
        'kind': 'jpeg_sequence',
        'validity_scope': 'not_evaluated',
        'output': str(output),
        'inputs': [str(path) for path in paths],
        'channel': None,
        'requested_count': count,
        'count': len(frames),
        'channels': {},
        'frames': frames,
        'warnings': _merge_warnings(warnings),
        'source_complete': None,
    }
    return result


# ---------------------------------------------------------------------------
# Public preview


def preview(inputs, output, count=6, channel='color'):
    """Write bounded representative preview frames to a new output directory."""
    paths, kinds = _classified(inputs)
    requested = count
    effective = _validate_preview(requested, channel)
    destination = _validate_output(output)
    if all(kind == 'recording' for kind in kinds):
        handler = lambda: _preview_raw(paths, destination, effective, channel)
    elif all(kind in ('export_root', 'export_recording') for kind in kinds):
        handler = lambda: _preview_export(paths, kinds, destination, effective, channel)
    elif all(kind == 'video' for kind in kinds):
        handler = lambda: _preview_videos(paths, destination, effective)
    elif all(kind == 'jpeg_sequence' for kind in kinds):
        handler = lambda: _preview_images(paths, destination, effective)
    else:
        raise ValueError('Inputs mix recording, prior export and media sources')
    destination.mkdir(parents=True, exist_ok=False)
    result = handler()
    if effective != requested:
        result['requested_count'] = requested
        result['warnings'] = _merge_warnings(result.get('warnings', []) + [{
            'code': 'count_capped',
            'severity': 'info',
            'message': 'Preview count is capped at %d frames.' % MAX_PREVIEW_COUNT,
            'count': 1,
        }])
    result['written_count'] = sum(frame['status'] == 'ok' for frame in result['frames'])
    _write_json(destination / 'preview.json', result)
    return result


__all__ = ['inspect', 'export', 'preview']
