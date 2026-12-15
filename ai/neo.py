"""Explicit entry point. Device control, external downloads and MCP are never implicit."""
import argparse
import http.client
import json
import sys
import tarfile
import zipfile

from core import ROOT, device, recording, runtime, spatial


def parser():
    cli = argparse.ArgumentParser(description='RoboBaton Neo AI Toolkit · local tools')
    cli.add_argument('--version', action='version', version=(ROOT / 'VERSION').read_text().strip())
    commands = cli.add_subparsers(dest='command', required=True)

    def command(name, handler, help_text):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(handler=handler)
        return sub

    def output(sub):
        sub.add_argument('-o', '--output', required=True, help='New directory; must not exist')

    sub = command('runtime', runtime.info, 'Inspect tools on PATH, available disk and GPU information')
    sub.add_argument('--workspace', default='.')
    sub = command('info', device.info, 'Read device status; never changes configuration')
    sub.add_argument('address')
    sub.add_argument('--section', choices=['status', 'recording', 'calibration', 'color', 'gray', 'gray_jpeg', 'version'], default='status')
    sub = command('capture', device.capture, 'Read a bounded number of sensor samples or image units')
    sub.add_argument('address')
    sub.add_argument('channel', choices=['imu', 'odometry', 'gray', 'gray_jpeg', 'color'])
    sub.add_argument('--count', type=int, default=1)
    sub.add_argument('-o', '--output', help='New directory for image channels only')
    sub = command('record', device.record, 'Read status or explicitly start/stop TF recording')
    sub.add_argument('address')
    sub.add_argument('action', choices=['status', 'check', 'start', 'stop'])
    sub.add_argument('--channels', nargs='+', choices=['imu', 'odometry', 'gray', 'color'])
    sub.add_argument('--recording-id')
    sub.add_argument('--confirm', action='store_true', help='Only after the user authorizes this change')

    for name, fn, summary in [
        ('inspect', recording.inspect, 'Read a recording and report available channels and integrity'),
        ('export', recording.export, 'Export a recording without modifying the inputs'),
        ('preview', recording.preview, 'Sample representative local frames'),
        ('artifacts', spatial.artifacts, 'Index and hash existing deliverables'),
    ]:
        sub = command(name, fn, summary)
        sub.add_argument('inputs', nargs='+')
        if name != 'inspect':
            output(sub)
        if name == 'preview':
            sub.add_argument('--count', type=int, default=6)
            sub.add_argument('--channel', choices=['color', 'gray'], default='color')
    sub = command('spatial', spatial.analyze, 'Analyze an SDK export or odometry.csv; no invented poses')
    sub.add_argument('source')
    output(sub)
    sub = command('view', build_view, 'Create a self-contained, offline viewer for an embedded GLB')
    sub.add_argument('source')
    output(sub)
    return cli


def build_view(source, output):
    from core.viewer import build
    return build(source, output)


def main():
    args = vars(parser().parse_args())
    handler = args.pop('handler')
    args.pop('command')
    try:
        result = handler(**args)
        if handler is spatial.analyze:
            # Keep the complete track on disk, not in the agent's context.
            result = {'output': args['output'], 'files': result['files'], 'totals': result['totals'], 'recordings': [
                {'name': rec['name'], 'samples': {key: data['samples'] for key, data in rec['channels'].items()},
                 'valid_poses': rec['trajectory']['valid_pose_rows'], 'continuity': rec['continuity'],
                 'next_steps': rec['next_steps']} for rec in result['recordings']]}
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 2 if result.get('valid') is False or result.get('ok') is False else 0
    except (OSError, ValueError, RuntimeError, http.client.HTTPException, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    sys.stderr.reconfigure(encoding='utf8')
    sys.exit(main())
