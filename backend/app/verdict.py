"""结构化判定协议（§6）：解析评审输出末尾的 verdict YAML。

约定：评审输出以如下 YAML 结构结尾
    verdict: PASS | MINOR | MAJOR | REJECT
    divergence: none | minor | major   # 仅方案比较/评审时使用
    blocking: true | false
    reasons: |
      ...
    required_changes: |
      ...

- PASS 无问题；MINOR 有建议但不阻塞，写入最终报告待办。
- MAJOR / REJECT / blocking=true：阻塞，按流水线规则处理，不做模型间仲裁。
- divergence=major：两份方案严重分歧，融合步骤据此终止任务。
- 解析失败、字段缺失、结论矛盾一律按阻塞处理，终止任务。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import yaml

VERDICTS = ("PASS", "MINOR", "MAJOR", "REJECT")
DIVERGENCES = ("none", "minor", "major")

_CODE_BLOCK = re.compile(r"```(?:yaml|yml)?[ \t]*\n(.*?)\n[ \t]*```", re.S | re.I)
_VERDICT_FIELD = re.compile(r"(?m)^[ \t]*verdict:[ \t]*", re.I)


@dataclass
class Verdict:
    verdict: str
    divergence: str = "none"
    blocking: bool = False
    reasons: str = ""
    required_changes: str = ""
    parse_ok: bool = True
    error: str = ""

    @property
    def is_blocking(self) -> bool:
        """任一阻塞信号即阻塞：解析异常 / MAJOR / REJECT / blocking=true。"""
        return (not self.parse_ok) or self.verdict in ("MAJOR", "REJECT") or self.blocking

    @property
    def should_abort(self) -> bool:
        """是否终止任务：阻塞即终止；评审场景 divergence=major 亦终止。"""
        return self.is_blocking or self.divergence == "major"

    @property
    def has_notes(self) -> bool:
        """MINOR 建议——不阻塞，写入最终报告待办。"""
        return self.verdict == "MINOR"


def _extract_yaml(text: str) -> str | None:
    """取输出末尾的判定结构：优先最后一个 yaml 代码块，否则取 verdict: 起的裸段。"""
    blocks = _CODE_BLOCK.findall(text)
    if blocks:
        return blocks[-1]
    last = None
    for m in _VERDICT_FIELD.finditer(text):
        last = m
    if last is None:
        return None
    snippet = text[last.start():]
    # 裸 YAML 截到末尾，剥掉误带的尾部 markdown 围栏，避免污染解析
    snippet = re.sub(r"\n[ \t]*```[ \t]*\s*$", "\n", snippet)
    return snippet


def _to_blocking(raw: object, implied: bool) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("true", "yes"):
            return True
        if low in ("false", "no"):
            return False
    return implied


def parse_verdict(text: str) -> Verdict:
    """提取并解析 verdict 结构；失败/缺失/矛盾均返回阻塞结果，绝不抛异常。"""
    raw = _extract_yaml(text or "")
    if raw is None:
        return Verdict(verdict="REJECT", blocking=True, parse_ok=False,
                       error="未找到 verdict 结构")
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        return Verdict(verdict="REJECT", blocking=True, parse_ok=False,
                       error=f"verdict YAML 解析失败: {exc}")
    if not isinstance(data, dict):
        return Verdict(verdict="REJECT", blocking=True, parse_ok=False,
                       error="verdict 结构不是映射")

    verdict = str(data.get("verdict", "") or "").strip().upper()
    if verdict not in VERDICTS:
        return Verdict(verdict="REJECT", blocking=True, parse_ok=False,
                       error=f"verdict 字段缺失或非法: {data.get('verdict')!r}")

    divergence = str(data.get("divergence", "none") or "none").strip().lower()
    if divergence not in DIVERGENCES:
        divergence = "none"

    implied = verdict in ("MAJOR", "REJECT")
    blocking = _to_blocking(data.get("blocking"), implied)
    reasons = str(data.get("reasons", "") or "")
    required_changes = str(data.get("required_changes", "") or "")

    # 结论矛盾：verdict 语义与显式 blocking 相反——输出不可信，按阻塞处理
    explicit = data.get("blocking")
    if isinstance(explicit, (bool, str)) and blocking != implied:
        return Verdict(verdict=verdict, divergence=divergence, blocking=blocking,
                       reasons=reasons, required_changes=required_changes,
                       parse_ok=False,
                       error=f"结论矛盾: verdict={verdict} 与 blocking={blocking} 不一致")

    return Verdict(verdict=verdict, divergence=divergence, blocking=blocking,
                   reasons=reasons, required_changes=required_changes)
