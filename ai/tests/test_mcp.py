"""Exercise the optional MCP through the real stdio client, without a board."""
import asyncio
import csv
import importlib.util
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

from test_recording import fixture

mcp_spec = importlib.util.find_spec('mcp')
if mcp_spec and mcp_spec.origin:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
else:
    ClientSession = None

SERVER = Path(__file__).resolve().parents[1] / 'mcp/server.py'


@unittest.skipIf(ClientSession is None, 'Install mcp/requirements.txt to check stdio')
class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_workspace_boundaries_and_disabled_device(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / 'project'
            project.mkdir()
            for name, data in fixture(channel='color').items():
                source = project / 'capture' / name
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(data)
            with (project / 'odometry.csv').open('w', newline='', encoding='utf8') as file:
                rows = csv.writer(file)
                rows.writerow(['segment', 'source_epoch', 'seq', 'stamp_sec', 'stamp_nanosec', 'data_json'])
                for i in (1, 2):
                    rows.writerow(['1', 5, i, i, 0, json.dumps({'pose': {
                        'position': dict(x=i, y=1, z=0), 'orientation': dict(x=0, y=0, z=0, w=1)}})])
            params = StdioServerParameters(command=sys.executable, args=[str(SERVER), '--workspace', str(project)],
                                           env={'PYTHONPATH': str(Path(sys.modules['mcp'].__file__).resolve().parents[1])})
            async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
                await session.initialize()
                for tool, args, message in [
                    ('neo_device_info', {}, 'Device access disabled'),
                    ('neo_device_capture', {'channel': 'imu'}, 'Device access disabled'),
                    ('neo_device_record', {'action': 'start', 'channels': ['imu'], 'confirm': True}, 'disabled'),
                    ('neo_recording_inspect', {'inputs': ['../']}, 'inside the selected workspace'),
                    ('neo_recording_export', {'inputs': ['capture'], 'output': '../outside'}, 'inside the selected workspace'),
                    ('neo_job', {'job_id': 'unknown'}, 'Unknown or already collected'),
                ]:
                    failure = await session.call_tool(tool, args)
                    self.assertTrue(failure.isError, failure)
                    self.assertIn(message, failure.content[0].text)
                self.assertFalse((root / 'outside').exists())
                async def call(tool, **kwargs):
                    response = await session.call_tool(tool, kwargs)
                    self.assertFalse(response.isError, response)
                    return response.structuredContent
                report = await call('neo_recording_inspect', inputs=['capture'])
                self.assertEqual(report['channels']['color'], 3)
                task = await call('neo_recording_export', inputs=['capture'], output='out', background=True)
                await call('neo_runtime_info')
                for _ in range(100):
                    state = await call('neo_job', job_id=task['job_id'])
                    if state['state'] != 'running':
                        break
                    await asyncio.sleep(0.05)
                self.assertEqual(state['state'], 'completed', state)
                self.assertEqual(state['result']['channels'], report['channels'])
                outside = root / 'not-approved'
                outside.mkdir()
                for name, data in fixture(identifier='b'*32, channel='color').items():
                    target = outside / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                link = project / 'capture/linked-recording'
                if sys.platform == 'win32':
                    subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                                   capture_output=True, check=True)
                else:
                    link.symlink_to(outside, target_is_directory=True)
                try:
                    for name, args in [
                        ('neo_recording_inspect', {'inputs': ['capture']}),
                        ('neo_recording_export', {'inputs': ['capture'], 'output': 'denied-export'}),
                        ('neo_recording_preview', {'inputs': ['capture'], 'output': 'denied-preview'}),
                    ]:
                        denied = await session.call_tool(name, args)
                        self.assertTrue(denied.isError)
                        self.assertIn('Redirected path', denied.content[0].text)
                    background = await call('neo_recording_export', inputs=['capture'], output='denied-background', background=True)
                    for _ in range(100):
                        denied = await call('neo_job', job_id=background['job_id'])
                        if denied['state'] != 'running':
                            break
                        await asyncio.sleep(.05)
                    self.assertEqual(denied['state'], 'failed')
                    self.assertIn('Redirected path', denied['result']['error'])
                    self.assertFalse(any(project.glob('denied-*')))
                finally:
                    os.rmdir(link) if sys.platform == 'win32' else link.unlink()
                sample = await call('neo_recording_preview', inputs=['out'], channel='color', count=1, output='images')
                frame = sample['frames'][0]
                self.assertEqual(frame['timestamp'], {'sec': 12, 'nanosec': 2})
                self.assertEqual((project / 'images' / frame['file']).read_bytes(), b'\xff\xd8\x02\xff\xd9')
                for name, content in fixture(identifier='b'*32, channel='gray').items():
                    target = project / 'first' / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                await call('neo_recording_export', inputs=['first', 'capture'], output='combined')
                combined = await call('neo_recording_preview', inputs=['combined'], channel='color', count=3, output='full')
                self.assertEqual(combined['written_count'], 3)
                self.assertEqual([f['sequence'] for f in combined['frames']], ['1', '2', '3'])
                self.assertEqual((project / 'full' / combined['frames'][-1]['file']).read_bytes(), b'\xff\xd8\x03\xff\xd9')
                track = await call('neo_recording_preview', inputs=['odometry.csv'], channel='trajectory', output='map')
                self.assertEqual(track['recordings'][0]['valid_poses'], 2)
                self.assertEqual(track['totals']['valid_poses'], 2)
                self.assertEqual(track['totals']['samples']['odometry'], 2)
                path = project / 'map' / track['files']['trajectory_svgs'][0]
                self.assertIn('1.00 m', path.read_text(encoding='utf8'))
