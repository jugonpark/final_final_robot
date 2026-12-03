"""Run the browser voice controller against deterministic browser device adapters."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class VoiceAssetsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is required for executable voice checks')
    def test_voice_browser_lifecycle_and_speech(self):
        result = subprocess.run(['node', 'tests/voice_browser_harness.js'], cwd=ROOT,
                                capture_output=True, text=True, encoding='utf-8', timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
