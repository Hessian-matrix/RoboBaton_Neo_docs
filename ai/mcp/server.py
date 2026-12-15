"""RoboBaton Neo: run only when explicitly requested by a local stdio client."""
import argparse
from contextlib import asynccontextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any, Literal
import uuid

from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import ROOT, device, recording, runtime, spatial


class Jobs:
    """Only this session's SDK exports may be started, inspected or cancelled."""
    def __init__(self):
        self.jobs = {}

    def start(self, inputs, output):
        if len(self.jobs) >= 4:
            raise ValueError('Collect completed jobs before starting another export')
        report = tempfile.TemporaryFile()
        try:
            proc = subprocess.Popen([sys.executable, '-X', 'utf8', str(ROOT / 'neo.py'),
                                     'export', *inputs, '--output', output],
                                    stdin=subprocess.DEVNULL, stdout=report, stderr=subprocess.STDOUT)
        except OSError:
            report.close()
            raise
        key = uuid.uuid4().hex
        self.jobs[key] = proc, report, output
        return {'job_id': key, 'state': 'running', 'output': output}

    def collect(self, job_id, cancel=False):
        if job_id not in self.jobs:
            raise ValueError('Unknown or already collected job in this server session')
        proc, report, output = self.jobs[job_id]
        result = {'job_id': job_id, 'output': output}
        if proc.poll() is None:
            if not cancel:
                return {**result, 'state': 'running'}
            proc.kill()
            proc.wait()
            report.close()
            del self.jobs[job_id]
            return {**result, 'state': 'cancelled', 'warning': 'Discard partial output; use a fresh directory.'}
        del self.jobs[job_id]
        with report:
            report.seek(0)
            text = report.read().decode('utf8', errors='replace')
        try:
            response = json.loads(text)
        except json.JSONDecodeError:
            response = {'error': text[-1024:] or 'Export exited without a report'}
        state = 'completed' if proc.returncode == 0 else ('incomplete' if response.get('valid') is False else 'failed')
        return {**result, 'state': state, 'result': response}

    def close(self):
        for key in list(self.jobs):
            self.collect(key, cancel=True)


def create_server(workspace: Path, address: str | None, allow_recording: bool):
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError('Select an existing project directory')
    jobs = Jobs()

    @asynccontextmanager
    async def lifetime(_):
        try:
            yield None
        finally:
            jobs.close()

    server = FastMCP('robobaton-neo', lifespan=lifetime, log_level='WARNING',
                     instructions='Local project only. Use on explicit request. Do not upload frames.')

    def local(name: str, *, new=False) -> str:
        path = workspace / name
        if not name or not path.resolve().is_relative_to(workspace) or path.is_symlink():
            raise ValueError('Path must stay inside the selected workspace')
        if new and path.exists():
            raise FileExistsError('Choose a new output directory')
        return str(path.resolve(strict=not new))

    def sources(inputs):
        if not inputs:
            raise ValueError('Supply at least one recording path')
        return [local(item) for item in inputs]

    def endpoint():
        if not address:
            raise ValueError('Device access disabled. Restart with --device and a user-approved origin.')
        return address

    @server.tool()
    def neo_device_info(section: Literal['status', 'calibration', 'recording', 'color', 'gray', 'gray_jpeg', 'version'] = 'status') -> dict[str, Any]:
        """Read the configured device, without changing VIO, recording or calibration."""
        return device.info(endpoint(), section)

    @server.tool()
    def neo_device_capture(channel: Literal['imu', 'odometry', 'gray', 'gray_jpeg', 'color'],
                           count: int = 1, output: str | None = None) -> dict[str, Any]:
        """Sample a named live stream. Image channels require a new local output folder; no image bytes returned."""
        return device.capture(endpoint(), channel, count, local(output, new=True) if output is not None else None)

    @server.tool()
    def neo_device_record(action: Literal['status', 'check', 'start', 'stop'] = 'status',
                          channels: list[str] | None = None, recording_id: str | None = None,
                          confirm: StrictBool = False) -> dict[str, Any]:
        """Read TF status or preflight. Start/stop need explicit human authorization and --allow-recording."""
        if action in ('start', 'stop') and not allow_recording:
            raise ValueError('Recording changes are disabled for this session')
        return device.record(endpoint(), action, channels, recording_id, confirm)

    @server.tool()
    def neo_recording_inspect(inputs: list[str]) -> dict[str, Any]:
        """Read local recording(s) and summarize channels and known integrity issues; unknown is not complete."""
        return recording.inspect(sources(inputs))

    @server.tool()
    def neo_recording_export(inputs: list[str], output: str, background: bool = False) -> dict[str, Any]:
        """Export into a new local folder. For long recordings use background and collect the job in this session."""
        files, destination = sources(inputs), local(output, new=True)
        if background:
            return jobs.start(files, destination)
        return recording.export(files, destination)

    @server.tool()
    def neo_recording_preview(inputs: list[str], output: str, count: int = 6,
                              channel: Literal['color', 'gray', 'trajectory'] = 'color') -> dict[str, Any]:
        """Sample across volumes; written_count counts files, not attempts. For trajectory supply one SDK export or odometry.csv. No pixels or full tracks."""
        files, destination = sources(inputs), local(output, new=True)
        if channel != 'trajectory':
            return recording.preview(files, destination, count, channel)
        if len(files) != 1:
            raise ValueError('Trajectory preview expects one export or odometry.csv')
        result = spatial.analyze(files[0], destination)
        return {'output': destination, 'files': result['files'], 'totals': result['totals'], 'recordings': [
            {'name': row['name'], 'valid_poses': row['trajectory']['valid_pose_rows'],
             'reason': row['trajectory']['reason'], 'continuity': row['continuity']['trajectory']}
            for row in result['recordings']]}

    @server.tool()
    def neo_runtime_info() -> dict[str, Any]:
        """Report local tool availability and working space, not a guarantee of GPU compatibility."""
        return runtime.info(str(workspace))

    @server.tool()
    def neo_job(job_id: str, action: Literal['status', 'cancel'] = 'status') -> dict[str, Any]:
        """Get a running job, collect its final result once, or cancel this server's own background export."""
        return jobs.collect(job_id, cancel=action == 'cancel')

    return server


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', required=True, type=Path, help='Existing folder containing user-approved data')
    p.add_argument('--device', help='Optional single HTTP(S) Neo origin, disabled by default')
    p.add_argument('--allow-recording', action='store_true', help='Allow separately confirmed start and stop')
    args = p.parse_args()
    if args.allow_recording and not args.device:
        p.error('--allow-recording requires --device')
    create_server(args.workspace, args.device, args.allow_recording).run(transport='stdio')


if __name__ == '__main__':
    main()
