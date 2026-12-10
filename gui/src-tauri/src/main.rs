// 始终隐藏控制台窗口：本应用是纯 GUI，无控制台交互（debug/release 均生效）。
#![windows_subsystem = "windows"]

fn main() {
    lzy_agentic_shell_lib::run()
}
