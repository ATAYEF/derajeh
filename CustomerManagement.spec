# -*- mode: python ; coding: utf-8 -*-
datas = [('UI', 'UI')]
hiddenimports = ['uvicorn.logging', 'uvicorn.loops.asyncio', 'uvicorn.protocols.http.h11_impl', 'uvicorn.lifespan.on']


a = Analysis(
    ['run.py'],
    pathex=[],
    datas=datas,
    module_collection_mode={'Backend': 'py'},
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'pytest', 'tests', 'test', 'numpy', 'scipy', 'PIL', 'cryptography', 'openpyxl', 'et_xmlfile',
              'watchfiles', 'winloop', 'httptools', 'websockets', 'setuptools', 'distutils', 'tzdata',
              'fastapi', 'pydantic', 'pydantic_core'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CustomerManagement',
    icon='tools/CustomerManagement.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='CustomerManagement',
)
