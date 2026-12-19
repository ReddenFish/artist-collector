#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「画师收集器 · 关注采集」扩展图标。

只用 Pillow，无外部素材：深墨褐圆角底 + 暖金书签 + 星芒。
在 1024px 超采样画布上绘制，再用 LANCZOS 缩小到各尺寸，保证小图标边缘干净。

用法：
    python -X utf8 tools/make_extension_icons.py
输出：
    extension/icons/icon{16,32,48,64,96,128,256}.png
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

# Pillow 9.0.1 没有 Image.Resampling，而 Pillow 10+ 仍保留 Image.LANCZOS/BICUBIC 别名。
try:
    RESAMPLE_LANCZOS = Image.Resampling.LANCZOS
    RESAMPLE_BICUBIC = Image.Resampling.BICUBIC
except AttributeError:  # Pillow < 9.1
    RESAMPLE_LANCZOS = Image.LANCZOS
    RESAMPLE_BICUBIC = Image.BICUBIC

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "extension" / "icons"
SIZES = (16, 32, 48, 64, 96, 128, 256)

# 设计基准 256px，按 4 倍超采样绘制。
BASE = 256
SCALE = 4
CANVAS = BASE * SCALE


def _lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def linear_gradient(size, start, end, *, angle="diag", steps=96):
    """生成简单的线性渐变 RGB 图（先小图逐像素，再放大，避免慢速大循环）。"""
    w, h = size
    small_w, small_h = min(w, 128), min(h, 128)
    img = Image.new("RGB", (small_w, small_h))
    px = img.load()
    for y in range(small_h):
        fy = y / max(1, small_h - 1)
        for x in range(small_w):
            fx = x / max(1, small_w - 1)
            if angle == "vertical":
                t = fy
            elif angle == "horizontal":
                t = fx
            elif angle == "diag":
                t = (fx * 0.42 + fy * 0.58)
            else:
                t = (fx + fy) / 2
            t = max(0.0, min(1.0, t))
            px[x, y] = _lerp(start, end, t)
    return img.resize((w, h), RESAMPLE_BICUBIC).convert("RGBA")


def radial_glow(size, center, radius, color, max_alpha):
    """暖色径向光晕 RGBA（小图计算后放大，平滑）。"""
    w, h = size
    small = 128
    img = Image.new("RGBA", (small, small), (0, 0, 0, 0))
    px = img.load()
    cx, cy = center[0] * small, center[1] * small
    rr = radius * small
    for y in range(small):
        for x in range(small):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            t = max(0.0, 1.0 - d / rr)
            # 平方衰减，中心更亮、边缘更柔
            alpha = int(round(max_alpha * (t * t * (3 - 2 * t))))
            if alpha > 0:
                px[x, y] = (color[0], color[1], color[2], alpha)
    return img.resize((w, h), RESAMPLE_BICUBIC)


def sparkle_points(cx, cy, outer, inner, points=4, rotation=-90.0):
    """四角星 / 多角星顶点（Pillow 坐标）。"""
    import math

    pts = []
    n = points * 2
    for i in range(n):
        radius = outer if i % 2 == 0 else inner
        angle = math.radians(rotation + i * 360.0 / n)
        pts.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return pts


