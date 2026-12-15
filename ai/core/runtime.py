"""On-demand local capability inventory. Never installs or starts a renderer."""
import importlib.util
import os
from pathlib import Path
import platform
import shutil
import subprocess

from . import ROOT


def info(workspace: str = '.') -> dict:
    tools = {name: shutil.which(name) for name in (
        'ffmpeg', 'ffprobe', 'colmap', 'blender', 'sculta', 'brush', 'nvidia-smi')}
    packages = {name: importlib.util.find_spec(name) is not None
                for name in ('numpy', 'cv2', 'pycolmap', 'torch', 'gsplat')}
    result = {
        'version': (ROOT / 'VERSION').read_text().strip(),
        'platform': platform.system(), 'machine': platform.machine(),
        'python': platform.python_version(), 'logical_cpus': os.cpu_count(),
        'free_disk_bytes': shutil.disk_usage(workspace).free,
        'tools_on_path': tools, 'python_modules': packages,
        'nvidia_gpus': None, 'available_memory_bytes': None,
    }
    if importlib.util.find_spec('psutil'):
        import psutil
        result['available_memory_bytes'] = psutil.virtual_memory().available
    if tools['nvidia-smi']:
        try:
            sample = subprocess.run([tools['nvidia-smi'], '--query-gpu=name,memory.total,memory.free',
                                     '--format=csv,noheader,nounits'], timeout=4, capture_output=True,
                                    encoding='utf8', errors='replace', check=True)
            devices = []
            for line in sample.stdout.splitlines():
                name, total, free = line.rsplit(',', 2)
                devices.append({'name': name, 'total_mib': int(total), 'free_mib': int(free)})
            result['nvidia_gpus'] = devices
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            result['gpu_warning'] = str(exc)
    return result
