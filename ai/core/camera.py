"""Read the recorded DS lens, never the configuration of a different device."""
from __future__ import annotations

import json
import math
from pathlib import Path

from robobaton_sdk.calibration import NOISE, validate


def read_mono(path: Path) -> dict:
    """Convert Neo's mono.conf (IMU from camera) to public camera-from-IMU fields."""
    fields = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.partition('#')[0].strip()
        if not line:
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        if not separator or not key or key in fields:
            raise ValueError('Invalid or duplicate mono.conf field: ' + key)
        fields[key] = value.strip()
    if (fields.get('cam0_camera_model') != 'double-sphere'
            or fields.get('cam0_distortion_model') != 'ds'):
        raise ValueError('Expected Neo Double Sphere calibration')

    def numbers(key):
        return [float(value) for value in fields[key].split(',')]

    try:
        fx, fy, cx, cy = numbers('cam0_intrinsics_fx_fy_cx_cy')
        xi, alpha, *reserved = numbers('cam0_distortion_coefficients')
        if any(reserved):
            raise ValueError('Unexpected extra distortion coefficients')
        matrix = numbers('cam0_camera_T_BS_row_major')
        if len(matrix) != 16 or not all(map(math.isfinite, matrix)) or matrix[12:] != [0, 0, 0, 1]:
            raise ValueError('Expected a finite 4x4 camera_T_BS transform')
        # For p_imu = R p_cam + t the inverse is [R^T | -R^T t].
        inverse = []
        for column in range(3):
            row = matrix[column:12:4]
            inverse.append([*row, -sum(a * b for a, b in zip(row, matrix[3:12:4]))])
        inverse.append([0, 0, 0, 1])
        return validate({
            'camera': {'model': 'ds', 'width': int(fields['cam0_width']), 'height': int(fields['cam0_height']),
                       'intrinsics': dict(fx=fx, fy=fy, cx=cx, cy=cy, xi=xi, alpha=alpha)},
            'T_cam_imu': inverse,
            'camera_imu_time_offset_s': float(fields['camera_imu_time_offset_s']),
            # The public Neo v2 calibration schema defines these noise values at 200 Hz.
            'imu': {'sample_rate_hz': 200, **{key: float(fields[key]) for key in NOISE}},
        })
    except KeyError as error:
        raise ValueError(f'Missing mono.conf field: {error.args[0]}') from error


def recorded_calibration(directory: Path) -> dict:
    path = directory / 'calibration.json'
    if path.is_file():
        return validate(json.loads(path.read_text(encoding='utf-8-sig')))
    return read_mono(directory / 'mono.conf')
