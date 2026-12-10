#!/usr/bin/env python3
"""查询推理机实际提供的模型列表。

自审：
1. 只读配置文件，不发修改请求。
2. 只调用 /v1/models，不消耗推理额度。
3. 输出中不打印 apiKey。
"""

import json
import urllib.request
from pathlib import Path

CONFIG = Path("/home/zxw/.config/opencode/opencode.jsonc")


def load_config() -> dict:
    text = CONFIG.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("//")]
    return json.loads("\n".join(lines))


cfg = load_config()
provider = cfg["provider"]["local-llm"]
base = provider["options"]["baseURL"].rstrip("/")
key = provider["options"]["apiKey"]

print("baseURL:", base)
print("apiKey :", key[:6] + "…" + key[-4:])
print()

req = urllib.request.Request(base + "/models")
req.add_header("Authorization", "Bearer " + key)
try:
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode())
    items = data.get("data", data if isinstance(data, list) else [])
    print("模型数量:", len(items))
    for item in items:
        model_id = item.get("id") if isinstance(item, dict) else str(item)
        owner = item.get("owned_by", "") if isinstance(item, dict) else ""
        print("  ", model_id, owner)
except Exception as exc:
    print("查询失败:", type(exc).__name__, exc)
