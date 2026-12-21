from pathlib import Path
import sys


project_root = Path(SPEC).resolve().parent
datas = [
    (str(project_root / "assets" / "app_icon.ico"), "assets"),
    (str(project_root / "assets" / "app_icon.png"), "assets"),
    (str(project_root / "assets" / "splash.png"), "assets"),
    (str(project_root / "licenses"), "licenses"),
    (str(project_root / "THIRD_PARTY_NOTICES.txt"), "."),
]

a = Analysis(
    [str(project_root / "run_pixelpipe.py")],
    pathex=[str(project_root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.Qt3DAnimation",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DExtras",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DRender",
        "PySide6.QtBluetooth",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtLocation",
        "PySide6.QtMultimedia",
        "PySide6.QtNfc",
        "PySide6.QtPdf",
        "PySide6.QtPositioning",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtSensors",
        "PySide6.QtSerialBus",
        "PySide6.QtSql",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebView",
    ],
    noarchive=False,
    optimize=1,
)

if sys.platform == "win32":
    # Qt uses Windows' built-in ICU. A developer tool's PATH (for example
    # Poppler) can cause PyInstaller to collect an incompatible ICU instead.
    windows_icu = {"icu.dll", "icuuc.dll", "icuin.dll"}
    a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in windows_icu]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PixelPipeEncoder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project_root / "assets" / ("app_icon.icns" if sys.platform == "darwin" else "app_icon.ico")),
    version=str(project_root / "installer" / "version_info.txt") if sys.platform == "win32" else None,
)

helper = Analysis(
    [str(project_root / "run_pixelpipe_mcp.py")],
    pathex=[str(project_root / "src")],
    optimize=1,
)

if sys.platform == "win32":
    helper.binaries = [
        entry for entry in helper.binaries if Path(entry[0]).name.lower() not in windows_icu
    ]

helper_exe = EXE(
    PYZ(helper.pure, name=str(Path(workpath) / "PixelPipeMCP.pyz")),
    helper.scripts,
    [],
    exclude_binaries=True,
    name="PixelPipeMCP",
    console=True,
    strip=False,
)

coll = COLLECT(
    exe,
    helper_exe,
    a.binaries,
    a.datas,
    helper.binaries,
    helper.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="PixelPipeEncoder",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="PixelPipe Encoder.app",
        icon=str(project_root / "assets" / "app_icon.icns"),
        bundle_identifier="com.pixelpipe.encoder",
        info_plist={
            "CFBundleShortVersionString": "0.4.0",
            "CFBundleVersion": "4",
            "LSMinimumSystemVersion": "13.0",
            "NSHighResolutionCapable": True,
        },
    )
