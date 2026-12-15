"""Host isolation, existing installations, and one-skill-only installs."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from install import ROOT, SKILLS, install


class ManualInstallTests(unittest.TestCase):
    def test_single_skill_shared_between_codex_and_omp(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            for mode in ('preview', 'check'):
                self.assertEqual(install('codex', home, ['neo-data'], mode)['skills'][0]['state'], 'missing')
                self.assertEqual(list(home.iterdir()), [])
            install('codex', home, ['neo-data'], 'install')
            target = home / '.agents/skills/neo-data'
            self.assertEqual(list(target.parent.iterdir()), [target])
            self.assertIn(ROOT.as_posix(), (target / 'SKILL.md').read_text(encoding='utf8'))
            self.assertEqual(install('omp', home, ['neo-data'], 'check')['skills'][0]['state'], 'installed')
            self.assertFalse((home / '.claude').exists())

    def test_redirected_ancestor_does_not_write_outside_selected_home(self):
        for parent in ('.agents', '.agents/skills'):
            with self.subTest(parent=parent), tempfile.TemporaryDirectory() as temp:
                home = Path(temp) / 'home'
                outside = Path(temp) / 'outside'
                outside.mkdir()
                link = home / parent
                link.parent.mkdir(parents=True)
                if sys.platform == 'win32':
                    subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                                   capture_output=True, check=True)
                else:
                    link.symlink_to(outside, target_is_directory=True)
                for mode in ('check', 'preview', 'install'):
                    with self.assertRaisesRegex(ValueError, 'redirected skill parent'):
                        install('omp', home, ['neo-data'], mode)
                    self.assertEqual(list(outside.iterdir()), [])

    def test_existing_custom_skill_kept_without_partial_install(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            target = home / '.claude/skills/neo-spatial'
            target.mkdir(parents=True)
            user = target / 'SKILL.md'
            user.write_text('personal instructions', encoding='utf8')
            with self.assertRaises(ValueError):
                install('claude', home, SKILLS, 'install')
            self.assertEqual(user.read_text(encoding='utf8'), 'personal instructions')
            self.assertEqual(list(target.parent.iterdir()), [target])
