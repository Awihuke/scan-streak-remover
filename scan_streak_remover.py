"""Scan Streak Remover

Removes the straight lines that dust or scratches on a scanner's sensor leave
across scanned images: thin bright/dark lines and wider faint bands.

Usage:
    python scan_streak_remover.py FILE_OR_FOLDER [...] [options]

Cleaned copies are saved next to the originals as "name (clean).ext".
"""

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import median_filter, uniform_filter1d

EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
SUFFIX = " (clean)"
BLOCK = 16  # rows grouped together when measuring the streaks


def _block_medians(ch):
    """Median of every BLOCK rows, per column. Shrinks the work a lot and
    averages away texture that is not a straight line down the page."""
    h, w = ch.shape
    nb = max(1, h // BLOCK)
    used = min(h, nb * BLOCK)
    return np.median(ch[:used].reshape(nb, -1, w), axis=1)


def _upsample(p, h):
    """Stretch the block-level pattern back to full height (linear)."""
    nb = p.shape[0]
    if nb == 1:
        return np.repeat(p, h, axis=0)
    centers = (np.arange(nb) + 0.5) * BLOCK
    rows = np.arange(h)
    idx = np.clip(np.searchsorted(centers, rows) - 1, 0, nb - 2)
    t = np.clip((rows - centers[idx]) / BLOCK, 0, 1)[:, None]
    return p[idx] * (1 - t) + p[idx + 1] * t


def _pattern(B, hwin, vblocks, vsmooth):
    """Find what is narrower than `hwin` columns and persists for about
    `vblocks` blocks down the page."""
    hwin = max(3, min(hwin, B.shape[1] | 1))
    vblocks = max(1, min(vblocks, B.shape[0]))
    hp = B - median_filter(B, size=(1, hwin), mode="reflect")
    s = median_filter(hp, size=(vblocks, 1), mode="reflect")
    if vsmooth > 1:
        s = uniform_filter1d(s, vsmooth, axis=0, mode="nearest")
    return s


def remove_streaks(img, wide=True, horizontal=False, strength=1.0):
    """Return a cleaned copy of a PIL image."""
    mode = img.mode
    has_alpha = mode in ("RGBA", "LA")
    alpha = img.getchannel("A") if has_alpha else None
    work = img.convert("RGB") if mode not in ("L", "RGB") else img
    a = np.asarray(work).astype(np.float32)
    if a.ndim == 2:
        a = a[:, :, None]
    if horizontal:
        a = a.transpose(1, 0, 2)

    h = a.shape[0]
    out = np.empty_like(a)
    for c in range(a.shape[2]):
        ch = a[:, :, c]
        B = _block_medians(ch)
        nb = B.shape[0]
        p = _pattern(B, 9, 7, 1)  # thin lines
        if wide:  # wider faint bands
            p2 = _pattern(B - p, 121, max(19, (nb // 3) | 1), 3)
            p = p + uniform_filter1d(p2, 5, axis=1)
        out[:, :, c] = ch - strength * _upsample(p, h)

    if horizontal:
        out = out.transpose(1, 0, 2)
    out = np.clip(out, 0, 255).round().astype(np.uint8)
    result = Image.fromarray(out[:, :, 0] if out.shape[2] == 1 else out)
    if has_alpha:
        result = result.convert("RGBA" if mode == "RGBA" else "LA")
        result.putalpha(alpha)
    return result


def output_path(src):
    return src.with_name(src.stem + SUFFIX + src.suffix)


def process_file(src, args):
    dst = output_path(src)
    with Image.open(src) as im:
        info = im.info
        exif = im.getexif()
        orientation_fixed = ImageOps.exif_transpose(im) if args.auto_rotate else im
        cleaned = remove_streaks(orientation_fixed, wide=not args.thin_only,
                                 horizontal=args.horizontal, strength=args.strength)
        save_kw = {}
        if "dpi" in info:
            save_kw["dpi"] = info["dpi"]
        if "icc_profile" in info:
            save_kw["icc_profile"] = info["icc_profile"]
        if exif and not args.auto_rotate:
            save_kw["exif"] = exif.tobytes()
        ext = src.suffix.lower()
        if ext in (".jpg", ".jpeg"):
            save_kw.update(quality=args.quality, subsampling=0)
        elif ext in (".tif", ".tiff"):
            save_kw["compression"] = "tiff_lzw"
        elif ext == ".webp":
            save_kw["quality"] = args.quality
        cleaned.save(dst, **save_kw)
    return dst


def collect(paths):
    files = []
    for p in paths:
        p = Path(p.strip('"'))
        if p.is_dir():
            files += sorted(f for f in p.iterdir()
                            if f.suffix.lower() in EXTENSIONS and not f.stem.endswith(SUFFIX))
        elif p.is_file():
            files.append(p)
        else:
            print(f"  Not found: {p}")
    return files


def main():
    ap = argparse.ArgumentParser(description="Remove scanner streaks from images.")
    ap.add_argument("paths", nargs="+", help="image files or folders")
    ap.add_argument("--thin-only", action="store_true",
                    help="only remove thin lines, leave wider faint bands")
    ap.add_argument("--horizontal", action="store_true",
                    help="streaks run left-right instead of top-bottom")
    ap.add_argument("--strength", type=float, default=1.0,
                    help="how much of the found streak to remove (default 1.0)")
    ap.add_argument("--quality", type=int, default=95, help="JPEG/WebP quality (default 95)")
    ap.add_argument("--auto-rotate", action="store_true",
                    help="apply the EXIF rotation before cleaning")
    args = ap.parse_args()

    files = collect(args.paths)
    if not files:
        print("No images found.")
        return 1
    failed = 0
    for i, f in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {f.name}", end=" ... ", flush=True)
        try:
            dst = process_file(f, args)
            print(f"saved {dst.name}")
        except Exception as e:  # keep going with the rest
            failed += 1
            print(f"FAILED: {e}")
    print(f"\nDone: {len(files) - failed} cleaned" + (f", {failed} failed" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
