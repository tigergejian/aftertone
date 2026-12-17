from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


project = Path(SPECPATH).parent
build = project / ".build"

# Keep the same Python modules and browser files inside the desktop application.
analysis = Analysis(
    [str(project / "desktop.py")],
    pathex=[str(project)],
    binaries=[(str(build / "native" / "AftertoneSave"), "native")],
    datas=[(str(project / "ui"), "ui")] + collect_data_files("webview"),
    hiddenimports=["webview.platforms.cocoa"],
    excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "gi"],
    noarchive=False,
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Aftertone",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    target_arch="arm64",
)
files = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="Aftertone",
)
application = BUNDLE(
    files,
    name="Aftertone.app",
    icon=str(build / "Aftertone.icns"),
    bundle_identifier="ch.ethz.team26.aftertone",
    version="1.0.0",
    info_plist={
        "CFBundleDisplayName": "Aftertone",
        "CFBundleShortVersionString": "1.0.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "14.0",
        "LSMultipleInstancesProhibited": True,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    },
)
