"""运行时配置。WSL/Linux 环境；值来自环境变量，缺省合理。"""
from __future__ import annotations

import os
from pathlib import Path


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value is not None else default


class Settings:
    """集中配置，全部可由环境变量覆盖（start.sh 注入）。"""

    # 后端监听：仅本机回环，不暴露局域网
    host: str = _env("LZY_HOST", "127.0.0.1")
    port: int = int(_env("LZY_PORT", "8765"))

    # 静态 token 必填；只由 start.sh 从 token 文件注入
    token: str = _env("LZY_TOKEN", "")

    # 项目根（backend 的上一级），web/ 静态资源与数据目录相对它定位
    root: Path = Path(_env("LZY_ROOT", str(Path(__file__).resolve().parents[2])))
    web_dir: Path = root / "web"
    data_dir: Path = Path(_env("LZY_DATA_DIR", str(root / "backend" / "data")))

    # SQLite 索引库
    db_path: Path = Path(_env("LZY_DB", str(data_dir / "workbench.db")))

    # 四个模块本地 git 仓库根目录；start.sh 从 exe 目录推导注入
    modules_root: Path = Path(_env("LZY_MODULES_ROOT", str(root / "data" / "modules")))

    # opencode 全局 serve（后续会话操作用）
    opencode_serve: str = _env("LZY_OPENCODE_SERVE", "http://127.0.0.1:49374")

    @classmethod
    def ensure_dirs(cls) -> None:
        cls.data_dir.mkdir(parents=True, exist_ok=True)

    # ── 运行时设定（前端可改、持久化到 data_dir/settings.json） ──
    @property
    def runtime_file(self) -> Path:
        return self.data_dir / "settings.json"

    def load_runtime(self) -> dict[str, str]:
        """读运行时设定；缺省返回内网 provider（§2.1 默认内网）。"""
        default = {"network": "lan-llm"}
        try:
            import json
            if self.runtime_file.exists():
                data = json.loads(self.runtime_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    default.update({k: str(v) for k, v in data.items()})
        except (ValueError, OSError):
            pass
        return default

    def save_runtime(self, values: dict[str, str]) -> dict[str, str]:
        """合并写回运行时设定（只接受已知键）。"""
        import json
        allowed = {"network"}
        cur = self.load_runtime()
        for k, v in values.items():
            if k in allowed and v:
                cur[k] = str(v)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_file.write_text(
            json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        return cur


settings = Settings()
