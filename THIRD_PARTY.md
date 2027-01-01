# 第三方说明

单人换脸的[第三方模型与许可](docs/FACE.md)单独列出，权重不随仓库发布。

本清单描述源码的主要外部依赖。构建脚本会另行取得软件包，发布二进制时须针对实际版本补齐许可全文、版权声明、对应源码和必要的安装说明。

| 组件 | 核查依据 |
|---|---|
| mpv、python-mpv | [mpv 授权说明](https://github.com/mpv-player/mpv/blob/master/Copyright)。绑定可选 GPL 或 LGPL，具体播放器构建另行核查。 |
| Qt、PySide6、Shiboken | [Qt 许可](https://doc.qt.io/qt-6/licensing.html)。不同模块条款可能不同。 |
| FFmpeg、PyAV、OpenCV | [FFmpeg 许可](https://ffmpeg.org/legal.html)。构建选项与外部编码库影响许可，编码专利需单独评估。 |
| PyTorch、ONNX Runtime、CTranslate2、llama.cpp | 按安装包附带的许可证及第三方声明核对。NVIDIA 组件另受厂商分发条件约束。 |
| 插件样例 | cooltone 和 typography 各自目录内的 LICENSE.txt 适用于对应示例。 |
| 语音、翻译与视频模型 | 模型清单只记录来源和完整性信息，使用、微调及再分发请查阅原始模型和转换版本的许可。 |

依赖版本见 requirements.lock、macos.lock、ubuntu.lock。上述说明不构成对第三方软件、模型、商标或专利的额外授权。

## Windows 内置 mpv 联网安装包

安装器内含原始 mpv-dev 压缩包、澄映源码、启动器、主题、插件描述和文档。安装器和启动器的对应源码为 Setup.cs、ChengYing.cs、ChengYing.svg、windows_app.py 和 build_setup.py，随同一发行版提供。可在干净的 Windows 源码目录安装 Python 3.11 和 PySide6 Essentials 后执行 python build_setup.py 重建。请勿在含有私人文件的目录构建。

构建时从下列 mpv 项目取得原始压缩包并校验，安装时只提取 libmpv-2.dll。构建缓存默认位于 dist/cache，也可设置 CHENGYING_DOWNLOAD_CACHE 指向按 SHA-256 命名的缓存目录。生成的安装器和 SHA256SUMS 位于 dist。安装时从 [Python](https://www.python.org/downloads/release/python-3119/) 和 [PyPI](https://pypi.org/) 下载 Python 与 wheel。mpv 来自 [mpv Windows 构建项目](https://github.com/shinchiro/mpv-winbuild-cmake/releases/tag/20261210) 直接下载下列独立文件。下载地址和 SHA-256 见 [完整清单](windows-downloads.txt)。安装目录保留 Python 的 LICENSE.txt 和 wheel 中的 dist-info 元数据及其许可文件。下表按上游声明列示，不涵盖各库嵌入的所有编解码器。除 mpv-dev 外未附带其他第三方运行库、CUDA、模型、演示媒体或密钥。

| 组件 | 上游许可或说明 |
|---|---|
| Python 3.11.9 | [PSF 及历史许可](https://docs.python.org/3.11/license.html) |
| libmpv afd386480 | 按 GPL 构建处理。[构建配置](https://github.com/shinchiro/mpv-winbuild-cmake/tree/75033c1e5b207aee88d0c44a5839331ba64dfb5d)含启用 GPL 的 FFmpeg |
| python-mpv 1.0.8 | GPL-2.0-or-later 或 LGPL-2.1-or-later，随底层构建核对 |
| PySide6 Essentials、Shiboken6 6.12.1 | LGPL-3.0-only 或 GPL-2.0-only 或 GPL-3.0-only，各 Qt 模块另查 |
| av 18.1.1 | BSD-3-Clause，随附的 FFmpeg 与编解码库另计 |
| NumPy 2.4.6 | BSD-3-Clause、0BSD、MIT、Zlib、CC0-1.0，另见随包声明 |
| pysubs2 1.8.1 | MIT |
| cryptography 51.0.1 | Apache-2.0 或 BSD-3-Clause |
| cffi 2.1.1、pycparser 3.12 | 分别为 MIT-0、BSD-3-Clause |

请勿直接将安装目录重新打包分发。重新分发需另核对应源码、编解码器、Qt 模块及其他组件的许可与专利要求。
