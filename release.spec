import sys
# Build with python -m PyInstaller release.spec
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata, collect_data_files

root = Path(SPECPATH)
# Allowlist extension runtime assets; never package its .git, diagnostics or tests.
extension = root / 'extension'
files = [(str(root / 'muvluv_assistant/assets'), 'muvluv_assistant/assets')]
for path in extension.rglob('*'):
    rel = path.relative_to(extension)
    if path.is_file() and (len(rel.parts) == 1 and path.suffix in {'.js', '.html', '.css', '.json', '.md', '.jpg', '.png', '.webp', '.svg', '.txt'}
                           or rel.parts[0] in {'icons', '_locales'}):
        files.append((str(path), str(Path('extension') / rel.parent)))
for package in ('playwright', 'numpy', 'opencv-python-headless', 'psutil', 'PySide6-Essentials'):
    files += copy_metadata(package)
files += collect_data_files('rapidocr')
files += copy_metadata('rapidocr') + copy_metadata('onnxruntime')
a = Analysis([str(root / 'scripts/entry.py')], pathex=[str(root)], datas=files,
             hiddenimports=['unittest.mock', 'rapidocr.inference_engine.onnxruntime', 'onnxruntime'], excludes=['tkinter', 'matplotlib', 'IPython'])
pyz = PYZ(a.pure)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='muvluv-assistant', console=True,
          icon=str(root / 'muvluv_assistant/assets/gui/meru.ico'))
executables = [cli]
if sys.platform == 'win32':
    executables.append(EXE(pyz, a.scripts, [], exclude_binaries=True, name='muvluv-assistant-gui',
                           console=False, icon=str(root / 'muvluv_assistant/assets/gui/meru.ico')))
coll = COLLECT(*executables, a.binaries, a.datas, name='muvluv-assistant')
