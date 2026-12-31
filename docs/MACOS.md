# Apple Silicon
在 macOS 14.4 或以上安装 Python 3.11、Xcode 命令行工具、Homebrew、mpv 和 CMake。运行 sh setup.sh，再执行以下命令。

    export DYLD_FALLBACK_LIBRARY_PATH="$(brew --prefix mpv)/lib:/usr/local/lib:/usr/lib"
    .venv/bin/python player.py

可用 sh package-mac.sh 在本地验证打包。分发前核查所有本机库许可并自行完成签名与公证。
