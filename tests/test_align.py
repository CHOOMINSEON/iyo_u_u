import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which('node'), reason='node 없음')
def test_align_math():
    script = Path(__file__).parent / 'js' / 'align.test.js'
    done = subprocess.run(['node', str(script)], capture_output=True, text=True, encoding='utf-8')
    assert done.returncode == 0, done.stdout + done.stderr
