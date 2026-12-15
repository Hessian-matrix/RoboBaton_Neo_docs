"""Bounded, read-only pose subscription. VIO must already be tracking."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.device import capture

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('address', help='Explicit Neo HTTP origin')
    parser.add_argument('--count', type=int, default=3)
    args = parser.parse_args()
    response = capture(args.address, 'odometry', args.count)
    for sample in response['samples']:
        print(json.dumps({'header': sample['header'], 'world_from_imu': sample['pose'],
                          'confidence': sample['confidence']}))
    if not response['ok']:
        sys.exit(response['error'])
