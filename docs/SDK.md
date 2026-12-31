# 声明式 GPU 插件 v1

在性能页选择安装 JSON，勾选并应用增强。包不超过 8192 字节，UTF-8，只允许 api、id、version、op、value。api 取 1。id 由 2–40 个小写 ASCII 字母、数字及下划线组成，首字符为字母。version 为从 1 起递增的整数。升级保留 .bak 备份。删除插件后重新应用增强。

```json
{"api":1,"id":"cinema","version":1,"op":"saturation","value":1.25}
```

gamma、saturation 支持 0.1–3 的数值。conv 接受 1–4 层数组，每层 84 个有限数值，范围 ±8。前 81 个是 PyTorch OIHW 顺序的 3 入 3 出 3×3 卷积核，最后三个是 RGB 偏置。输入为 [0,1] 浮点 RGB，步长 1，边缘复制填充，层间 ReLU，最后一层直接输出。可将训练权重按此格式导出。示例 detail.json 是锐化核。与内置网络共用工作进程和设备。SDK 拒绝脚本、远程资源及未声明字段。暂不支持任意原生代码、独立设备租约或跨进程张量协议。

官方功能由 plugins/p1.json 至 p7.json 注册。官方包使用单独的签名与生命周期管理，详见下文。

主题示例见 themes 目录。colors 依次为背景、面板、前景、强调色的六位十六进制颜色，radius 和 padding 为 0–16 整数。禁止外部 URL、样式代码和脚本。损坏时回退夜航配色。

## 工具与测试

运行 python sdk.py detail.json 检查清单。追加 --install 指定安装目录。在播放器性能页更新后可回滚最近一次备份。C++20 的 sdk-examples/chenying.hpp 提供卷积模型导出接口，negative.cpp 在 WSL 使用 g++ -std=c++20 编译运行，输出 negative.json。该头文件只负责构造数据包，没有向原生代码暴露设备句柄。

## 签名 Python 插件 v1

只安装你信任的代码。签名验证包的完整性，首次安装前需要通过独立渠道核对作者公钥指纹。子进程拥有当前用户权限，权限列表用来说明用途，不能限制恶意代码读文件或联网。可用 --safe-mode 禁用扩展启动。

在开发环境中复制 sdk-examples 下的示例目录，保留文件名及清单字段。私钥存放在项目外，升级沿用原密钥并递增 version。以下命令使用尚不存在的输出路径。

    python extension.py keygen ../author.pem
    python extension.py pack sdk-examples/cooltone ../author.pem demo.cyp
    python extension.py inspect demo.cyp

安装时核对包摘要、作者和请求权限。before 和 after 数组按插件 ID 指定顺序，避免循环依赖。升级后可回滚到上一版。

* video.transform 在内置增强之后运行。open_session(device) 初始化设备，frame(rgb, metadata) 接收只读 H×W×3 uint8 RGB 数组并返回同形同类型的新数组。不要跨调用保留共享内存引用。示例在设备上计算，输入输出经过主机内存，并非 GPU 零拷贝。
* subtitle.layout 的 cue(text, index) 返回排版后的文本，宿主保留时间轴。示例替换英文标点。
* 宿主通过私有管道传输 JSON 控制消息，分配共享内存并管理其生命周期。按会话、代次和序号核对回复，超时或崩溃时旁路失败节点。timeout_ms 是单次处理预算，首次启动另有预热时间。

## 官方节点包 v1 协议

sdk.OfficialRegistry 按 P1 至 P7 的固定 ID 注册节点。包的 JSON 字段为 api、id、name、version、nodes、settings、signature。api 为 1，version 为递增正整数，大小上限 8192 字节。使用 sdk.official_bytes 对除 signature 外的完整字典按键排序编码，使用 Ed25519 签名。签名以十六进制写回。sdk.verify_official 同时检查节点归属、参数范围、协议和签名。第三方扩展走独立安装流程，不能替代官方节点。

| 包 | 注册节点 | 影响实际执行的参数 | 示例 v1 → 随附 v2 |
|---|---|---|---|
| P1 | asr | Whisper beam_size | 1 → 3 |
| P2 | translation | 本地生成 token 上限 | 96 → 128 |
| P3 | subtitle | 常规描边宽度 | 1 → 2 |
| P4 | clean、voice | 音视频与听写输入降噪强度系数 | 0.8 → 1 |
| P5 | repair | 首次检测阈值 | 0.88 → 0.83 |
| P6 | sr | 超分细节残差系数 | 0.75 → 1 |
| P7 | motion | 切镜差异阈值 | 0.18 → 0.22 |

应用数据目录下 official 的每个 JSON 存当前包和上一版。临时文件落盘后原子替换。无记录时使用随附包，卸载时写入两个空值并清除用户版本。记录损坏只隔离该组，恢复随附版可修复。已安装的独立版本优先于随附包。卸载不会擦除只读安装介质、共享执行代码或模型权重。

当前公钥仅用于本地开发。sign_official.py 在 build/keys 中生成或加载开发私钥，公钥必须与 sdk.OFFICIAL_KEY 一致才会生成包。已有签名包无需重新签名即可构建和验证。私钥不纳入仓库或发行包。正式发布需独立管理发布密钥和轮换流程。
