"""Build a native portable bundle and archive only the allowlisted distribution."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zipfile
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from muvluv_assistant import __version__


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--package-only', action='store_true')
    args = parser.parse_args()
    tag = __import__('os').environ.get('RELEASE_TAG', '')
    if tag and tag != f'v{__version__}':
        raise SystemExit(f'Tag must match application version v{__version__}')
    if not (ROOT / 'extension/manifest.json').is_file():
        raise SystemExit('Initialize extension first: git submodule update --init --recursive')
    if not args.package_only:
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', str(ROOT / 'release.spec')], cwd=ROOT, check=True)
    folder = ROOT / 'dist/muvluv-assistant'
    if not folder.is_dir():
        raise SystemExit('Missing native build in dist/muvluv-assistant')
    for name in ['LICENSE', 'README.md', 'docs', 'open-gui.cmd', 'open-game.cmd', 'open-gui.sh', 'open-game.sh']:
        src, dst = ROOT / name, folder / name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
    for name in ['open-gui.sh', 'open-game.sh']:
        (folder / name).chmod(0o755)
    (folder / 'build-info.json').write_text(json.dumps({'version': __version__, 'platform': sys.platform,
        'architecture': platform.machine(), 'python': platform.python_version()}, indent=2), encoding='utf-8')
    system = {'win32': 'windows', 'linux': 'linux', 'darwin': 'macos'}[sys.platform]
    arch = {'amd64': 'x64', 'x86_64': 'x64', 'aarch64': 'arm64'}.get(platform.machine().lower(), platform.machine().lower())
    stem = f'muvluv-assistant-v{__version__}-{system}-{arch}'
    if sys.platform == 'win32':
        archive = ROOT / 'dist' / f'{stem}.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            for path in sorted(folder.rglob('*')):
                if path.is_file():
                    output.write(path, path.relative_to(folder.parent))
    else:
        archive = ROOT / 'dist' / f'{stem}.tar.gz'
        with tarfile.open(archive, 'w:gz') as output:
            output.add(folder, arcname=folder.name)
    with archive.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    archive.with_name(archive.name + '.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(archive.name)


if __name__ == '__main__':
    main()
