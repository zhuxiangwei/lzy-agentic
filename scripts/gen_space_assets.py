#!/usr/bin/env python3
"""生成 web/assets/ 太空贴图素材（EVE/SC/SE 画风，离线烘焙，运行时零绘制开销）。

产物：
  bg-deep.webp            深空底层： painterly 星云 + 银河尘带 + 星场 + 左上恒星
  planet-back/body/front  带环气态巨行星三层（后环/本体/前环，含大气辉光与环影）
  clouds.webp             行星云带纹理（水平无缝，供自转动画）
  moon.webp / galaxy.webp 卫星 / 远景旋涡星系
  star-cool.png / star-warm.png  星点精灵（canvas 动态层用）

重跑即可再生（固定种子）。几何常量与 web/app.js、web/styles.css 对齐：
  行星图 S=1900，行星半径 R=560 → 行星盘占图 58.95%（云带层/辉光层定位用）。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "web" / "assets"

S = 1900          # 行星三层图像边长
R = 560           # 行星半径（像素）
CX = CY = S / 2
RING_RX = R * 1.42
RING_RY = R * 0.26
RING_TILT = 0.34  # 环系倾角（弧度）：左缘抬进画面，环系才可见
SUN2D = np.array([-0.72, -0.69])  # 行星→太阳方向（图面坐标，y 向下）
SUN3D = np.array([-0.60, -0.58, 0.55])
SUN3D = SUN3D / np.linalg.norm(SUN3D)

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


def sample(field: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """双线性采样（越界 clamp），用于域扭曲。"""
    h, w = field.shape
    x0 = np.floor(xs).astype(np.int64)
    y0 = np.floor(ys).astype(np.int64)
    x0c, x1c = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1)
    y0c, y1c = np.clip(y0, 0, h - 1), np.clip(y0 + 1, 0, h - 1)
    fxv, fyv = (xs - x0).astype(F32), (ys - y0).astype(F32)
    return (field[y0c, x0c] * (1 - fxv) * (1 - fyv)
            + field[y0c, x1c] * fxv * (1 - fyv)
            + field[y1c, x0c] * (1 - fxv) * fyv
            + field[y1c, x1c] * fxv * fyv)


def smooth(t: np.ndarray) -> np.ndarray:
    return t * t * (3 - 2 * t)


# ── 深空底层 ────────────────────────────────────────────────
def nebula_cloud(H, W, cx, cy, rx, ry, seed, strength, swirl=0.20):
    """域扭曲丝状星云：返回 (alpha, val) —— val 用于冷暖双色调色。"""
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    u = (xx - cx * W) / rx
    v = (yy - cy * H) / ry
    mask = np.clip(1.0 - np.hypot(u, v), 0, 1) ** 1.35

    w1 = fbm(H, W, 2.8, seed + 1, 0.55, 0.55)
    w2 = fbm(H, W, 2.8, seed + 2, 0.55, 0.55)
    base = fbm(H, W, 2.9, seed, 0.9, 0.9)
    xs = xx + (w1 - 0.5) * swirl * W
    ys = yy + (w2 - 0.5) * swirl * W
    warped = sample(base, xs, ys)

    rid = 1.0 - np.abs(2.0 * fbm(H, W, 3.4, seed + 3, 1.5, 1.5) - 1.0)
    val = 0.60 * warped + 0.55 * rid * np.sqrt(np.clip(warped, 0, 1))
    lane = fbm(H, W, 2.6, seed + 4, 0.8, 0.8)
    val -= np.clip(lane - 0.50, 0, 1) * 0.95
    val = np.clip((val - 0.335) * 2.0, 0, 1) * mask
    val = smooth(np.clip(val * 1.15, 0, 1)) * strength
    return val.astype(F32), np.clip(warped, 0, 1).astype(F32)


def gen_bg_deep() -> Image.Image:
    H, W = 1080, 1920
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    rgb = np.zeros((H, W, 3), dtype=F32)

    # 1) 深空底色：左上受光侧略亮
    d = np.hypot(xx - W * 0.20, yy - H * 0.14) / (max(W, H) * 1.05)
    base_lo = np.array([1, 2, 6], F32) / 255
    base_hi = np.array([10, 21, 38], F32) / 255
    rgb += base_lo + (base_hi - base_lo) * np.clip(1 - d, 0, 1)[:, :, None] ** 1.6

    # 2) painterly 星云（沿用既有构图：左青、右紫、右下青、暖核点缀）
    clouds = [
        (0.17, 0.40, 0.52, 0.52, 3.1, (24, 52, 92), (96, 158, 214), 0.62),
        (0.63, 0.22, 0.44, 0.42, 7.6, (34, 28, 74), (128, 108, 208), 0.44),
        (0.84, 0.64, 0.38, 0.40, 21.7, (18, 48, 66), (82, 158, 196), 0.34),
        (0.31, 0.30, 0.15, 0.16, 44.2, (120, 58, 22), (238, 152, 78), 0.55),
    ]
    for cx, cy, rx, ry, seed, tlo, thi, st in clouds:
        val, warmth = nebula_cloud(H, W, cx, cy, rx * W, ry * H,
                                   int(seed * 10), st)
        lo = np.array(tlo, F32) / 255
        hi = np.array(thi, F32) / 255
        rgb += (lo[None, None, :] * (1 - warmth[:, :, None])
                + hi[None, None, :] * warmth[:, :, None]) * val[:, :, None]

    # 3) 斜贯银河尘带（左上→右下）
    ang = 0.62
    ux = xx * np.cos(ang) + yy * np.sin(ang)
    uy = -xx * np.sin(ang) + yy * np.cos(ang)
    band = np.exp(-(uy / (min(W, H) * 0.16)) ** 2)
    band *= 0.55 + 0.45 * fbm(H, W, 2.7, 9.9, 0.25, 1.4)
    band -= np.clip(fbm(H, W, 2.8, 9.4, 0.3, 1.6) - 0.55, 0, 1) * 1.4  # 尘粒暗带
    band = np.clip(band, 0, 1)
    rgb += np.array([74, 102, 148], F32) / 255 * (band * 0.16)[:, :, None]

    # 4) 星场：幂律星等 + 色温分布；带内加密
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

    n_total = 2600
    for _ in range(n_total):
        x, y = rng.random() * W, rng.random() * H
        in_band = band[int(min(y, H - 1)), int(min(x, W - 1))]
        if rng.random() > 0.10 + 0.90 * in_band:
            continue
        mag = rng.random() ** 2.6          # 多暗少亮
        sigma = 0.55 + mag * 1.5
        amp = 0.10 + mag * 0.85
        splat(x, y, sigma, palette[rng.choice(len(palette), p=probs)], amp)

    # 5) 亮星：bloom + 十字星芒（位置手工散布，避开正中 UI 主视觉区）
    brights = [(0.16, 0.12, 1.0), (0.42, 0.20, 0.55), (0.72, 0.44, 0.5),
               (0.09, 0.62, 0.6), (0.55, 0.78, 0.45), (0.90, 0.16, 0.5),
               (0.28, 0.86, 0.4), (0.95, 0.52, 0.45)]
    for bx, by, bm in brights:
        x, y = bx * W, by * H
        col = palette[rng.integers(2, 5)]
        splat(x, y, 2.6, np.array([1, 1, 1], F32), 0.9 * bm + 0.25)
        splat(x, y, 7.5, col, 0.30 * bm)
        L = int(34 + 52 * bm)
        t = np.arange(-L, L + 1, dtype=F32)
        fall = np.exp(-np.abs(t) / (L * 0.42)) * (0.34 * bm)
        row = np.clip(int(y) - 1, 0, H - 1)
        colx = np.clip(int(x) - L, 0, W - 1)
        seg = rgb[row, colx:min(colx + len(t), W)]
        n = len(seg)
        seg += col[None, :] * fall[:n, None]
        coly = np.clip(int(x) - 1, 0, W - 1)
        segv = rgb[max(int(y) - L, 0):min(int(y) + L + 1, H), coly]
        m = len(segv)
        off = max(L - int(y), 0)
        segv += col[None, :] * fall[off:off + m, None]

    # 6) 暗角（聚焦左上光源方向）
    vd = np.hypot(xx - W * 0.32, yy - H * 0.30) / (max(W, H) * 0.95)
    vig = 1.0 - 0.55 * np.clip((vd - 0.35) / 0.75, 0, 1) ** 1.5
    rgb *= vig[:, :, None]

    return _to_img(np.clip(rgb, 0, 1), "RGB", W, H, webp_quality=82)


# ── 行星三层 ────────────────────────────────────────────────
def _ring_profile(r: np.ndarray) -> np.ndarray:
    """r: 归一化环半径（0=行星中心，1=环外缘）。返回不透明度剖面。"""
    a = np.zeros_like(r)
    a = np.where((r >= 0.704) & (r < 0.741), 0.16, a)           # C 环
    a = np.where((r >= 0.741) & (r < 0.771), 0.04, a)           # 间隙
    b_ring = ((r >= 0.771) & (r < 0.889)).astype(F32)
    a = np.where(b_ring, 0.62, a)
    a = np.where((r >= 0.889) & (r < 0.912), 0.07, a)           # Cassini 缝
    a_ring = ((r >= 0.912) & (r < 0.978)).astype(F32)
    a = np.where(a_ring, 0.42, a)
    a = np.where((r >= 0.947) & (r < 0.955), 0.08, a)           # Encke 隙
    edge = np.clip((1.0 - r) / 0.02, 0, 1) * np.clip((r - 0.704) / 0.012, 0, 1)
    return a * edge


def _ring_pixels():
    """返回 (back_rgb, back_a, front_rgb, front_a)：环系前后两半。"""
    yy, xx = np.mgrid[0:S, 0:S].astype(F32)
    dx, dy = xx - CX, yy - CY
    ct, st = np.cos(-RING_TILT), np.sin(-RING_TILT)
    qx = dx * ct - dy * st          # 旋回环系坐标系
    qy = dx * st + dy * ct
    rr = np.hypot(qx, qy * RING_RX / RING_RY) / RING_RX   # 归一化半径
    alpha = _ring_profile(rr)

    # 沿半径的一维细纹（环缕）：控制点插值，避免图像空间噪声破坏环状结构
    rng = np.random.default_rng(314)
    ctl = np.convolve(rng.standard_normal(512), np.ones(3) / 3, "same")
    ringlet = np.interp(rr * 511, np.arange(512), ctl)
    ringlet2 = np.interp(rr * 97, np.arange(98), rng.standard_normal(98))
    alpha = np.clip(alpha * (0.78 + 0.42 * ringlet + 0.22 * ringlet2), 0, 1)

    # 行星投影：环点朝太阳方向的光线穿过行星盘 → 环影（保留可见度，只压暗）
    v_x, v_y = CX - xx, CY - yy
    t = v_x * SUN2D[0] + v_y * SUN2D[1]
    perp = np.abs(v_x * SUN2D[1] - v_y * SUN2D[0])
    shadow = (t > 0) & (perp < R * 0.99)
    shade = np.where(shadow, 0.38, 1.0)

    col = np.array([176, 200, 228], F32) / 255
    lit = (0.55 + 0.45 * np.clip(-(qx / RING_RX), -1, 1))[:, :, None] ** 0.5
    rgb = col[None, None, :] * lit * shade[:, :, None]
    a = alpha * np.where(shadow, 0.8, 1.0)

    front = qy > 0
    out = []
    for m in (~front, front):
        rgba = np.zeros((S, S, 4), F32)
        rgba[:, :, :3] = np.clip(rgb, 0, 1)
        rgba[:, :, 3] = np.where(m, a, 0)
        out.append(rgba)
    return out  # [back, front]


def _planet_body():
    yy, xx = np.mgrid[0:S, 0:S].astype(F32)
    dx, dy = xx - CX, yy - CY
    d = np.hypot(dx, dy)
    nx, ny = dx / R, dy / R
    inside = d <= R
    nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))

    # 云带：水平拉伸的 fBm（fx 大 = 沿经度平滑、随纬度快变）+ 湍流扭曲
    turb = fbm(S, S, 3.0, 51.2, fx=2.6, fy=0.42)
    swirl = fbm(S, S, 2.7, 51.7, fx=1.5, fy=0.7)
    zone = np.clip(ny * 0.5 + 0.5 + (turb - 0.5) * 0.85 + (swirl - 0.5) * 0.3
                   + 0.06 * np.sin(ny * 7 + turb * 4), 0, 1)
    stops = np.array([0.00, 0.30, 0.55, 0.78, 1.00])
    cols = np.array([[8, 16, 28], [22, 48, 72], [58, 104, 134],
                     [128, 176, 202], [196, 222, 236]], F32) / 255
    albedo = np.zeros((S, S, 3), F32)
    flat = zone.ravel()
    for ch in range(3):
        albedo[:, :, ch] = np.interp(flat, stops, cols[:, ch]).reshape(S, S)
    # 细亮带纹
    lines = 0.5 + 0.5 * np.sin(ny * 34 + turb * 9)
    albedo *= (0.82 + 0.18 * lines)[:, :, None]
    # 极区压暗
    albedo *= (1 - 0.25 * np.clip((np.abs(ny) - 0.72) / 0.28, 0, 1))[:, :, None]
    # 风暴：暖色大椭圆 + 暗斑 + 小亮斑
    for sx, sy, sr, sa, scol in [(0.34, 0.10, 0.13, 0.30, (198, 180, 152)),
                                 (-0.45, -0.35, 0.08, 0.25, (26, 46, 66)),
                                 (0.10, -0.58, 0.05, 0.18, (150, 186, 206))]:
        sd = np.hypot((nx - sx) / (sr * 2.4), (ny - sy) / sr)
        albedo += np.array(scol, F32) / 255 * (np.exp(-sd * sd) * sa)[:, :, None]

    diffuse = np.clip(nx * SUN3D[0] + ny * SUN3D[1] + nz * SUN3D[2], 0, 1)
    diffuse = diffuse ** 0.92
    rim = (1 - nz) ** 2.6 * np.clip(diffuse * 1.6, 0, 1)
    airglow = (1 - nz) ** 3 * (1 - diffuse)
    # 夜面前向散射细弧（太阳在行星背后时的大气透光边）
    backlit = np.clip(-(dx / np.maximum(d, 1)) * SUN2D[0]
                      - (dy / np.maximum(d, 1)) * SUN2D[1], 0, 1) ** 2
    crescent = (1 - nz) ** 3.5 * (1 - diffuse) ** 0.5 * backlit

    col = albedo * (0.045 + 1.22 * diffuse)[:, :, None]
    col += np.array([146, 196, 244], F32) / 255 * (rim * 0.8)[:, :, None]
    col += np.array([38, 66, 116], F32) / 255 * (airglow * 0.35)[:, :, None]
    col += np.array([120, 170, 230], F32) / 255 * (crescent * 0.5)[:, :, None]

    rgba = np.zeros((S, S, 4), F32)
    rgba[:, :, :3] = np.clip(col, 0, 1)
    rgba[:, :, 3] = inside.astype(F32)
    # 软边（抗锯齿）
    rgba[:, :, 3] *= np.clip((R - d) / 1.5 + 0.5, 0, 1)

    # 大气外辉光（受光侧强）
    band = (d > R) & (d < R * 1.12)
    g = np.exp(-(d - R) / (R * 0.026))
    dirx, diry = dx / np.maximum(d, 1), dy / np.maximum(d, 1)
    lit = 0.05 + 0.95 * np.clip(dirx * SUN2D[0] + diry * SUN2D[1], 0, 1) ** 1.8
    ga = (g * lit * 0.42) * band
    glow_rgb = np.array([126, 182, 244], F32) / 255
    add_a = np.clip(ga, 0, 1)
    existing_a = rgba[:, :, 3]
    new_a = np.clip(existing_a + add_a * (1 - existing_a), 0, 1)
    mixed = np.where(new_a[:, :, None] > 1e-4,
                     (rgba[:, :, :3] * existing_a[:, :, None]
                      + glow_rgb[None, None, :] * add_a[:, :, None])
                     / np.maximum(new_a[:, :, None], 1e-4), 0)
    rgba[:, :, :3] = np.clip(mixed, 0, 1)
    rgba[:, :, 3] = new_a
    return rgba


def gen_planet():
    back, front = _ring_pixels()
    body = _planet_body()
    _save_rgba(body, "planet-body.webp", 88)
    _save_rgba(back, "planet-back.webp", 88)
    _save_rgba(front, "planet-front.webp", 88)


def _save_rgba(rgba: np.ndarray, name: str, quality: int):
    img = (np.clip(rgba, 0, 1) * 255).astype(np.uint8)
    Image.fromarray(img, "RGBA").save(OUT / name, "WEBP", quality=quality, method=6)


# ── 云带 / 卫星 / 星系 / 星点精灵 ───────────────────────────
def gen_clouds():
    H, W = 512, 1024
    c = fbm(H, W, 3.0, 61.1, fx=2.4, fy=0.5)
    rid = 1.0 - np.abs(2.0 * fbm(H, W, 3.2, 61.5, fx=3.0, fy=0.6) - 1.0)
    a = np.clip((0.55 * rid + 0.45 * c - 0.44) * 1.7, 0, 1) * 0.36
    a *= np.clip(np.sin(np.pi * np.mgrid[0:H, 0:W][0] / (H - 1)) * 1.6, 0, 1)  # 垂直淡出
    rgba = np.zeros((H, W, 4), F32)
    rgba[:, :, :3] = np.array([198, 219, 238], F32) / 255
    rgba[:, :, 3] = a
    _save_rgba(rgba, "clouds.webp", 80)


def gen_moon():
    S2 = 240
    yy, xx = np.mgrid[0:S2, 0:S2].astype(F32)
    dx, dy = (xx - S2 / 2) / (S2 * 0.44), (yy - S2 / 2) / (S2 * 0.44)
    d = np.hypot(dx, dy)
    nz = np.sqrt(np.clip(1 - dx * dx - dy * dy, 0, 1))
    alb = 0.52 + 0.48 * fbm(S2, S2, 3.0, 71.3)
    cr = 1.0 - np.abs(2.0 * fbm(S2, S2, 3.3, 71.9, 2.2, 2.2) - 1.0)
    alb *= 0.75 + 0.25 * cr
    diffuse = np.clip(dx * SUN3D[0] + dy * SUN3D[1] + nz * SUN3D[2], 0, 1) ** 0.9
    col = np.array([158, 166, 180], F32) / 255 * alb[:, :, None] * (0.05 + 1.1 * diffuse)[:, :, None]
    rgba = np.zeros((S2, S2, 4), F32)
    rgba[:, :, :3] = np.clip(col, 0, 1)
    rgba[:, :, 3] = np.clip((1 - d) * S2 * 0.44 / 1.5 + 0.5, 0, 1) * (d <= 1)
    _save_rgba(rgba, "moon.webp", 85)


def gen_galaxy():
    S3 = 340
    yy, xx = np.mgrid[0:S3, 0:S3].astype(F32)
    dx, dy = (xx - S3 / 2) / (S3 * 0.46), (yy - S3 / 2) / (S3 * 0.46)
    rot = 0.44
    rx = dx * np.cos(rot) - dy * np.sin(rot)
    ry = (dx * np.sin(rot) + dy * np.cos(rot)) / 0.52     # 盘面压扁
    r = np.hypot(rx, ry)
    phi = np.arctan2(ry, rx)
    arm_phase = phi - 2.7 * np.log(np.clip(r, 0.03, 3))
    arms = np.zeros_like(r)
    for off in (0.0, np.pi):
        da = np.abs(((arm_phase - off + np.pi) % (2 * np.pi)) - np.pi)
        arms += np.exp(-da * da / (2 * 0.42 ** 2))
    disc = np.exp(-r * 3.1)
    core = np.exp(-r * 13)
    mottle = 0.72 + 0.55 * fbm(S3, S3, 3.0, 81.8, 2.0, 2.0)
    I = (disc * (0.20 + 0.85 * arms * (0.35 + 0.65 * np.clip(r, 0, 1))) * mottle + core * 1.25) * 3.2
    warm = np.array([255, 232, 196], F32) / 255
    cool = np.array([148, 174, 236], F32) / 255
    mix = np.clip(r * 1.4, 0, 1)[:, :, None]
    col = warm * (1 - mix) + cool * mix
    rgba = np.zeros((S3, S3, 4), F32)
    rgba[:, :, :3] = np.clip(col[None, None, :] * np.clip(I, 0, 1.6)[:, :, None], 0, 1)
    rgba[:, :, 3] = np.clip(I, 0, 1) * 0.92
    _save_rgba(rgba, "galaxy.webp", 82)


def gen_star_sprites():
    S4 = 64
    yy, xx = np.mgrid[0:S4, 0:S4].astype(F32)
    dx, dy = xx - S4 / 2 + 0.5, yy - S4 / 2 + 0.5
    d2 = dx * dx + dy * dy
    d = np.sqrt(d2)
    core = np.exp(-d2 / (2 * 2.0 ** 2))
    halo = np.exp(-d / 6.5) * 0.38
    spike = (np.exp(-np.abs(dx) / 12) * np.exp(-dy * dy / (2 * 0.85 ** 2))
             + np.exp(-np.abs(dy) / 12) * np.exp(-dx * dx / (2 * 0.85 ** 2))) * 0.5
    for name, col in [("star-cool.png", (205, 228, 255)),
                      ("star-warm.png", (255, 228, 195))]:
        a = np.clip(core + halo + spike, 0, 1)
        rgba = np.zeros((S4, S4, 4), F32)
        rgba[:, :, :3] = np.array(col, F32) / 255
        rgba[:, :, 3] = a
        _save_rgba(rgba, name, 90)


def _to_img(arr: np.ndarray, mode: str, w: int, h: int, webp_quality: int) -> Image.Image:
    img = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8), mode)
    img.save(OUT / "bg-deep.webp", "WEBP", quality=webp_quality, method=6)
    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    gen_bg_deep()
    print("bg-deep.webp done")
    gen_planet()
    print("planet x3 done")
    gen_clouds()
    gen_moon()
    gen_galaxy()
    gen_star_sprites()
    print("clouds/moon/galaxy/sprites done")
    for p in sorted(OUT.iterdir()):
        print(f"  {p.name:22s} {p.stat().st_size / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
