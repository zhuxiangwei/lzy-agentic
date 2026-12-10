#!/usr/bin/env python3
"""lzy-agentic：仅支持 WSL/Linux 的规划工作台；Windows 环境拒绝运行。"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    raise SystemExit("lzy-agentic 仅支持 WSL/Linux；检测到 Windows，拒绝运行。")

import json
import os
import queue
import re
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import gen_spec

MODEL = os.environ.get("LZY_PLANNER_MODEL", "ornith")
TIMEOUT = 600
_SINGLE_INSTANCE_HANDLE = None


def _planning_host_candidates() -> list[str]:
    """WSL 下 Windows 宿主机可能的地址；镜像网络模式下 127.0.0.1 即可。"""
    hosts: list[str] = []
    resolv = Path("/etc/resolv.conf")
    if resolv.exists():
        for line in resolv.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("nameserver"):
                parts = line.split()
                if len(parts) >= 2 and parts[1] not in hosts:
                    hosts.append(parts[1])
    return hosts


def resolve_planner_url() -> str:
    """显式配置优先；否则探测 localhost 与 Windows 宿主地址。"""
    configured = os.environ.get("LZY_PLANNER_URL")
    if configured:
        return configured.rstrip("/")
    candidates = ["http://127.0.0.1:8094/v1"]
    for host in _planning_host_candidates():
        url = f"http://{host}:8094/v1"
        if url not in candidates:
            candidates.append(url)
    for url in candidates:
        if gen_spec.check_model(url, timeout=2):
            return url
    return candidates[0]


BASE_URL = resolve_planner_url()


def acquire_single_instance() -> bool:
    """用 flock 锁文件保证单实例。"""
    global _SINGLE_INSTANCE_HANDLE
    import fcntl

    lock_dir = Path.home() / ".local" / "state" / "lzy-agentic"
    lock_dir.mkdir(parents=True, exist_ok=True)
    _SINGLE_INSTANCE_HANDLE = (lock_dir / "instance.lock").open("w")
    try:
        fcntl.flock(_SINGLE_INSTANCE_HANDLE, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        _SINGLE_INSTANCE_HANDLE.close()
        _SINGLE_INSTANCE_HANDLE = None
        return False
    _SINGLE_INSTANCE_HANDLE.write(str(os.getpid()))
    _SINGLE_INSTANCE_HANDLE.flush()
    return True


LIGHT_COLORS = {
    "bg": "#f3f3f3",
    "fg": "#202124",
    "muted": "#5f6368",
    "entry_bg": "#ffffff",
    "button_bg": "#e8eaed",
    "hover": "#dadce0",
    "border": "#c4c7c5",
    "select": "#0078d4",
    "user": "#1a73e8",
    "assistant": "#137333",
    "reasoning": "#6b7280",
}
DARK_COLORS = {
    "bg": "#202124",
    "fg": "#e8eaed",
    "muted": "#9aa0a6",
    "entry_bg": "#303134",
    "button_bg": "#3c4043",
    "hover": "#4a4d51",
    "border": "#5f6368",
    "select": "#8ab4f8",
    "user": "#8ab4f8",
    "assistant": "#81c995",
    "reasoning": "#9aa0a6",
}


def system_prefers_dark() -> bool:
    return True


def center_window(window: tk.Tk | tk.Toplevel, parent: tk.Tk | tk.Toplevel | None = None) -> None:
    window.update_idletasks()
    width = window.winfo_width()
    height = window.winfo_height()
    if parent is not None:
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    else:
        x = (window.winfo_screenwidth() - width) // 2
        y = (window.winfo_screenheight() - height) // 2
    window.geometry(f"+{max(x, 0)}+{max(y, 0)}")


class LzyAgenticApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.history: list[dict] = []
        self.latest_document = ""
        self.input_enabled = False
        self.dark_mode = system_prefers_dark()
        self.stream_reasoning_header = False
        self.stream_content_header = False
        self.stream_any = False
        self.root.title("lzy-agentic · 规划助理")
        self.root.geometry("1040x760")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_ui()
        self._apply_theme()
        center_window(self.root)
        self._set_input_enabled(False)
        self._begin_model_startup()
        self.root.after(150, self._poll_queue)

    def _build_ui(self) -> None:
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill=tk.X)
        ttk.Label(top, text="lzy-agentic · 规划助理", font=("Microsoft YaHei UI", 14, "bold")).pack(side=tk.LEFT)
        self.status_label = ttk.Label(top, text="模型状态：检查中…", foreground="#666666")
        self.status_label.pack(side=tk.RIGHT)
        ttk.Button(top, text="刷新状态", command=self._refresh_status).pack(side=tk.RIGHT, padx=(0, 8))
        ttk.Button(top, text="检查模型", command=lambda: self._begin_model_startup(notify=True)).pack(side=tk.RIGHT, padx=(0, 8))

        notebook = ttk.Notebook(self.root)
        notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)
        self.notebook = notebook

        # 需求输入
        input_frame = ttk.Frame(notebook, padding=8)
        notebook.add(input_frame, text="对话输入")
        self.input_text = scrolledtext.ScrolledText(input_frame, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        self.input_text.pack(fill=tk.BOTH, expand=True)
        input_bar = ttk.Frame(input_frame)
        input_bar.pack(fill=tk.X, pady=(6, 0))
        self.load_input_button = ttk.Button(input_bar, text="载入文件…", command=self._load_input)
        self.load_input_button.pack(side=tk.LEFT)
        self.clear_input_button = ttk.Button(input_bar, text="清空", command=self._clear_input)
        self.clear_input_button.pack(side=tk.LEFT, padx=6)
        ttk.Button(input_bar, text="新建会话", command=self._new_conversation).pack(side=tk.LEFT, padx=6)

        # 提示词
        prompt_frame = ttk.Frame(notebook, padding=8)
        notebook.add(prompt_frame, text="提示词")
        self.prompt_text = scrolledtext.ScrolledText(prompt_frame, wrap=tk.WORD, font=("Consolas", 10))
        self.prompt_text.pack(fill=tk.BOTH, expand=True)
        try:
            self.prompt_text.insert(tk.END, gen_spec.load_system_prompt())
        except OSError as exc:
            self.prompt_text.insert(tk.END, f"# 读取 prompt.md 失败：{exc}")
        self.prompt_text.configure(state=tk.DISABLED)

        # 生成结果
        result_frame = ttk.Frame(notebook, padding=8)
        notebook.add(result_frame, text="对话记录")
        self.result_text = scrolledtext.ScrolledText(result_frame, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        self.result_text.tag_configure("user_header", foreground="#1a73e8", font=("Microsoft YaHei UI", 10, "bold"))
        self.result_text.tag_configure("assistant_header", foreground="#137333", font=("Microsoft YaHei UI", 10, "bold"))
        self.result_text.tag_configure("reasoning", foreground="#777777", font=("Microsoft YaHei UI", 9, "italic"))
        self.result_text.tag_configure("tool", foreground="#b06000", font=("Consolas", 9))
        self.result_text.pack(fill=tk.BOTH, expand=True)
        self.result_text.configure(state=tk.DISABLED)
        result_bar = ttk.Frame(result_frame)
        result_bar.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(result_bar, text="复制结果", command=self._copy_result).pack(side=tk.LEFT)
        ttk.Button(result_bar, text="保存为 Markdown…", command=self._save_result).pack(side=tk.LEFT, padx=6)

        # 底部操作栏
        bottom = ttk.Frame(self.root, padding=(10, 8))
        bottom.pack(fill=tk.X)
        self.generate_button = ttk.Button(bottom, text="发送需求", command=self._generate)
        self.generate_button.pack(side=tk.RIGHT)
        ttk.Button(bottom, text="打开会话目录", command=self._open_sessions).pack(side=tk.RIGHT, padx=(0, 8))
        ttk.Label(bottom, text="生成后由 OpenCode / WorkBuddy 按文档执行", foreground="#666666").pack(side=tk.LEFT)

    def _apply_theme(self) -> None:
        colors = DARK_COLORS if self.dark_mode else LIGHT_COLORS
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=colors["bg"])
        style.configure("TLabel", background=colors["bg"], foreground=colors["fg"])
        style.configure(
            "TButton",
            background=colors["button_bg"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            focuscolor=colors["fg"],
            padding=(10, 4),
        )
        style.map(
            "TButton",
            background=[("active", colors["hover"]), ("disabled", colors["bg"])],
            foreground=[("disabled", colors["muted"])],
        )
        style.configure(
            "TEntry",
            fieldbackground=colors["entry_bg"],
            foreground=colors["fg"],
            insertcolor=colors["fg"],
            bordercolor=colors["border"],
        )
        style.configure("TCheckbutton", background=colors["bg"], foreground=colors["fg"])
        style.configure("TRadiobutton", background=colors["bg"], foreground=colors["fg"])
        style.configure("TLabelframe", background=colors["bg"], foreground=colors["fg"], bordercolor=colors["border"])
        style.configure("TLabelframe.Label", background=colors["bg"], foreground=colors["fg"])
        style.configure("TNotebook", background=colors["bg"], bordercolor=colors["border"])
        style.configure("TNotebook.Tab", background=colors["button_bg"], foreground=colors["fg"], padding=(12, 5))
        style.map(
            "TNotebook.Tab",
            background=[("selected", colors["bg"]), ("active", colors["hover"])],
            foreground=[("selected", colors["fg"])],
        )
        self.root.configure(bg=colors["bg"])
        for widget in (self.input_text, self.prompt_text, self.result_text):
            widget.configure(
                background=colors["entry_bg"],
                foreground=colors["fg"],
                insertbackground=colors["fg"],
                selectbackground=colors["select"],
                selectforeground=colors["entry_bg"],
            )
        self.result_text.tag_configure("user_header", foreground=colors["user"], font=("Microsoft YaHei UI", 10, "bold"))
        self.result_text.tag_configure("assistant_header", foreground=colors["assistant"], font=("Microsoft YaHei UI", 10, "bold"))
        self.result_text.tag_configure("reasoning", foreground=colors["reasoning"], font=("Microsoft YaHei UI", 9, "italic"))
        self.result_text.tag_configure("tool", foreground="#d18b00" if self.dark_mode else "#a15c00", font=("Consolas", 9))

    def _set_status(self, text: str, color: str | None = None) -> None:
        if color is None:
            color = DARK_COLORS["muted"] if self.dark_mode else LIGHT_COLORS["muted"]
        self.status_label.configure(text=text, foreground=color)

    def _set_input_enabled(self, enabled: bool) -> None:
        self.input_enabled = enabled
        state = tk.NORMAL if enabled else tk.DISABLED
        self.input_text.configure(state=state)
        self.load_input_button.configure(state=state)
        self.clear_input_button.configure(state=state)
        self.generate_button.configure(
            state=tk.NORMAL if enabled and not self.busy else tk.DISABLED,
            text="继续对话" if self.history else "发送需求",
        )

    def _refresh_status(self) -> None:
        self._begin_model_startup()

    def _begin_model_startup(self, notify: bool = False) -> None:
        """只探测规划服务，不再代为启停任何外部进程。"""
        if gen_spec.check_model(BASE_URL):
            self._set_input_enabled(True)
            self._set_status("模型状态：Ornith 已就绪", "#137333")
            return
        self._set_input_enabled(False)
        self._set_status("模型状态：未连接", "#c5221f")
        if notify:
            messagebox.showinfo(
                "规划服务未连接",
                "当前地址不可达。请启动规划服务；若服务不在默认地址，"
                "请设置环境变量 LZY_PLANNER_URL。",
            )

    def _load_input(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("文本文件", "*.txt *.md"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("读取失败", str(exc))
            return
        self.input_text.delete("1.0", tk.END)
        self.input_text.insert(tk.END, text)
        self.notebook.select(0)

    def _clear_input(self) -> None:
        self.input_text.delete("1.0", tk.END)

    def _new_conversation(self) -> None:
        if not self.input_enabled:
            return
        self.history.clear()
        self.latest_document = ""
        self.stream_reasoning_header = False
        self.stream_content_header = False
        self.stream_any = False
        self.result_text.configure(state=tk.NORMAL)
        self.result_text.delete("1.0", tk.END)
        self.result_text.configure(state=tk.DISABLED)
        self.input_text.configure(state=tk.NORMAL)
        self.input_text.delete("1.0", tk.END)
        self._set_input_enabled(True)
        self.notebook.select(0)
        self._set_status("新会话已就绪", "#137333")
        self.input_text.focus_set()

    def _restore_prompt(self) -> None:
        try:
            text = gen_spec.load_system_prompt()
        except OSError as exc:
            messagebox.showerror("读取失败", str(exc))
            return
        self.prompt_text.delete("1.0", tk.END)
        self.prompt_text.insert(tk.END, text)

    def _append_stream_text(self, text: str, tag: str | None = None) -> None:
        self.result_text.configure(state=tk.NORMAL)
        self.result_text.insert(tk.END, text, tag)
        self.result_text.see(tk.END)
        self.result_text.configure(state=tk.DISABLED)

    def _append_tool_event(self, event: dict) -> None:
        name = event.get("name", "unknown")
        if event.get("type") == "tool_call":
            text = f"\n----- 调用工具：{name} -----\n参数：{json.dumps(event.get('arguments'), ensure_ascii=False)}\n"
        else:
            result = event.get("result", event.get("error"))
            rendered = json.dumps(result, ensure_ascii=False)
            if len(rendered) > 4000:
                rendered = rendered[:4000] + "\n…（结果已截断，完整内容见会话 JSON）"
            text = f"\n----- 工具结果：{name} -----\n{rendered}\n"
        self._append_stream_text(text, "tool")
        self.stream_any = True

    def _append_transcript(self, role: str, text: str, reasoning: str = "") -> None:
        self.result_text.configure(state=tk.NORMAL)
        if role == "user":
            self.result_text.insert(tk.END, "\n===== 用户 =====\n", "user_header")
            self.result_text.insert(tk.END, text + "\n")
        else:
            self.result_text.insert(tk.END, "\n===== 模型回复 =====\n", "assistant_header")
            if reasoning:
                self.result_text.insert(tk.END, "\n----- 模型思考过程 -----\n", "reasoning")
                self.result_text.insert(tk.END, reasoning + "\n", "reasoning")
            self.result_text.insert(tk.END, "\n" + text + "\n")
        self.result_text.see(tk.END)
        self.result_text.configure(state=tk.DISABLED)

    def _extract_questions(self, content: str) -> list[dict]:
        match = re.search(r"```workbench-questions\s*(\[.*?\])\s*```", content, re.DOTALL)
        if not match:
            return []
        json_text = match.group(1)
        try:
            data = json.loads(json_text)
        except json.JSONDecodeError:
            try:
                data = json.loads(json_text.replace('\\"', '"'))
            except json.JSONDecodeError:
                return []
        if not isinstance(data, list):
            return []
        questions: list[dict] = []
        for index, item in enumerate(data, start=1):
            if not isinstance(item, dict):
                continue
            question = str(item.get("question", "")).strip()
            if not question:
                continue
            qtype = item.get("type", "text")
            if qtype not in ("single", "multi", "text"):
                qtype = "text"
            options = item.get("options") or []
            if not isinstance(options, list):
                options = []
            options = [str(option).strip() for option in options if str(option).strip()]
            questions.append(
                {
                    "id": str(item.get("id") or f"q{index}"),
                    "type": qtype,
                    "question": question,
                    "options": options,
                }
            )
        return questions

    def _display_content(self, content: str) -> str:
        content = re.sub(r"```workbench-questions\s*\[.*?\]\s*```", "", content, flags=re.DOTALL)
        return content.replace("[[NEED_INPUT]]", "").replace("[[FINAL_DOCUMENT]]", "").strip()

    def _open_question_dialog(self, content: str) -> None:
        questions = self._extract_questions(content)
        dialog = tk.Toplevel(self.root)
        dialog.title("工作台 · 需要确认")
        dialog.geometry("680x580")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=DARK_COLORS["bg"] if self.dark_mode else LIGHT_COLORS["bg"])
        center_window(dialog, self.root)

        ttk.Label(dialog, text="模型需要你补充信息", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
        ttk.Label(dialog, text=self._display_content(content) or "请回答以下问题：", wraplength=640).pack(anchor="w", padx=14, pady=(0, 8))

        canvas = tk.Canvas(dialog, highlightthickness=0)
        scrollbar = ttk.Scrollbar(dialog, orient="vertical", command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)
        scroll_frame.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(14, 0), pady=8)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y, pady=8)

        controls: list[tuple[dict, dict]] = []
        if not questions:
            ttk.Label(scroll_frame, text="请输入你的回答：").pack(anchor="w", pady=(0, 4))
            answer_box = tk.Text(scroll_frame, height=10, wrap="word", font=("Microsoft YaHei UI", 10))
            answer_box.pack(fill=tk.BOTH, expand=True, padx=(0, 12))
            controls.append(({"id": "answer", "type": "text", "question": "回答", "options": []}, {"kind": "text", "widget": answer_box}))
        else:
            for question in questions:
                group = ttk.LabelFrame(scroll_frame, text=f"{question['id']}. {question['question']}", padding=8)
                group.pack(fill=tk.X, expand=True, padx=(0, 12), pady=(0, 8))
                if question["type"] == "single" and question["options"]:
                    variable = tk.StringVar(value="")
                    custom_value = "__CUSTOM__"
                    custom_entry = ttk.Entry(group, state=tk.DISABLED)

                    def toggle_single(*_, var=variable, entry=custom_entry, marker=custom_value) -> None:
                        entry.configure(state=tk.NORMAL if var.get() == marker else tk.DISABLED)

                    variable.trace_add("write", toggle_single)
                    for option in question["options"]:
                        ttk.Radiobutton(group, text=option, value=option, variable=variable).pack(anchor="w")
                    ttk.Radiobutton(group, text="其他（自定义）", value=custom_value, variable=variable).pack(anchor="w")
                    custom_entry.pack(fill=tk.X, pady=(4, 0))
                    controls.append(
                        (
                            question,
                            {"kind": "single", "var": variable, "custom_entry": custom_entry, "custom_value": custom_value},
                        )
                    )
                elif question["type"] == "multi" and question["options"]:
                    variables: list[tuple[str, tk.BooleanVar]] = []
                    for option in question["options"]:
                        variable = tk.BooleanVar(value=False)
                        ttk.Checkbutton(group, text=option, variable=variable).pack(anchor="w")
                        variables.append((option, variable))
                    custom_var = tk.BooleanVar(value=False)
                    custom_entry = ttk.Entry(group, state=tk.DISABLED)

                    def toggle_multi(*_, var=custom_var, entry=custom_entry) -> None:
                        entry.configure(state=tk.NORMAL if var.get() else tk.DISABLED)

                    custom_var.trace_add("write", toggle_multi)
                    ttk.Checkbutton(group, text="其他（自定义）", variable=custom_var).pack(anchor="w")
                    custom_entry.pack(fill=tk.X, pady=(4, 0))
                    controls.append(
                        (
                            question,
                            {"kind": "multi", "vars": variables, "custom_var": custom_var, "custom_entry": custom_entry},
                        )
                    )
                else:
                    answer_box = tk.Text(group, height=3, wrap="word", font=("Microsoft YaHei UI", 10))
                    answer_box.pack(fill=tk.BOTH, expand=True)
                    controls.append((question, {"kind": "text", "widget": answer_box}))

        def submit() -> None:
            answers: list[str] = []
            for question, control in controls:
                kind = control["kind"]
                if kind == "single":
                    selected = str(control["var"].get()).strip()
                    if selected == control["custom_value"]:
                        value = control["custom_entry"].get().strip()
                        if not value:
                            messagebox.showwarning("缺少自定义回答", "你选择了「其他（自定义）」，请填写具体内容。", parent=dialog)
                            return
                    else:
                        value = selected
                elif kind == "multi":
                    selected_options = [option for option, variable in control["vars"] if variable.get()]
                    if control["custom_var"].get():
                        custom = control["custom_entry"].get().strip()
                        if not custom:
                            messagebox.showwarning("缺少自定义回答", "你勾选了「其他（自定义）」，请填写具体内容。", parent=dialog)
                            return
                        selected_options.append(custom)
                    value = "、".join(selected_options)
                else:
                    value = control["widget"].get("1.0", tk.END).strip()
                answers.append(f"{question['id']}. {question['question']}\n{value or '（未回答）'}")
            dialog.destroy()
            self._send_message("\n\n".join(answers))

        button_bar = ttk.Frame(dialog, padding=(14, 8))
        button_bar.pack(fill=tk.X)
        ttk.Button(button_bar, text="取消", command=dialog.destroy).pack(side=tk.RIGHT)
        ttk.Button(button_bar, text="提交回答", command=submit).pack(side=tk.RIGHT, padx=(0, 8))
        dialog.focus_set()

    def _generate(self) -> None:
        if not self.input_enabled or self.busy:
            return
        text = self.input_text.get("1.0", tk.END).strip()
        if not text:
            messagebox.showwarning("输入为空", "请先输入自然语言需求。")
            return
        self._send_message(text)

    def _send_message(self, text: str) -> None:
        if not self.input_enabled or self.busy:
            return
        text = text.strip()
        if not text:
            return
        prompt = self.prompt_text.get("1.0", tk.END).strip()
        if not prompt:
            messagebox.showwarning("提示词为空", "提示词不能为空。")
            return

        history = list(self.history)
        self._append_transcript("user", text)
        self.stream_reasoning_header = False
        self.stream_content_header = False
        self.stream_any = False
        self.busy = True
        self.input_text.configure(state=tk.DISABLED)
        self.load_input_button.configure(state=tk.DISABLED)
        self.clear_input_button.configure(state=tk.DISABLED)
        self.generate_button.configure(state=tk.DISABLED)
        self._set_status("模型正在思考…", "#8f6700")
        thread = threading.Thread(target=self._worker, args=(text, prompt, history), daemon=True)
        thread.start()
        self.input_text.configure(state=tk.NORMAL)
        self.input_text.delete("1.0", tk.END)
        self.input_text.configure(state=tk.DISABLED)

    def _worker(self, text: str, prompt: str, history: list[dict]) -> None:
        def on_delta(reasoning_delta: str, content_delta: str) -> None:
            self.queue.put(("delta", {"reasoning": reasoning_delta, "content": content_delta}))

        def on_tool(event: dict) -> None:
            self.queue.put(("tool", event))

        try:
            reply = gen_spec.call_model_turn(
                text,
                BASE_URL,
                MODEL,
                TIMEOUT,
                system_prompt=prompt,
                history=history,
                enable_thinking=True,
                on_delta=on_delta,
                enable_tools=True,
                on_tool=on_tool,
            )
            self.queue.put(("ok", {"user": text, "reply": reply}))
        except Exception as exc:  # 线程内兜底，避免界面卡死
            self.queue.put(("err", {"user": text, "error": str(exc)}))

    def _poll_queue(self) -> None:
        try:
            kind, payload = self.queue.get_nowait()
        except queue.Empty:
            pass
        else:
            if kind == "tool":
                self._append_tool_event(payload)
                self._set_status("正在使用只读工具…", "#8f6700")
                self.root.after(50, self._poll_queue)
                return
            if kind == "delta":
                reasoning_delta = payload["reasoning"]
                content_delta = payload["content"]
                if reasoning_delta:
                    if not self.stream_reasoning_header:
                        self._append_stream_text("\n===== 模型回复 =====\n", "assistant_header")
                        self._append_stream_text("\n----- 模型思考过程 -----\n", "reasoning")
                        self.stream_reasoning_header = True
                    self._append_stream_text(reasoning_delta, "reasoning")
                if content_delta:
                    if not self.stream_content_header:
                        if not self.stream_reasoning_header:
                            self._append_stream_text("\n===== 模型回复 =====\n", "assistant_header")
                        self._append_stream_text("\n----- 模型回复内容 -----\n", "assistant_header")
                        self.stream_content_header = True
                    self._append_stream_text(content_delta)
                self.stream_any = True
                self._set_status("模型正在输出…", "#8f6700")
                self.root.after(50, self._poll_queue)
                return

            self.busy = False
            self._set_input_enabled(True)
            if kind == "ok":
                reply = payload["reply"]
                self.history.append({"role": "user", "content": payload["user"]})
                self.history.append(
                    {
                        "role": "assistant",
                        "content": reply["content"],
                        "reasoning_content": reply.get("reasoning", ""),
                    }
                )
                display_content = self._display_content(reply["content"])
                if not self.stream_any:
                    self._append_transcript("assistant", display_content, reply.get("reasoning", ""))
                else:
                    self._append_stream_text("\n")
                self.latest_document = display_content
                self.notebook.select(2)
                session = gen_spec.LAST_SESSION_PATH
                self._set_status(
                    f"回复完成 · 会话：{session.name}" if session else "回复完成",
                    "#137333",
                )
                if "[[NEED_INPUT]]" in reply["content"]:
                    self.root.after(250, lambda: self._open_question_dialog(reply["content"]))
            else:
                if not self.stream_any:
                    self._append_transcript("assistant", f"生成失败：{payload['error']}")
                else:
                    self._append_stream_text(f"\n生成失败：{payload['error']}\n")
                self._set_status("生成失败 · 会话已记录", "#c5221f")
                messagebox.showerror("生成失败", payload["error"])
        self.root.after(150, self._poll_queue)

    def _current_result(self) -> str:
        return self.latest_document or self.result_text.get("1.0", tk.END).strip()

    def _copy_result(self) -> None:
        text = self._current_result()
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._set_status("已复制到剪贴板", "#137333")

    def _save_result(self) -> None:
        text = self._current_result()
        if not text:
            messagebox.showwarning("无内容", "请先发送需求或继续对话。")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            Path(path).write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc))
            return
        self._set_status(f"已保存：{Path(path).name}", "#137333")

    def _on_close(self) -> None:
        text = "模型正在工作，确定要退出 lzy-agentic 吗？" if self.busy else "确定要退出 lzy-agentic 吗？"
        if messagebox.askyesno("确认退出", text, parent=self.root):
            self.root.destroy()

    def _open_sessions(self) -> None:
        directory = gen_spec.sessions_dir()
        try:
            webbrowser.open(directory.resolve().as_uri())
        except OSError as exc:
            messagebox.showerror("打开失败", f"{directory}\n{exc}")


def main() -> None:
    if not acquire_single_instance():
        try:
            popup = tk.Tk()
            popup.withdraw()
            messagebox.showerror("lzy-agentic", "lzy-agentic 已在运行。")
            popup.destroy()
        except Exception:
            print("lzy-agentic 已在运行。", file=sys.stderr)
        return
    root = tk.Tk()
    LzyAgenticApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
