#!/usr/bin/env python3
"""jacob-head · measure_zoom.py — 量一量成片的缩放轨迹对不对。

用 SIFT 特征估计「当前帧 → 基准帧(默认 9.5s，应为 1.0×)」的相似变换，
读回 scale 和画面中心；再和 opening_zoom.py 的 preset 预期对比。

依赖: opencv-python-headless + numpy（可选工具，制作/验收用）
    python3 -m pip install opencv-python-headless numpy
用法:
    python3 measure_zoom.py 成片.mp4 --expected lock140-1.5s --step 0.05 --end 2 --anchor-in 0.03,0.385 --pan-target 0.483,0.409
    python3 measure_zoom.py 成片.mp4            # 只看测量值，不对比
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from opening_zoom import Camera, load_preset, _pair  # noqa: E402

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception as exc:  # pragma: no cover
    sys.stderr.write("measure_zoom 需要 opencv-python-headless 和 numpy：\n"
                     "  python3 -m pip install opencv-python-headless numpy\n"
                     f"({exc})\n")
    raise SystemExit(2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--ref-time", type=float, default=9.5,
                    help="当作 1.0× 的基准时间（默认 9.5s）")
    ap.add_argument("--step", type=float, default=0.2,
                    help="采样间隔（默认 0.2s；0.2s 以内足以看清轨迹）")
    ap.add_argument("--end", type=float, default=6.0, help="量到第几秒（默认 6s）")
    ap.add_argument("--expected", default=None,
                    help="preset 名：给出就把测量值与预期对比")
    ap.add_argument("--anchor-in", type=_pair, default=None)
    ap.add_argument("--pan-target", type=_pair, default=None)
    ap.add_argument("--anchor-out", type=_pair, default=None)
    ap.add_argument("--json", default=None, help="把逐点结果写到这个 JSON")
    args = ap.parse_args(argv)

    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        raise SystemExit(f"打不开: {args.video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def grab(idx):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, f = cap.read()
        if not ok:
            return None
        return cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)

    ref_idx = min(n - 1, int(round(args.ref_time * fps)))
    ref = grab(ref_idx)
    sift = cv2.SIFT_create(nfeatures=5000, contrastThreshold=0.02)
    kr, dr = sift.detectAndCompute(ref, None)
    bf = cv2.BFMatcher()

    cam = None
    if args.expected:
        p = load_preset(args.expected)
        cam = Camera(p, args.anchor_in, args.pan_target, args.anchor_out)

    times = []
    t = 0.0
    while t <= args.end + 1e-9 and t < n / fps - 1e-6:
        times.append(round(t, 4)); t += args.step

    rows = []
    for t in times:
        idx = min(n - 1, int(round(t * fps)))
        g = grab(idx)
        if g is None:
            continue
        kp, des = sift.detectAndCompute(g, None)
        scale = cx = cy = None
        if des is not None and len(kp) >= 8:
            good = [a for a, b in bf.knnMatch(dr, des, k=2) if a.distance < 0.75 * b.distance]
            if len(good) >= 8:
                src = np.float32([kr[g_.queryIdx].pt for g_ in good])
                dst = np.float32([kp[g_.trainIdx].pt for g_ in good])
                M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC,
                                                     ransacReprojThreshold=1.5)
                if M is not None:
                    s = math.sqrt(abs(np.linalg.det(M[:, :2])))
                    # frame centre c= (W/2,H/2) maps to M*c -> camera centre in base
                    px = (W / 2 - M[0, 2]) / s / W
                    py = (H / 2 - M[1, 2]) / s / H
                    scale, cx, cy = s, px, py
        row = {"t": t, "scale": None if scale is None else round(float(scale), 4),
               "centre": None if scale is None else [round(cx, 4), round(cy, 4)]}
        if cam is not None and scale is not None:
            es, ex, ey = cam.at(t)
            row["expected_scale"] = round(es, 4)
            row["scale_err"] = round(scale - es, 4)
            row["cent_err"] = [round(cx - ex, 4), round(cy - ey, 4)]
        rows.append(row)

    print(f"{'t':>6} {'scale':>7} " + (f"{'expect':>7} {'err':>7} " if cam else "") + "centre")
    for r in rows:
        sc = "  -  " if r["scale"] is None else f"{r['scale']:.4f}"
        ex = ""
        if "expected_scale" in r:
            ex = f"{r['expected_scale']:.4f} {r['scale_err']:+.4f}"
        ce = "" if not r["centre"] else f"({r['centre'][0]:.3f},{r['centre'][1]:.3f})"
        print(f"{r['t']:6.2f} {sc:>7} {ex:>16} {ce}")

    if cam is not None:
        errs = [abs(r["scale_err"]) for r in rows if "scale_err" in r]
        if errs:
            print(f"\nscale max|err| = {max(errs):.4f}  (n={len(errs)})")
            print("PASS" if max(errs) <= 0.02 else "CHECK: 超出 0.02")

    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                   encoding="utf-8")


if __name__ == "__main__":
    main()
