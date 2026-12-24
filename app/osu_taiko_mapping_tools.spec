# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


strain_dir = Path(SPECPATH) / 'strain_helper'
if not (strain_dir / 'StrainHelper.exe').is_file() or not (strain_dir / 'licenses' / 'packages.json').is_file():
    raise SystemExit('Build Strain Helper with tools/strain_helper/build.ps1 before packaging the app.')

# Keep the self-contained .NET publish directory and its notices together.
# The helper runs in its own process and supplies its own DLLs.
strain_files = Tree(str(strain_dir), prefix='strain_helper', excludes=['*.pdb'])

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[('bass\\bass.dll', 'bass'), ('bass\\bassmix.dll', 'bass'), ('bass\\bass_fx.dll', 'bass')],
    datas=[('icon.png', '.'), ('mpv', 'mpv'), ('tick1.wav', '.'), ('tick2.wav', '.'), ('bass\\bass.txt', 'bass'), ('bass\\bassmix.txt', 'bass'), ('bass\\bass_fx.txt', 'bass')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    strain_files,
    [],
    name='osu_taiko_mapping_tools',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
