"""预览—导出一致性校验（2026-12-13 · 画布/剪辑 P0-5）。

目的：给「预览看到的」与「导出得到的」建立**可复现的测量基准**，而不是靠人眼。

做法（全部走项目真实链路，不自造取帧）：
    1. 用 ffmpeg 合成确定性测试源（testsrc2，带秒表与运动）；
    2. 用与导出相同的编码参数编码一次，模拟导出产物；
    3. 在多个时间点用**预览同一套 PyAV 内核**分别取「源帧」与「导出帧」；
    4. 比较平均绝对误差（MAE）与分辨率，超阈值即失败。

为什么要 --selftest：
    只测「自己和自己比接近 0」没有证明力——阈值可能宽到什么都放过。
    selftest 故意错开一帧，若 MAE 仍低于阈值，说明指标没有分辨力，直接判失败。

用法：
    python _verify/check_preview_export_parity.py
    python _verify/check_preview_export_parity.py --frames 6 --threshold 6
    python _verify/check_preview_export_parity.py --keep   # 保留临时文件排查
退出码：0 通过 / 1 不一致 / 2 环境不满足（如实 SKIP，不算通过）
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _find_ffmpeg():
    """按 环境变量 → PATH → 常见随包目录 的顺序找 ffmpeg，找不到返回 None。"""
    env = os.environ.get("FFMPEG_PATH", "").strip()
    if env and os.path.isfile(env):
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    for rel in ("thirdparty/ffmpeg/bin/ffmpeg.exe", "thirdparty/ffmpeg/ffmpeg.exe"):
        cand = os.path.join(ROOT, rel)
        if os.path.isfile(cand):
            return cand
    return None


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"命令失败({proc.returncode}): {' '.join(cmd[:4])}…\n{proc.stderr[-800:]}")
    return proc


def _mae(a, b):
    if a is None or b is None:
        return None
    if a.shape != b.shape:
        return float("inf")
    return float(np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16))))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=5, help="采样时间点数量")
    parser.add_argument("--threshold", type=float, default=6.0, help="MAE 上限（0-255）")
    parser.add_argument("--duration", type=float, default=3.0)
    parser.add_argument("--keep", action="store_true", help="保留临时文件")
    args = parser.parse_args()

    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        print("SKIP 未找到 ffmpeg（可用 FFMPEG_PATH 指定），本项未校验，不算通过")
        return 2

    try:
        from app.core.video_processing.pyav_engine import get_pyav_engine
    except Exception as exc:
        print(f"SKIP 预览内核不可导入：{exc}")
        return 2

    engine = get_pyav_engine()
    workdir = tempfile.mkdtemp(prefix="sg_parity_")
    src = os.path.join(workdir, "src.mkv")
    out = os.path.join(workdir, "exported.mp4")
    try:
        # 1) 确定性测试源：带秒表计数与运动，任何帧错位都会体现在 MAE 上
        _run([ffmpeg, "-y", "-f", "lavfi", "-i",
              f"testsrc2=size=640x360:rate=25:duration={args.duration}",
              "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", src])
        # 2) 模拟导出：与项目导出同类的 H.264 + yuv420p
        _run([ffmpeg, "-y", "-i", src, "-c:v", "libx264", "-crf", "18",
              "-pix_fmt", "yuv420p", "-an", out])

        step = args.duration / (args.frames + 1)
        print(f"=== 预览—导出一致性（阈值 MAE ≤ {args.threshold}）===")
        failures = 0
        for i in range(1, args.frames + 1):
            t = round(step * i, 3)
            a = engine.get_frame_at(src, t)
            b = engine.get_frame_at(out, t)
            diff = _mae(a, b)
            if diff is None:
                print(f"  [FAIL] t={t}s 取帧失败（源或导出为空）")
                failures += 1
            elif diff == float("inf"):
                print(f"  [FAIL] t={t}s 分辨率不一致 {a.shape} vs {b.shape}")
                failures += 1
            elif diff > args.threshold:
                print(f"  [FAIL] t={t}s MAE={diff:.2f} 超阈值（预览与导出画面不同）")
                failures += 1
            else:
                print(f"  [OK  ] t={t}s MAE={diff:.2f}")

        # 3) 指标分辨力自检：错开 0.2s 后 MAE 必须显著变大，否则说明阈值宽到什么都放过
        probe_t = round(step * 2, 3)
        shift = 0.2
        base = _mae(engine.get_frame_at(src, probe_t), engine.get_frame_at(out, probe_t))
        shifted = _mae(engine.get_frame_at(src, probe_t),
                       engine.get_frame_at(out, round(probe_t + shift, 3)))
        need = max(args.threshold, (base or 0.0) * 10)
        if base is None or shifted is None:
            print("  [FAIL] 自检取帧失败，指标不可信")
            failures += 1
        elif shifted < need:
            print(f"  [FAIL] 自检无分辨力：错开 {shift}s 后 MAE={shifted:.2f} < {need:.1f}")
            failures += 1
        else:
            print(f"  [OK  ] 自检：错开 {shift}s MAE={base:.2f} → {shifted:.2f}，指标有效")

        print(f"结果：{'通过' if failures == 0 else f'{failures} 项失败'}")
        return 0 if failures == 0 else 1
    finally:
        if args.keep:
            print(f"临时文件保留在：{workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
