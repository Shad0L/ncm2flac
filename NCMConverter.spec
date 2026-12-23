from pathlib import Path
import sys

import imageio_ffmpeg


project = Path(SPECPATH)
ffmpeg_directory = Path(imageio_ffmpeg.__file__).with_name("binaries")
if sys.platform == "win32":
    ffmpeg_pattern = "ffmpeg-win-*.exe"
elif sys.platform == "darwin":
    ffmpeg_pattern = "ffmpeg-macos-*"
else:
    raise SystemExit("This spec supports Windows and macOS.")

ffmpeg_binaries = sorted(ffmpeg_directory.glob(ffmpeg_pattern))
if len(ffmpeg_binaries) != 1:
    raise SystemExit("Install the platform-specific imageio-ffmpeg wheel before building the app.")

analysis = Analysis(
    [str(project / "app.py")],
    binaries=[(str(ffmpeg_binaries[0]), "imageio_ffmpeg/binaries")],
    hiddenimports=["imageio_ffmpeg.binaries"],
)
archive = PYZ(analysis.pure)
if sys.platform == "win32":
    launcher = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas,
                   name="NCMConverter", console=False, upx=False)
else:
    launcher = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="NCMConverter",
                   console=False, upx=False)
    files = COLLECT(launcher, analysis.binaries, analysis.datas, upx=False, name="NCMConverter")
    app = BUNDLE(files, name="NCM 音频转换器.app", bundle_identifier="local.ncm.converter",
                 version="1.1.0", info_plist={"CFBundleDisplayName": "NCM 音频转换器",
                                             "CFBundleVersion": "1.1.0",
                                             "LSApplicationCategoryType": "public.app-category.music"})
