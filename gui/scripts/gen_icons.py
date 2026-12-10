#!/usr/bin/env python3
"""生成 Tauri 打包所需图标（科幻风格：核心 + 双环，呼应 web 前端 brand-mark）。
仅依赖 Pillow。输出 gui/src-tauri/icons/ 下的 32/128/256 PNG 与 Windows ICO。"""
from pathlib import Path
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "src-tauri" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

BG = (8, 12, 20, 255)        # 深空底色
CYAN = (94, 234, 212, 255)   # 主色：青
BLUE = (90, 140, 255, 255)   # 辅色：蓝
DIM = (40, 70, 90, 255)


def render(size: int) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), BG)
    d = ImageDraw.Draw(img)
    cx = cy = s / 2

    def box(ratio):
        r = s * ratio
        return [cx - r, cy - r, cx + r, cy + r]

    # 外环 / 内环
    d.ellipse(box(0.40), outline=DIM, width=max(2, int(s * 0.018)))
    d.ellipse(box(0.30), outline=CYAN, width=max(2, int(s * 0.022)))
    # 弧线点缀（两段）
    d.arc(box(0.40), start=200, end=320, fill=CYAN, width=max(2, int(s * 0.022)))
    d.arc(box(0.40), start=20, end=140, fill=BLUE, width=max(2, int(s * 0.022)))
    # 核心
    r = s * 0.13
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=CYAN)
    r2 = s * 0.06
    d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=BG)
    return img


for sz in (32, 128, 256):
    render(sz).save(OUT / (f"{sz}x{sz}.png" if sz != 256 else "128x128@2x.png"))

# Windows ICO：内嵌 256 与 32 两种尺寸
ico = render(256)
ico.save(OUT / "icon.ico", format="ICO", sizes=[(256, 256), (128, 128), (32, 32)])

for f in sorted(OUT.iterdir()):
    print(f.name, f.stat().st_size, "bytes")
