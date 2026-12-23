# 更新日志

## [v1.1.1](https://github.com/Shad0L/ncm2flac/releases/tag/v1.1.1) - 2026-12-23

- 新增 Windows x64 单文件可执行程序和 macOS Intel 版本，继续提供 macOS Apple 芯片版本。
- 新增 GitHub Actions 跨平台自动打包流程。
- 推送 `v*` 版本标签后，三个平台全部打包成功时自动发布 GitHub Release，上传对应程序并生成发布说明。
- 更新 GitHub Actions 产物上传组件，消除 Node.js 20 弃用警告。

## v1.1.0

- 提供 NCM 音频转换器桌面应用，支持批量导出原始格式、FLAC 或 MP3，并写入歌曲标签和封面。
- 提供 macOS Apple 芯片应用打包配置。
