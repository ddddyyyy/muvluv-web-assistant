"""Use Playwright's bundled Node so tests do not depend on a global Node install."""
from pathlib import Path
import subprocess
import sys
import playwright

node = Path(playwright.__file__).with_name('driver') / ('node.exe' if sys.platform == 'win32' else 'node')
root = Path(__file__).resolve().parents[1]
subprocess.run([str(node), '--test', str(root / 'extension/tests/extension.test.cjs')], cwd=root, check=True)
