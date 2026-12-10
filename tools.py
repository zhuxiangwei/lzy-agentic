"""工作台只读工具：时间感知、列目录、读文本文件。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "current_time",
            "description": "获取当前本地日期、时间、时区和星期。需要自然世界时间感知时调用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出指定目录下的文件和子目录。只读，不限定目录范围。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录路径，绝对路径或 ~ 开头的用户目录"},
                    "max_entries": {"type": "integer", "description": "最多返回条目数，默认 500", "default": 500},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取文本文件内容。只读，不限定路径范围；二进制文件会返回不支持说明。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件完整路径"},
                    "max_chars": {"type": "integer", "description": "最多返回字符数，默认 20000", "default": 20000},
                },
                "required": ["path"],
            },
        },
    },
]


def _now() -> dict:
    now = datetime.now().astimezone()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    return {
        "iso": now.isoformat(timespec="seconds"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "timezone": now.tzname() or "local",
        "weekday": weekdays[now.weekday()],
    }


def execute_tool(name: str, arguments: dict) -> dict:
    if name == "current_time":
        return _now()

    if name == "list_dir":
        path = Path(str(arguments["path"])).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"目录不存在：{path}")
        if not path.is_dir():
            raise NotADirectoryError(f"不是目录：{path}")
        max_entries = max(1, min(int(arguments.get("max_entries", 500)), 5000))
        entries = []
        try:
            children = sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        except OSError as exc:
            raise PermissionError(f"无法读取目录 {path}：{exc}") from exc
        for child in children[:max_entries]:
            try:
                stat = child.stat()
            except OSError:
                continue
            entries.append(
                {
                    "name": child.name,
                    "type": "dir" if child.is_dir() else "file",
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                }
            )
        return {"path": str(path), "count": len(entries), "entries": entries}

    if name == "read_file":
        path = Path(str(arguments["path"])).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"文件不存在：{path}")
        if not path.is_file():
            raise IsADirectoryError(f"不是文件：{path}")
        max_chars = max(1, min(int(arguments.get("max_chars", 20000)), 200000))
        size = path.stat().st_size
        data = path.read_bytes()
        text = None
        encoding = None
        for candidate in ("utf-8-sig", "gb18030", "utf-16"):
            try:
                text = data.decode(candidate)
                encoding = candidate
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            return {
                "path": str(path),
                "size": size,
                "error": "unsupported_binary_file",
                "message": "该文件无法按文本解码，可能是二进制或压缩格式；请把转换/解析写入执行规划。",
            }
        truncated = len(text) > max_chars
        return {
            "path": str(path),
            "size": size,
            "encoding": encoding,
            "truncated": truncated,
            "content": text[:max_chars],
        }

    raise ValueError(f"未对接的工具：{name}")


def tool_result_text(name: str, arguments: dict) -> str:
    return json.dumps(execute_tool(name, arguments), ensure_ascii=False)
