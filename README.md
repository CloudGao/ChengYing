# 澄映 · ChengYing

澄映是一款基于 Python、Qt 和 libmpv 的桌面播放器。可以直接打开本地视频，也可以按需配置语音识别、字幕翻译和画面增强。普通播放无需账号或模型。

## 单人换脸预览（源码）

支持锁定单个目标、跟随表情和保护遮挡区域。默认使用轻量模式，可选 NVIDIA 身份生成研究模式。需自行取得模型，仅使用本人或已获授权的素材。参阅[配置、测试及限制](docs/FACE.md)。身份生成所需的模型与运行环境不随基础版提供。

喜欢澄映？欢迎在 [GitHub](https://github.com/CloudGao/ChengYing) 点个 Star。

## Windows 下载安装

[下载澄映 Windows x64 联网安装包](https://github.com/CloudGao/ChengYing/releases/download/windows-mpv/ChengYing-Windows-x64-Setup.exe) · [校验文件](https://github.com/CloudGao/ChengYing/releases/download/windows-mpv/SHA256SUMS)

适用于带系统 curl 和 tar 的 Windows 10/11 x64。安装器尚未签名，请先用 Get-FileHash 核对 SHA-256。安装器约 32.5 MB，内置 mpv。运行后从 Python.org 和 PyPI 下载约 140 MB [依赖](THIRD_PARTY.md)，无需预装 Python。安装完成后从开始菜单打开「澄映」。卸载或升级前请先退出播放器，在 Windows「已安装的应用」中卸载。程序目录会被移除，请勿在那里保存个人文件。用户目录中的配置、模型和影视库数据保留。

**基础版**提供本地播放、影视库、字幕显示和主题。菜单中依赖 PyTorch、语音识别、离线翻译或视频增强的功能需要另行配置完整开发环境和模型，仅添加权重不足以启用。下文模型设置适用于完整源码环境。

## 从源码启动

使用 64 位 Python 3.11。建议先在 Windows x64 上试用。安装脚本需要联网取得依赖。Windows 脚本会下载指定版本的 libmpv、嵌入式 Python 和体积较大的 PyTorch 运行库。

**Windows · PowerShell 7**

```powershell
./setup.ps1
.\.venv\Scripts\python.exe player.py
```

本地打包可运行 .\.venv\Scripts\python.exe build_windows.py，输出到 dist/ChengYing。请在干净的虚拟环境中构建，避免复制无关依赖。

**Linux 和 macOS**

先安装系统 libmpv。Apple Silicon 还需要 Homebrew 的 mpv、CMake 和本地编译工具。

```sh
sh setup.sh
.venv/bin/python player.py
```

遇到 macOS 找不到动态库时参阅 [macOS 说明](docs/MACOS.md)。以上为开发启动方式，未提供签名安装包。

## 第一次使用

1. 把本地视频拖入窗口，确认能正常播放。
2. 需要字幕时，打开「性能 → 模型管理 → 模型下载链接」，在浏览器中查看来源与许可。按窗口显示的相对路径保存文件。只使用听写时可以只放 Tiny 的四个文件。
3. 重启后在「字幕」中选择引擎。需要视频增强时，先备齐高质量引擎列出的五个文件。

模型默认放在用户主目录下的 .chengying/Models。源码不含权重、定制着色器或测试影片。轻量自训增强和实时 ArtCNN 路径目前缺少公开资源。部分识别引擎需要额外运行库。在线翻译会向配置的服务发送待翻译文本，请先确认内容可分享。

[影视库与局域网播放](docs/LAN_MEDIA.md) · [模型指南](manual_models.txt) · [识别引擎](docs/ASR.md) · [插件开发](docs/SDK.md) · [主题](docs/THEMES.md)

## 参与开发

- 播放界面与渲染见 player.py、surface.py，视频处理见 worker.py、graph.py。
- 字幕和翻译见 captions.py、speech.py、translation_service.py，模型目录与校验见 assets.py。
- 插件接口见 sdk.py、extension.py、plugin_ipc.py。插件可执行代码，仅安装可信来源的包。

详见 [贡献指南](CONTRIBUTING.md) 和 [安全说明](SECURITY.md)。

## 许可

本源码包中作者有权许可的原创代码和文档采用 [GNU GPL 第 3 版](LICENSE)（SPDX 标识 GPL-3.0-only），按现状提供，不附带担保。明确标明其他许可的文件保留其原有条款。第三方依赖和外部模型分别适用其自身条款，详见 [第三方说明](THIRD_PARTY.md)。
