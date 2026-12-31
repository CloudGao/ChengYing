# 澄映 Windows 本地语音识别

双击 `澄映.exe`，进入底栏「字幕 → 语音识别」。手动选择的模型会在下一次听译生效，运行时先点「停止字幕任务」。日语专用模型锁定日语。普通自动模式保留已有 Whisper 设备优先顺序，不会根据片名猜测语言，也不会自动下载模型。

|菜单项|推理实现|设备|
|---|---|---|
|Qwen3-ASR 1.7B · 日语动画|jaykwok 动画微调版，官方 Qwen ASR 推理类|CUDA 或 CPU|
|Qwen3-ASR 1.7B、0.6B|Qwen 原始 safetensors|CUDA 或 CPU|
|NVIDIA Parakeet 0.6B · 日语|sherpa-onnx，CTC，INT8|CPU|
|Kotoba-Whisper v2 · 日语|Kotoba 发布的 CTranslate2 权重|CUDA 或 CPU|
|Anime-Whisper · 日语|quantumcookie 转换的 CTranslate2 FP16 权重|CUDA 或 CPU|
|ReazonSpeech NeMo v2 · 日语|CrispASR，Q8_0 GGUF，单独进程|CPU|
|SenseVoice Small|sherpa-onnx，INT8，支持中英日韩及粤语自动识别|CPU|

从模型管理查看链接与存放位置。扩展依赖可通过 python install_asr.py --runtime 安装，需联网。模型文件另行手动保存。
