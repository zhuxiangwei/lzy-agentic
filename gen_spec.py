#!/usr/bin/env python3
"""lzy-agentic 文档编译器：把自然语言需求编译成可执行规划文档（Markdown）。

默认调用 Ornith（OpenAI 兼容接口，127.0.0.1:8094）；可用 LZY_PLANNER_URL 覆盖地址。
用法：
    uv run python workbench/gen_spec.py 需求.txt -o 任务书.md
    echo "做一个登录页" | uv run python workbench/gen_spec.py -o 任务书.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

import tools as wb_tools

DEFAULT_BASE_URL = os.environ.get(
    "LZY_PLANNER_URL", "http://127.0.0.1:8094/v1"
).rstrip("/")
DEFAULT_MODEL = "ornith"
PROMPT_PATH = Path(__file__).with_name("prompt.md")
LAST_SESSION_PATH: Path | None = None


def read_input(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def load_system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def sessions_dir() -> Path:
    """会话落盘目录：LZY_SESSIONS_DIR 优先，否则 exe/脚本旁侧。"""
    configured = os.environ.get("LZY_SESSIONS_DIR")
    if configured:
        directory = Path(configured).expanduser()
    elif getattr(sys, "frozen", False):
        directory = Path(sys.executable).resolve().parent / "sessions"
    else:
        directory = Path(__file__).resolve().parent / "sessions"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_session(
    *,
    user_input: str,
    system_prompt: str,
    output: str,
    base_url: str,
    model: str,
    status: str,
    error: str | None,
    elapsed_ms: int,
    history: list[dict] | None = None,
    reasoning: str = "",
    turn: int = 1,
    usage: dict | None = None,
    tool_events: list[dict] | None = None,
    rounds: list[dict] | None = None,
) -> Path:
    """把一次完整会话写为 JSON + Markdown，供后续分析。"""
    global LAST_SESSION_PATH
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    basename = f"session-{stamp}-{uuid.uuid4().hex[:6]}"
    directory = sessions_dir()
    conversation = list(history or [])
    conversation.append({"role": "user", "content": user_input})
    if output:
        conversation.append({"role": "assistant", "content": output, "reasoning_content": reasoning})
    record = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "turn": turn,
        "elapsed_ms": elapsed_ms,
        "base_url": base_url,
        "model": model,
        "system_prompt": system_prompt,
        "user_input": user_input,
        "output": output,
        "reasoning_content": reasoning,
        "history": history or [],
        "conversation": conversation,
        "usage": usage,
        "tool_events": tool_events or [],
        "rounds": rounds or [],
        "error": error,
    }
    json_path = directory / f"{basename}.json"
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# 工作台会话记录 {stamp}",
        "",
        f"- 状态：{status}",
        f"- 轮次：{turn}",
        f"- 耗时：{elapsed_ms} ms",
        f"- 模型：{model} @ {base_url}",
        f"- 结构化记录：`{json_path.name}`",
        "",
        "## 输入提示词（system）",
        "",
        system_prompt,
        "",
    ]
    if history:
        md_lines += ["## 对话历史", ""]
        for index, message in enumerate(history, start=1):
            role = message.get("role", "unknown")
            md_lines += [f"### {index}. {role}", "", message.get("content", ""), ""]
            if message.get("reasoning_content"):
                md_lines += ["#### 思考过程", "", message["reasoning_content"], ""]
    md_lines += ["## 本轮用户输入", "", user_input, ""]
    if reasoning:
        md_lines += ["## 模型思考过程", "", reasoning, ""]
    if tool_events:
        md_lines += ["## 工具调用", ""]
        for event in tool_events:
            if event.get("type") == "tool_call":
                md_lines += [f"### 调用 {event.get('name')}", "", "```json", json.dumps(event.get("arguments"), ensure_ascii=False, indent=2), "```", ""]
            else:
                md_lines += [f"### 结果 {event.get('name')}", "", "```json", json.dumps(event.get("result", event.get("error")), ensure_ascii=False, indent=2), "```", ""]
    md_lines += ["## 模型输出", "", output]
    if error:
        md_lines += ["", "## 错误", "", error]
    (directory / f"{basename}.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    LAST_SESSION_PATH = json_path
    return json_path


def check_model(base_url: str, timeout: int = 3) -> bool:
    """探测本机模型服务是否可用。"""
    root_url = base_url.rstrip("/")
    if root_url.endswith("/v1"):
        root_url = root_url[:-3]
    url = root_url + "/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def call_model_turn(
    text: str,
    base_url: str,
    model: str,
    timeout: int,
    system_prompt: str | None = None,
    history: list[dict] | None = None,
    enable_thinking: bool = True,
    on_delta: Callable[[str, str], None] | None = None,
    enable_tools: bool = True,
    on_tool: Callable[[dict], None] | None = None,
) -> dict:
    """执行一轮对话，返回 content / reasoning / usage，并落盘完整会话。"""
    system = system_prompt if system_prompt is not None else load_system_prompt()
    now = wb_tools.execute_tool("current_time", {})
    system += f"\n\n## 当前时间\n{now['iso']}（{now['weekday']}，时区 {now['timezone']}）"
    messages: list[dict] = [{"role": "system", "content": system}]
    for message in history or []:
        role = message.get("role")
        content = message.get("content", "")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": text})

    url = base_url.rstrip("/") + "/chat/completions"
    started = time.monotonic()
    content = ""
    reasoning = ""
    usage = None
    error_text: str | None = None
    data = None
    tool_events: list[dict] = []
    rounds: list[dict] = []
    max_tool_rounds = 6

    try:
        for round_index in range(max_tool_rounds):
            payload = {
                "model": model,
                "messages": messages,
                "temperature": 0.6,
                "top_p": 0.95,
                "max_tokens": 4096,
                "stream": on_delta is not None,
                "chat_template_kwargs": {"enable_thinking": enable_thinking},
            }
            if enable_tools:
                payload["tools"] = wb_tools.TOOL_SCHEMAS
                payload["tool_choice"] = "auto"
            request = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            round_content_parts: list[str] = []
            round_reasoning_parts: list[str] = []
            tool_calls_acc: dict[int, dict] = {}
            if on_delta is None:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                try:
                    message = data["choices"][0]["message"]
                    round_content = (message.get("content") or "").strip()
                    round_reasoning = (message.get("reasoning_content") or "").strip()
                    tool_calls = message.get("tool_calls") or []
                    usage = data.get("usage")
                except (KeyError, IndexError, TypeError, AttributeError) as exc:
                    raise RuntimeError(f"模型返回格式异常：{str(data)[:500]}") from exc
            else:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    for raw_line in response:
                        line = raw_line.decode("utf-8").strip()
                        if not line.startswith("data:"):
                            continue
                        event_text = line[5:].strip()
                        if not event_text:
                            continue
                        if event_text == "[DONE]":
                            break
                        event = json.loads(event_text)
                        data = event
                        choices = event.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        reasoning_delta = delta.get("reasoning_content") or ""
                        content_delta = delta.get("content") or ""
                        if reasoning_delta:
                            round_reasoning_parts.append(reasoning_delta)
                        if content_delta:
                            round_content_parts.append(content_delta)
                        if reasoning_delta or content_delta:
                            on_delta(reasoning_delta, content_delta)
                        for tool_call in delta.get("tool_calls") or []:
                            index = int(tool_call.get("index", 0))
                            accumulated = tool_calls_acc.setdefault(
                                index,
                                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if tool_call.get("id"):
                                accumulated["id"] = tool_call["id"]
                            function = tool_call.get("function") or {}
                            if function.get("name"):
                                accumulated["function"]["name"] = function["name"]
                            if function.get("arguments"):
                                accumulated["function"]["arguments"] += function["arguments"]
                        if event.get("usage"):
                            usage = event["usage"]
                round_content = "".join(round_content_parts).strip()
                round_reasoning = "".join(round_reasoning_parts).strip()
                tool_calls = list(tool_calls_acc.values())

            rounds.append(
                {
                    "round": round_index + 1,
                    "content": round_content,
                    "reasoning": round_reasoning,
                    "tool_calls": tool_calls,
                }
            )
            if not tool_calls:
                content = round_content
                reasoning = round_reasoning
                break

            messages.append({"role": "assistant", "content": round_content or "", "tool_calls": tool_calls})
            for tool_call in tool_calls:
                function = tool_call.get("function") or {}
                name = function.get("name", "")
                arguments_text = function.get("arguments", "") or "{}"
                try:
                    arguments = json.loads(arguments_text)
                except json.JSONDecodeError:
                    arguments = {}
                call_event = {"type": "tool_call", "name": name, "arguments": arguments, "id": tool_call.get("id", "")}
                tool_events.append(call_event)
                if on_tool:
                    on_tool(call_event)
                try:
                    result = wb_tools.execute_tool(name, arguments)
                    result_text = json.dumps(result, ensure_ascii=False)
                    result_event = {"type": "tool_result", "name": name, "result": result}
                except Exception as exc:
                    result_text = json.dumps({"error": str(exc)}, ensure_ascii=False)
                    result_event = {"type": "tool_result", "name": name, "error": str(exc)}
                tool_events.append(result_event)
                if on_tool:
                    on_tool(result_event)
                messages.append({"role": "tool", "tool_call_id": tool_call.get("id", ""), "content": result_text})
        else:
            content = content or "工具调用轮次已达上限，请缩小任务范围或补充更明确的路径。"
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        error_text = f"模型返回 HTTP {exc.code}: {body[:500]}"
    except urllib.error.URLError as exc:
        error_text = (
            f"无法连接模型（{url}）：{exc.reason}。"
            "请先启动规划服务；非默认地址可设置 LZY_PLANNER_URL。"
        )
    except RuntimeError as exc:
        error_text = str(exc)
    except Exception as exc:  # 兜底，保证会话也落盘
        error_text = f"未预期错误：{exc}"

    elapsed_ms = int((time.monotonic() - started) * 1000)
    save_session(
        user_input=text,
        system_prompt=system,
        output=content,
        base_url=base_url,
        model=model,
        status="error" if error_text else "ok",
        error=error_text,
        elapsed_ms=elapsed_ms,
        history=history,
        reasoning=reasoning,
        turn=len(history or []) // 2 + 1,
        usage=usage,
        tool_events=tool_events,
        rounds=rounds,
    )
    if error_text:
        raise RuntimeError(error_text)
    return {"content": content, "reasoning": reasoning, "usage": usage}


def call_model(text: str, base_url: str, model: str, timeout: int, system_prompt: str | None = None) -> str:
    """命令行兼容入口：只返回正文。"""
    return call_model_turn(text, base_url, model, timeout, system_prompt=system_prompt)["content"]


def main() -> int:
    parser = argparse.ArgumentParser(description="自然语言 → 可执行任务文档")
    parser.add_argument("input", nargs="?", default="-", help="输入文件；缺省或 - 表示 stdin")
    parser.add_argument("-o", "--output", help="输出 Markdown 文件；缺省输出到 stdout")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="OpenAI 兼容接口根地址")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="模型别名，默认 ornith")
    parser.add_argument("--timeout", type=int, default=600, help="请求超时秒数")
    args = parser.parse_args()

    text = read_input(args.input).strip()
    if not text:
        print("错误：输入为空", file=sys.stderr)
        return 2

    try:
        document = call_model(text, args.base_url, args.model, args.timeout)
    except (RuntimeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    if args.output:
        Path(args.output).write_text(document + "\n", encoding="utf-8")
        print(f"已写入 {args.output}", file=sys.stderr)
    else:
        print(document)
    if LAST_SESSION_PATH is not None:
        print(f"会话记录：{LAST_SESSION_PATH}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
