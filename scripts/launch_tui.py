#!/usr/bin/env python3
"""启动 opencode TUI 窗口（Windows 侧，纯标准库）。

自审：
1. 参数用列表传递，不拼字符串，避免引号与路径空格问题。
2. 只启动一个进程，不写文件、不改配置。
3. CREATE_NEW_CONSOLE 保证 TUI 拿到独立控制台，否则 WSL 会报 screen size 异常。
4. 不做 detach 以外的进程管理，窗口生命周期交给用户。
"""

import subprocess
import sys

WSL = r"C:\Program Files\WSL\wsl.exe"
DISTRO = "Ubuntu-26.04"
WSL_CWD = "/home/zxw"
BIN = "/home/zxw/.opencode/bin/opencode"


def launch(distro: str = DISTRO, wsl_cwd: str = WSL_CWD, binary: str = BIN) -> int:
    args = [WSL, "-d", distro, "--cd", wsl_cwd, "-e", binary]
    proc = subprocess.Popen(
        args,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        close_fds=True,
    )
    return proc.pid


def main() -> int:
    try:
        pid = launch()
    except FileNotFoundError:
        print(f"找不到 wsl.exe：{WSL}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        return 1
    print(f"已启动 TUI，pid={pid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
