"""Gambar Ucan buat hero beranda (kartu "Di meja kerja gue"), dari character sheet felt 3D.

Sumber: animasi/Character Sheet/ucan.png (1536x1024), pose 3/4 (figur ke-2, badan agak ngadep kanan = ke meja).
Background krem dibuang lokal pake fungsi segment() dari animasi/hf-kit/char_v2/make_char_v2.py (GrabCut, ga pake credit).
Dipotong dari atas hoodie sampe paha, kayak gambar lama (bagian bawahnya ketutup pinggir kartu).

  python desain-ucan/tools/make_hero_ucan.py            -> desain-ucan/assets/ucan-felt.png
"""
import importlib.util
import os
import sys

import numpy as np
import cv2
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SHEET = os.path.join(ROOT, "animasi", "Character Sheet", "ucan.png")
OUT = os.path.join(os.path.dirname(HERE), "assets", "ucan-felt.png")

spec = importlib.util.spec_from_file_location("cv2kit", os.path.join(ROOT, "animasi", "hf-kit", "char_v2", "make_char_v2.py"))
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)

RECT = tuple(int(v) for v in sys.argv[1:5]) if len(sys.argv) > 4 else (488, 20, 770, 640)  # x0 y0 x1 y1 di sheet 1536x1024
CUT_Y = int(sys.argv[5]) if len(sys.argv) > 5 else 540  # potong di paha (koordinat sheet)
SCALE = 2.0  # sheet kecil (figur ~250 px), digedein biar tajem di layar retina

rgb = np.array(Image.open(SHEET).convert("RGB"))
crop, fg = kit.segment(rgb, RECT)
arr = kit.rgba(crop, fg)[: CUT_Y - RECT[1]]           # float RGBA, potong di paha
ys, xs = np.nonzero(arr[..., 3] > 0)
arr = arr[ys.min():ys.max() + 1, max(xs.min() - 2, 0):xs.max() + 3]
arr = cv2.resize(arr, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_LANCZOS4)
img = kit.finish(kit.sharpen(arr, 0.3))
# web: lebar 440 (cukup buat layar 2x, tampil ±200 px), 256 warna -> ±75 KB (versi penuh ±470 KB, bedanya ga keliatan)
img = img.resize((440, round(img.height * 440 / img.width)), Image.LANCZOS)
img = img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
img.save(OUT, optimize=True)
print(OUT, img.size)