def build_master():
    S = SCALE
    C = CANVAS
    k = C / 256.0  # 设计坐标 → 画布坐标

    # 1) 深墨褐底：左上略暖、右下更深。
    bg = linear_gradient((C, C), (46, 36, 25), (15, 12, 10), angle="diag")

    # 顶部偏右的暖金收藏室光晕 + 左下微弱反光。
    bg = Image.alpha_composite(bg, radial_glow((C, C), (0.79, 0.10), 0.86, (250, 201, 132), 98))
    bg = Image.alpha_composite(bg, radial_glow((C, C), (0.12, 0.95), 0.55, (176, 126, 77), 36))

    # 圆角方形蒙版（256 设计圆角 58px）。
    mask = Image.new("L", (C, C), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, C - 1, C - 1], radius=int(58 * k), fill=255)
    master = Image.new("RGBA", (C, C), (0, 0, 0, 0))
    master.paste(bg, (0, 0), mask)

    # 2) 书签主体：圆角上端 + 底部 V 形缺口。
    # 以下书签/星芒坐标直接以 1024 画布像素书写（中心 512），不再乘 k。
    ribbon_mask = Image.new("L", (C, C), 0)
    rm = ImageDraw.Draw(ribbon_mask)
    rm.rounded_rectangle([340, 188, 684, 844], radius=58, fill=255)
    # 底部 V 缺口：从底边向上切到 (512, 716)。
    rm.polygon([(340, 842), (512, 708), (684, 842)], fill=0)
    # 清掉缺口下方的任何残留。
    rm.rectangle([0, 842, C, C], fill=0)

    gold = linear_gradient((C, C), (255, 236, 195), (199, 143, 77), angle="vertical")
    # 右侧略压暗、左上高光，让金色更有体积。
    gold = Image.alpha_composite(gold, radial_glow((C, C), (0.37, 0.25), 0.52, (255, 247, 226), 90))
    gold = Image.alpha_composite(gold, radial_glow((C, C), (0.78, 0.70), 0.55, (110, 66, 25), 52))

    # 书签外侧柔和暖影（增强层次）。
    shadow = Image.new("RGBA", (C, C), (0, 0, 0, 0))
    shadow_mask = ribbon_mask.filter(ImageFilter.GaussianBlur(18 * S / 4))
    shadow_color = Image.new("RGBA", (C, C), (8, 6, 4, 110))
    shadow.paste(shadow_color, (0, int(12 * S)), shadow_mask)
    master = Image.alpha_composite(master, shadow)

    master.paste(gold, (0, 0), ribbon_mask)

    # 书签内沿细高光：仅画在书签形状内，避免横线穿过底部 V 缺口。
    inner = Image.new("RGBA", (C, C), (0, 0, 0, 0))
    di = ImageDraw.Draw(inner)
    di.rounded_rectangle(
        [352, 200, 672, 836],
        radius=48,
        outline=(255, 245, 224, 82),
        width=max(2, int(2.2 * S)),
    )
    inner.putalpha(Image.composite(inner.getchannel("A"), Image.new("L", (C, C), 0), ribbon_mask))
    master = Image.alpha_composite(master, inner)

    d = ImageDraw.Draw(master, "RGBA")
    # 3) 书签中的四角星芒（深色镂印记号）。
    star = sparkle_points(512, 424, 96, 27, points=4)
    d.polygon(star, fill=(46, 32, 18, 240))
    # 星芒中心一点暖金，避免小尺寸下变成死黑。
    core = sparkle_points(512, 424, 20, 6, points=4)
    d.polygon(core, fill=(255, 230, 186, 216))

    # 4) 周围小星点，呼应「收集」的闪光感。
    for (cx, cy, outer, inner, alpha) in (
        (292, 310, 40, 11, 222),
        (728, 660, 30, 8, 200),
        (744, 300, 18, 5, 150),
    ):
        pts = sparkle_points(cx, cy, outer, inner, points=4)
        d.polygon(pts, fill=(255, 232, 192, alpha))

    # 5) 外圈细金边与内暗边。
    d.rounded_rectangle(
        [int(2 * S), int(2 * S), C - int(2 * S) - 1, C - int(2 * S) - 1],
        radius=int(56 * k),
        outline=(255, 232, 190, 96),
        width=max(2, int(1.6 * S)),
    )
    d.rounded_rectangle(
        [int(4.2 * S), int(4.2 * S), C - int(4.2 * S) - 1, C - int(4.2 * S) - 1],
        radius=int(54 * k),
        outline=(0, 0, 0, 70),
        width=max(1, int(1.2 * S)),
    )

    return master


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    master = build_master()
    # 主图保留一份 1024 内部超采样仅用于生成，不输出。
    for size in SIZES:
        icon = master.resize((size, size), RESAMPLE_LANCZOS)
        path = OUT_DIR / f"icon{size}.png"
        icon.save(path, format="PNG", optimize=True)
        print(f"已生成 {path.relative_to(ROOT)} ({icon.width}x{icon.height}, {path.stat().st_size} bytes)")

    # 额外生成一张 2x 预览用于 README / 人工检查（不参与 manifest）。
    preview = master.resize((256, 256), RESAMPLE_LANCZOS)
    bg = Image.new("RGBA", (256 + 64, 256 + 64), (16, 13, 10, 255))
    bg.alpha_composite(preview, (32, 32))
    preview_path = OUT_DIR / "icon-preview.png"
    bg.save(preview_path, format="PNG", optimize=True)
    print(f"已生成 {preview_path.relative_to(ROOT)} (预览图)")
    print(f"图标输出目录：{OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
