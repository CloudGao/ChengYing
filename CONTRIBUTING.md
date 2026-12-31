# 参与澄映开发

从一个可复现的问题开始。请提供操作系统、Python 版本、显卡与驱动、操作步骤、预期结果和实际结果。涉及媒体时优先使用自行生成的短片，移除个人目录、字幕原文和凭据。

## 本地验证

在已安装依赖的虚拟环境中，从仓库根目录执行以下命令。测试使用临时目录或本地回环服务，无需下载权重。

```sh
python assets.py --manifest-only
python -m pytest -q test_models.py test_mac_bundle.py test_translation.py test_clock_report.py test_loop_report.py
```

改动界面后请再检查拖放播放、切换字幕和关闭窗口。修改插件时运行 python -m pytest -q test_extensions.py 并说明平台。新增模型须记录上游仓库、固定版本、文件大小、摘要和许可来源，禁止静默联网。

每个提交聚焦一个问题，附测试步骤和已知限制。请确认有权按本项目许可提交贡献，保留第三方来源及声明。不要提交权重、运行库、签名私钥、构建目录、个人配置和测试影片。
