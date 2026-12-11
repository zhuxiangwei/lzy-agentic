#!/usr/bin/env python3
"""生成 web/assets/ 太空贴图素材（太阳系超远视角构图）。

构图：太阳在画面外左侧（不出现，仅提供光照方向）；轨道表现为以画外左为圆心的
细弧（CSS 层）；地球+月球为中景焦点，木星为超远 picks；背景为纯星场。

产物：
  bg-stars.webp        纯星场底图：深黑底 + 色温星等分布 + 少量中等亮星芒 + 暗角
  earth.webp           地球盘（海洋/大陆/云 wisps/极冠/晨昏线，左侧受光）
  jupiter.webp         木星盘（淡纬向带纹 + 大红斑弱化版，左侧受光）
  saturn.webp          土星盘（环系烘进贴图的小尺寸Sprite，左侧受光）
  mercury/venus/mars.webp  小行星盘（岩质/云层/锈色，左侧受光）
  moon-p00..p31.webp   月球相位序列（32 帧，新→满→新，与画外太阳方向一致）
  star-cool.png / star-warm.png  星点精灵（canvas 动态层用）

重跑即可再生（固定种子）。盘体几何与 web/styles.css 的 vmin 尺寸解耦：
贴图只负责天体本身，屏幕尺寸/位置由 CSS 锚点控制。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "web" / "assets"

# 画外太阳方向（图面坐标，y 向下；z 朝观察者）：所有盘体共用，保证光照一致
SUN = np.array([-0.78, -0.22, 0.58])
SUN = SUN / np.linalg.norm(SUN)
SUN2D = SUN[:2] / np.linalg.norm(SUN[:2])

F32 = np.float32


# ── 噪声基元 ────────────────────────────────────────────────
def fbm(h: int, w: int, beta: float, seed: int,
        fx: float = 1.0, fy: float = 1.0) -> np.ndarray:
    """带限 fBm（功率谱 ∝ f^-beta）。FFT 生成，天然周期无缝。"""
    seed = int(abs(seed) * 100003) % 4294967295
    rng = np.random.default_rng(seed)
    F = np.fft.rfft2(rng.standard_normal((h, w), dtype=np.float64))
    gy = np.fft.fftfreq(h)[:, None] * fy
    gx = np.fft.rfftfreq(w)[None, :] * fx
    f = np.hypot(gx, gy)
    amp = np.zeros_like(f)
    amp[1:, :] = np.maximum(f[1:, :], 1e-4) ** (-beta / 2.0)
    field = np.fft.irfft2(F * amp, s=(h, w)).astype(F32)
    lo, hi = field.min(), field.max()
    return (field - lo) / max(hi - lo, 1e-9)


def smooth(t: np.ndarray) -> np.ndarray:
    return t * t * (3 - 2 * t)


def _disc(n: int, r: float):
    yy, xx = np.mgrid[0:n, 0:n].astype(F32)
    dx, dy = (xx - n / 2) / r, (yy - n / 2) / r
    d = np.hypot(dx, dy)
    nz = np.sqrt(np.clip(1 - dx * dx - dy * dy, 0, 1))
    return dx, dy, d, nz


def _save_rgba(rgba: np.ndarray, name: str, quality: int):
    img = (np.clip(rgba, 0, 1) * 255).astype(np.uint8)
    Image.fromarray(img, "RGBA").save(OUT / name, "WEBP", quality=quality, method=6)


def _phase(n: int, dx: np.ndarray, dy: np.ndarray, nz: np.ndarray):
    """漫反射 / 边缘光 / 夜面辉光三件套（左侧受光）。"""
    diffuse = np.clip(dx * SUN[0] + dy * SUN[1] + nz * SUN[2], 0, 1) ** 0.92
    rim = (1 - nz) ** 2.6 * np.clip(diffuse * 1.6, 0, 1)
    airglow = (1 - nz) ** 3 * (1 - diffuse)
    return diffuse, rim, airglow


# ── 纯星场底图 ──────────────────────────────────────────────
def gen_bg_stars():
    H, W = 1080, 1920
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    d = np.hypot(xx - W * 0.5, yy - H * 0.45) / (max(W, H) * 0.9)
    lo = np.array([0, 1, 3], F32) / 255
    hi = np.array([2, 4, 10], F32) / 255
    rgb = lo + (hi - lo) * np.clip(1 - d, 0, 1)[:, :, None] ** 1.5

    rng = np.random.default_rng(77)
    palette = np.array([
        (155, 178, 255), (170, 196, 255), (226, 240, 255),
        (240, 246, 255), (255, 244, 230), (255, 224, 190), (255, 204, 178),
    ], F32) / 255
    probs = np.array([0.05, 0.16, 0.30, 0.27, 0.12, 0.07, 0.03])

    def splat(x, y, sigma, color, amp):
        r = int(sigma * 4) + 1
        x0, x1 = max(int(x) - r, 0), min(int(x) + r + 1, W)
        y0, y1 = max(int(y) - r, 0), min(int(y) + r + 1, H)
        if x0 >= x1 or y0 >= y1:
            return
        gy, gx = np.mgrid[y0:y1, x0:x1].astype(F32)
        g = np.exp(-((gx - x) ** 2 + (gy - y) ** 2) / (2 * sigma * sigma))
        rgb[y0:y1, x0:x1] += color[None, None, :] * (g * amp)[:, :, None]

    # 稀疏星点：纯黑底上的"几颗星"，不做满铺星场
    for _ in range(400):
        x, y = rng.random() * W, rng.random() * H
        mag = rng.random() ** 2.6
        splat(x, y, 0.42 + mag * 1.0,
              palette[rng.choice(len(palette), p=probs)], 0.08 + mag * 0.7)

    # 中等亮星：bloom + 十字星芒（不出现"像太阳"的超亮源）
    for _ in range(5):
        x, y = rng.random() * W, rng.random() * H
        bm = 0.35 + rng.random() * 0.4
        col = palette[rng.integers(2, 6)]
        splat(x, y, 2.2, np.array([1, 1, 1], F32), 0.5 * bm)
        splat(x, y, 6.5, col, 0.2 * bm)
        L = int(20 + 26 * bm)
        t = np.arange(-L, L + 1, dtype=F32)
        fall = np.exp(-np.abs(t) / (L * 0.42)) * (0.2 * bm)
        row = np.clip(int(y) - 1, 0, H - 1)
        cx0 = np.clip(int(x) - L, 0, W - 1)
        n = min(len(t), W - cx0)
        rgb[row, cx0:cx0 + n] += col[None, :] * fall[:n, None]
        coly = np.clip(int(x) - 1, 0, W - 1)
        y0 = max(int(y) - L, 0)
        y1 = min(int(y) + L + 1, H)
        off = max(L - int(y), 0)
        rgb[y0:y1, coly] += col[None, :] * fall[off:off + (y1 - y0), None]

    vig = 1.0 - 0.35 * np.clip((np.hypot(xx - W * 0.5, yy - H * 0.45)
                               / (max(W, H) * 0.95) - 0.3) / 0.8, 0, 1) ** 1.4
    rgb *= vig[:, :, None]
    Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8), "RGB").save(
        OUT / "bg-stars.webp", "WEBP", quality=84, method=6)


# ── 地球 ────────────────────────────────────────────────────
def gen_earth():
    n, r = 256, 104
    dx, dy, d, nz = _disc(n, r)
    cont = fbm(n, n, 3.0, 101, 1.6, 1.6)
    land = smooth(np.clip((cont - 0.52) * 6, 0, 1))
    dry = fbm(n, n, 3.0, 103, 2.0, 2.0)
    land_col = (np.array([74, 96, 70], F32) * (1 - dry)[:, :, None]
                + np.array([140, 120, 84], F32) * dry[:, :, None]) / 255
    col = (np.array([18, 52, 96], F32) / 255)[None, None, :] * (1 - land)[:, :, None] \
        + land_col * land[:, :, None]
    polar = np.clip((np.abs(dy) - 0.80) / 0.2, 0, 1)
    col = col * (1 - polar)[:, :, None] + (np.array([225, 235, 245], F32) / 255) * polar[:, :, None]
    clouds = np.clip((fbm(n, n, 3.2, 105, fx=2.4, fy=0.6) - 0.55) * 3.2, 0, 1) * 0.5
    col = col * (1 - clouds)[:, :, None] + (np.array([235, 242, 250], F32) / 255) * clouds[:, :, None]

    diffuse, rim, airglow = _phase(n, dx, dy, nz)
    col = col * (0.05 + 1.2 * diffuse)[:, :, None]
    col += (np.array([90, 160, 255], F32) / 255) * (rim * 0.9)[:, :, None]
    col += (np.array([30, 60, 110], F32) / 255) * (airglow * 0.4)[:, :, None]

    rgba = np.zeros((n, n, 4), F32)
    rgba[:, :, :3] = np.clip(col, 0, 1)
    rgba[:, :, 3] = np.clip((1 - d) * r / 1.2 + 0.5, 0, 1)
    _save_rgba(rgba, "earth.webp", 90)


# ── 木星 ────────────────────────────────────────────────────
def gen_jupiter():
    n, r = 220, 92
    dx, dy, d, nz = _disc(n, r)
    turb = fbm(n, n, 3.0, 111, fx=2.2, fy=0.4)
    zone = np.clip(dy * 0.5 + 0.5 + (turb - 0.5) * 0.8 + 0.05 * np.sin(dy * 9 + turb * 5), 0, 1)
    stops = np.array([0.00, 0.30, 0.55, 0.78, 1.00])
    cols = np.array([[70, 52, 40], [120, 92, 66], [168, 138, 108],
                     [206, 182, 152], [232, 214, 188]], F32) / 255
    col = np.zeros((n, n, 3), F32)
    flat = zone.ravel()
    for ch in range(3):
        col[:, :, ch] = np.interp(flat, stops, cols[:, ch]).reshape(n, n)
    sd = np.hypot((dx - 0.30) / 0.26, (dy + 0.15) / 0.10)   # 大红斑（弱化）
    col += (np.array([168, 96, 70], F32) / 255) * (np.exp(-sd * sd) * 0.45)[:, :, None]

    diffuse, rim, airglow = _phase(n, dx, dy, nz)
    col = col * (0.05 + 1.1 * diffuse)[:, :, None]
    col += (np.array([150, 170, 200], F32) / 255) * (rim * 0.5)[:, :, None]
    col += (np.array([40, 46, 60], F32) / 255) * (airglow * 0.35)[:, :, None]

    rgba = np.zeros((n, n, 4), F32)
    rgba[:, :, :3] = np.clip(col, 0, 1)
    rgba[:, :, 3] = np.clip((1 - d) * r / 1.2 + 0.5, 0, 1)
    _save_rgba(rgba, "jupiter.webp", 90)


# ── 月球相位序列（8 帧，新→满→新）──────────────────────────
# 相位角 E = 月球方位与画外太阳方向（左）的夹角：E=0 新月（全暗），
# E=π 满月（全亮）。明暗界在盘面上的投影为椭圆弧 x = -cos(E)·R·√(1-y²/R²)。
def gen_moon_phases():
    n, r = 96, 44
    yy, xx = np.mgrid[0:n, 0:n].astype(F32)
    dx, dy = (xx - n / 2) / r, (yy - n / 2) / r
    d = np.hypot(dx, dy)
    disc = d <= 1
    alb = 0.55 + 0.45 * fbm(n, n, 3.2, 71.3)
    cr = 1.0 - np.abs(2.0 * fbm(n, n, 3.4, 71.9, 2.2, 2.2) - 1.0)
    alb *= 0.78 + 0.22 * cr
    limb = np.sqrt(np.clip(1 - dx * dx - dy * dy, 0, 1))
    for k in range(32):
        E = k * np.pi / 16
        term = -np.cos(E) * limb                     # 明暗界 x 位置（归一化）
        lit = smooth(np.clip((term - dx) / 0.04 + 0.5, 0, 1)) * disc
        col = (np.array([168, 174, 186], F32) / 255) * alb[:, :, None] * lit[:, :, None]
        col += (np.array([7, 10, 18], F32) / 255) * (disc * (1 - lit))[:, :, None]
        rgba = np.zeros((n, n, 4), F32)
        rgba[:, :, :3] = np.clip(col, 0, 1)
        rgba[:, :, 3] = np.clip((1 - d) * r / 1.2 + 0.5, 0, 1)
        _save_rgba(rgba, f"moon-p{k:02d}.webp", 88)


# ── 小行星盘：水星 / 金星 / 火星 ────────────────────────────
def _rocky(name, n, r, seed, cols, clouds=0.0):
    dx, dy, d, nz = _disc(n, r)
    base = fbm(n, n, 3.1, seed, 1.8, 1.8)
    col = np.zeros((n, n, 3), F32)
    stops = np.array([0.00, 0.5, 1.00])
    c = np.array(cols, F32) / 255
    flat = base.ravel()
    for ch in range(3):
        col[:, :, ch] = np.interp(flat, stops, c[:, ch]).reshape(n, n)
    if clouds:
        cl = np.clip((fbm(n, n, 3.2, seed + 2, fx=2.2, fy=0.6) - 0.55) * 3, 0, 1) * clouds
        col = col * (1 - cl)[:, :, None] + (np.array([236, 238, 232], F32) / 255) * cl[:, :, None]
    diffuse, rim, airglow = _phase(n, dx, dy, nz)
    col = col * (0.05 + 1.15 * diffuse)[:, :, None]
    col += (np.array([120, 160, 220], F32) / 255) * (rim * 0.5)[:, :, None]
    col += (np.array([20, 30, 55], F32) / 255) * (airglow * 0.3)[:, :, None]
    rgba = np.zeros((n, n, 4), F32)
    rgba[:, :, :3] = np.clip(col, 0, 1)
    rgba[:, :, 3] = np.clip((1 - d) * r / 1.2 + 0.5, 0, 1)
    _save_rgba(rgba, name, 90)


# ── 土星：环系烘进 Sprite（小尺寸下环只是细节）──────────────
def gen_saturn():
    n, r = 160, 34
    yy, xx = np.mgrid[0:n, 0:n].astype(F32)
    dx, dy = (xx - n / 2) / r, (yy - n / 2) / r
    d = np.hypot(dx, dy)
    nz = np.sqrt(np.clip(1 - dx * dx - dy * dy, 0, 1))
    turb = fbm(n, n, 3.0, 121, fx=2.2, fy=0.4)
    zone = np.clip(dy * 0.5 + 0.5 + (turb - 0.5) * 0.7, 0, 1)
    cols = np.array([[96, 82, 58], [148, 128, 96], [190, 170, 134],
                     [216, 200, 168]], F32) / 255
    col = np.zeros((n, n, 3), F32)
    flat = zone.ravel()
    for ch in range(3):
        col[:, :, ch] = np.interp(flat, np.array([0.0, 0.33, 0.66, 1.0]),
                                  cols[:, ch]).reshape(n, n)
    diffuse, rim, _ = _phase(n, dx, dy, nz)
    body = col * (0.06 + 1.1 * diffuse)[:, :, None]
    body += (np.array([150, 160, 180], F32) / 255) * (rim * 0.4)[:, :, None]

    # 环：椭圆环带（rx=1.9r, ry=0.5r, 倾角 -0.3），前后两半分别压/盖本体
    tilt = -0.3
    ct, st = np.cos(tilt), np.sin(tilt)
    qx = (xx - n / 2) * ct - (yy - n / 2) * st
    qy = (xx - n / 2) * st + (yy - n / 2) * ct
    rr = np.hypot(qx, qy * 1.9 / 0.5) / (1.9 * r)
    ring_a = np.clip((rr - 0.52) / 0.06, 0, 1) * np.clip((1.02 - rr) / 0.08, 0, 1)
    ring_a *= 0.5 + 0.3 * fbm(n, n, 3.1, 123, fx=0.03, fy=6.0)
    ring_col = (np.array([186, 176, 150], F32) / 255)
    ring_rgb = ring_col[None, None, :] * (0.5 + 0.5 * diffuse)[:, :, None]
    out = np.zeros((n, n, 4), F32)
    front = qy > 0
    # 后环（本体下）
    m = (~front)
    out[:, :, :3] = np.where(m[:, :, None], ring_rgb, out[:, :, :3])
    out[:, :, 3] = np.where(m, ring_a, 0)
    # 本体（压后环）
    ba = np.clip((1 - d) * r / 1.2 + 0.5, 0, 1)
    out[:, :, :3] = np.where(ba[:, :, None] > 0, body, out[:, :, :3])
    out[:, :, 3] = np.where(ba > 0, np.maximum(ba, out[:, :, 3]), out[:, :, 3])
    # 前环（盖本体）
    out[:, :, :3] = np.where(front[:, :, None], ring_rgb, out[:, :, :3])
    out[:, :, 3] = np.where(front, np.maximum(ring_a, out[:, :, 3]), out[:, :, 3])
    out[:, :, :3] = np.clip(out[:, :, :3], 0, 1)
    _save_rgba(out, "saturn.webp", 90)


# ── 空间算力太空站（天枢视觉锚点）──────────────────────────
def gen_station():
    n = 256
    yy, xx = np.mgrid[0:n, 0:n].astype(F32)
    x, y = xx - n / 2, yy - n / 2
    lit = 0.62 + 0.38 * np.clip(-x / 90 + 0.5, 0, 1)     # 画外太阳在左
    rgba = np.zeros((n, n, 4), F32)
    hull = np.array([96, 110, 130], F32) / 255
    dark = np.array([52, 62, 80], F32) / 255
    panel = np.array([34, 56, 96], F32) / 255
    panel_hi = np.array([70, 110, 170], F32) / 255

    def put(mask, color, amp=1.0):
        color = np.asarray(color, F32)
        rgba[:, :, :3] = np.where(mask[:, :, None], color[None, None, :], rgba[:, :, :3])
        rgba[:, :, 3] = np.where(mask, np.maximum(rgba[:, :, 3], amp), rgba[:, :, 3])

    # 太阳翼（左右）+ 栅格纹
    for sgn in (-1, 1):
        wing = (np.abs(x - sgn * 74) < 34) & (np.abs(y - 4) < 20)
        grid = ((np.abs(x - sgn * 74) % 8) < 1.2) | ((np.abs(y - 4) % 8) < 1.2)
        put(wing, np.where(grid[:, :, None], panel_hi, panel))
        put((np.abs(x - sgn * 40) < 3) & (np.abs(y - 4) < 6), dark)   # 翼梁
    # 主桁架
    put((np.abs(y - 4) < 4) & (np.abs(x) < 44), dark)
    # 中央舱体（竖置圆角柱）
    hub = (np.abs(x) < 11) & (np.abs(y + 6) < 40)
    cap = (np.abs(x) < 11) & (np.abs(y + 46) < 6) & (np.abs(x) + np.abs(y + 46) < 17)
    put(hub | cap, hull)
    put((np.abs(x) < 5) & (y < -46) & (y > -62), dark)                 # 对接节点
    # 通信碟
    dish = (x ** 2 / 15 ** 2 + (y + 52) ** 2 / 8 ** 2) < 1
    put(dish, hull)
    put((np.abs(x) < 1.5) & (y < -40) & (y > -52), dark)
    # 算力辉光（冷青，极淡）+ 结构描边
    glow = np.exp(-(x ** 2 + (y + 4) ** 2) / (2 * 60 ** 2)) * 0.10
    rgba[:, :, :3] += np.array([70, 160, 200], F32) / 255 * glow[:, :, None]
    rgba[:, :, 3] = np.maximum(rgba[:, :, 3], glow)
    # 指示灯：桁架端冷青、舱体窗暖琥珀
    def dot(cx, cy, col, rad=2.2):
        m = ((x - cx) ** 2 + (y - cy) ** 2) < rad * rad
        put(m, col)
    dot(-44, 4, (110, 230, 240))
    dot(44, 4, (110, 230, 240))
    dot(0, -52, (255, 120, 120), 1.6)
    for wy in (-28, -14, 0, 14):
        dot(-4, wy, (255, 205, 130), 1.8)
        dot(4, wy + 7, (255, 205, 130), 1.8)
    # 受光调制
    rgba[:, :, :3] *= lit[:, :, None]
    _save_rgba(rgba, "station.webp", 92)


# ── 星点精灵 ────────────────────────────────────────────────
def gen_star_sprites():
    s = 64
    yy, xx = np.mgrid[0:s, 0:s].astype(F32)
    dx, dy = xx - s / 2 + 0.5, yy - s / 2 + 0.5
    d2 = dx * dx + dy * dy
    d = np.sqrt(d2)
    core = np.exp(-d2 / (2 * 2.0 ** 2))
    halo = np.exp(-d / 6.5) * 0.38
    spike = (np.exp(-np.abs(dx) / 12) * np.exp(-dy * dy / (2 * 0.85 ** 2))
             + np.exp(-np.abs(dy) / 12) * np.exp(-dx * dx / (2 * 0.85 ** 2))) * 0.5
    for name, col in [("star-cool.png", (205, 228, 255)),
                      ("star-warm.png", (255, 228, 195))]:
        a = np.clip(core + halo + spike, 0, 1)
        rgba = np.zeros((s, s, 4), F32)
        rgba[:, :, :3] = np.array(col, F32) / 255
        rgba[:, :, 3] = a
        _save_rgba(rgba, name, 90)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    gen_bg_stars()
    gen_earth()
    gen_jupiter()
    _rocky("mercury.webp", 96, 40, 131, [(70, 66, 62), (110, 104, 96), (150, 142, 130)])
    _rocky("venus.webp", 112, 44, 133, [(150, 120, 84), (196, 168, 124), (228, 208, 168)], clouds=0.45)
    _rocky("mars.webp", 104, 40, 137, [(96, 48, 34), (148, 78, 52), (196, 122, 84)])
    gen_saturn()
    gen_moon_phases()
    gen_station()
    gen_star_sprites()
    for p in sorted(OUT.iterdir()):
        print(f"  {p.name:22s} {p.stat().st_size / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
