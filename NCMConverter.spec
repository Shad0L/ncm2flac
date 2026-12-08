from pathlib import Path

import imageio_ffmpeg


project = Path(SPECPATH)
ffmpeg_directory = Path(imageio_ffmpeg.__file__).with_name("binaries")
ffmpeg_binaries = sorted(ffmpeg_directory.glob("ffmpeg-macos-*"))
if len(ffmpeg_binaries) != 1:
    raise SystemExit("Install the macOS imageio-ffmpeg wheel before building the app.")

analysis = Analysis(
    [str(project / "app.py")],
    binaries=[(str(ffmpeg_binaries[0]), "imageio_ffmpeg/binaries")],
    hiddenimports=["imageio_ffmpeg.binaries"],
)
archive = PYZ(analysis.pure)
launcher = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="NCMConverter",
               console=False, upx=False)
files = COLLECT(launcher, analysis.binaries, analysis.datas, upx=False, name="NCMConverter")
app = BUNDLE(files, name="NCM 音频转换器.app", bundle_identifier="local.ncm.converter",
             version="1.1.0", info_plist={"CFBundleDisplayName": "NCM 音频转换器",
                                         "CFBundleVersion": "1.1.0",
                                         "LSApplicationCategoryType": "public.app-category.music"})
