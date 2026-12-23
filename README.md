# NCM 音频转换器

用 Python 和 Tkinter 制作的桌面应用，可以批量将本地网易云音乐 `.ncm` 文件导出为 FLAC 或 MP3。音频转换在本机完成。

## 下载打包版本

在 GitHub 仓库的 [Releases](https://github.com/Shad0L/ncm2flac/releases) 页面，选择所需版本，在 Assets 区域下载对应文件。日常开发版本也可以从 [Actions](https://github.com/Shad0L/ncm2flac/actions) 最近一次成功运行的 Artifacts 区域下载，后者会额外包一层 ZIP。

| 系统 | 下载文件 | 解压后运行 |
| --- | --- | --- |
| Windows x64 | `NCMConverter-windows-x64.exe` | 双击 EXE |
| macOS Apple 芯片 | `NCMConverter-macos-arm64.zip` | 解压后双击 `.app` |
| macOS Intel 芯片 | `NCMConverter-macos-x64.zip` | 解压后双击 `.app` |

推送到 `main`、创建 `v*` 标签、向 `main` 提交拉取请求或手动运行工作流时，都会自动打包。应用内含 Python、Tkinter 和 FFmpeg。macOS 应用未进行 Apple 公证，首次打开时可能需要在「系统设置 → 隐私与安全性」中允许打开。

推送新的版本标签后，GitHub Actions 会在全部三个打包任务成功时自动创建 Release，附带安装包并生成发布说明。例如，发布 `v1.1.1` 时，在对应版本的提交上运行：

```sh
git tag v1.1.1
git push origin v1.1.1
```

## 从源码打包

先按下方步骤安装依赖，再使用对应系统的命令。macOS 生成的 `.app` 位于 `build/staged`。

```sh
.venv/bin/python -m pip install 'pyinstaller>=6.17,<7'
.venv/bin/python -m PyInstaller --noconfirm --workpath build/pyinstaller --distpath build/staged NCMConverter.spec
```

Windows（PowerShell）生成单文件 `build/staged/NCMConverter.exe`。

```powershell
.\.venv\Scripts\python.exe -m pip install 'pyinstaller>=6.17,<7'
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath build/pyinstaller --distpath build/staged NCMConverter.spec
```

## 从源码启动

需要 Python 3.10 或更高版本，且 Python 已安装 Tkinter。可以运行 `python3 -m tkinter` 检查图形界面能否打开。使用 Linux 发行版自带的 Python 时，可能需要额外安装该发行版提供的 Tkinter 包。

在项目目录中运行以下命令。

**macOS / Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

**Windows（PowerShell）**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

常见平台的 `imageio-ffmpeg` 安装包自带 FFmpeg。也可以将 `IMAGEIO_FFMPEG_EXE` 环境变量设为本机 FFmpeg 的可执行文件路径。转码为 MP3 时，FFmpeg 需包含 `libmp3lame` 编码器。[imageio-ffmpeg 安装说明](https://github.com/imageio/imageio-ffmpeg#installation)

## 使用

1. 点击「添加文件」多选 NCM 文件，或点击「添加文件夹」导入当前层级的 NCM 文件。
2. 选择「原始格式」、FLAC 或 MP3。默认直接提取容器内的原始音频。将 MP3 转成 FLAC 后，音质仍以原始 MP3 为限。
3. 可以指定统一的输出文件夹，或使用各源文件所在的文件夹。点击「开始转换」。
4. 双击队列中的文件查看输出路径、已写入的歌曲信息和封面状态，或查看失败原因。点击底部的「打开输出文件夹」可以打开最近一次成功转换的输出位置。

支持内含 FLAC 或 MP3 的 NCM 文件。应用会将可读取的歌名、歌手、专辑及 JPEG 或 PNG 封面写入音频。部分新版网易云音乐下载的文件仅保留封面地址。默认勾选的「联网补全缺失封面」会按这个地址向网易云音乐请求图片。关闭后可以离线转换，仍会保留可读取的内嵌信息。[NCM 封面格式参考](https://git.taurusxin.com/taurusxin/ncmdump-go/src/tag/v1.7.5/ncmcrypt/ncmcrypt.go)

同名文件自动追加编号，源 NCM 和已有导出文件都会保留。要给旧导出补上歌曲信息，可以使用原始 NCM 重新转换。

NCM 格式解析参考 [ncmdump](https://github.com/taurusxin/ncmdump/blob/main/src/ncmcrypt.cpp)。
