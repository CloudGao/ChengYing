# 第三方说明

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
