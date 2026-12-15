"""RoboBaton Neo helpers. Loading a module never opens a device or starts a service."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / 'sdk'
if not SDK.is_dir():
    SDK = ROOT.parent / 'source' / '_sdk' / 'SDK'
for component in ('recording', 'python'):
    location = SDK / component
    if not location.is_dir():
        raise ImportError('Missing Neo client SDK. Extract the complete AI Toolkit ZIP before use.')
    sys.path.insert(0, str(location))
