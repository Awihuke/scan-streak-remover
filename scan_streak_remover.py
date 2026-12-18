"""Scan Streak Remover

Removes the straight lines that dust or scratches on a scanner's sensor leave
across scanned images: thin bright/dark lines and wider faint bands.

Usage:
    python scan_streak_remover.py FILE_OR_FOLDER [...] [options]

Cleaned copies are saved next to the originals as "name (clean).ext".
"""

import argparse
import shutil
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import median_filter, uniform_filter1d

# Scans from a portable scanner are routinely 100-300+ megapixels, far past
# Pillow's "decompression bomb" guard. These are the user's own files.
Image.MAX_IMAGE_PIXELS = None

EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
SUFFIX = " (clean)"

# The filter sizes below were tuned on a scan 1100 pixels wide. Bigger scans
# get every size multiplied up, so a page scanned at any resolution is
# treated the same way.
REF_WIDTH = 1100
BLOCK = 16        # rows grouped together when measuring the streaks
THIN_WIN = 9      # how narrow a "thin line" is (pixels across)
THIN_RUN = 7      # how many blocks down the page a thin line must persist
WIDE_WIN = 121    # how narrow a "wide band" is
CHUNK_PIXELS = 8_000_000  # rows are processed in strips of about this size


def _odd(n):
    n = int(round(n))
    return n if n % 2 else n + 1


def _noop(frac):
    pass


def _block_medians(ch, block, progress=_noop):
    """Median of every `block` rows, per column. Shrinks the work a lot and
    averages away texture that isn't a straight line down the page."""
    h, w = ch.shape
    block = min(block, h)
    nb = h // block  # a few leftover rows at the bottom use the last block
    out = np.empty((nb, w), np.float32)
    step = max(1, CHUNK_PIXELS // (block * w))
    for i in range(0, nb, step):
        j = min(nb, i + step)
        rows = np.ascontiguousarray(ch[i * block:j * block])
        out[i:j] = np.median(rows.reshape(j - i, block, w), axis=1)
        progress(j / nb)
    return out


def _pattern(B, hwin, vblocks, vsmooth):
    """What is narrower than `hwin` columns and persists for about `vblocks`
    blocks down the page."""
    hwin = max(3, min(_odd(hwin), B.shape[1] | 1))
    vblocks = max(1, min(vblocks, B.shape[0]))
    hp = B - median_filter(B, size=(1, hwin), mode="reflect")
    s = median_filter(hp, size=(vblocks, 1), mode="reflect")
    if vsmooth > 1:
        s = uniform_filter1d(s, vsmooth, axis=0, mode="nearest")
    return s


def _shrink_cols(B, f):
    """Average every `f` columns (last group may be shorter)."""
    if f <= 1:
        return B
    w = B.shape[1]
    pad = (-w) % f
    if pad:
        B = np.concatenate([B, np.repeat(B[:, -1:], pad, axis=1)], axis=1)
    return B.reshape(B.shape[0], -1, f).mean(axis=2)


def _grow_cols(S, f, w):
    """Linear stretch of a column-shrunk pattern back to width `w`."""
    if f <= 1:
        return S[:, :w]
    src = (np.arange(S.shape[1]) + 0.5) * f - 0.5
    dst = np.arange(w)
    return np.stack([np.interp(dst, src, row) for row in S]).astype(np.float32)


def _find_streaks(ch, wide, scale, progress=_noop):
    """Return the block-level streak pattern (nb x w) for one channel.
    Reports progress from 0 to 1."""
    block = min(ch.shape[0], max(1, int(round(BLOCK * scale))))
    B = _block_medians(ch, block, lambda f: progress(0.7 * f))
    nb, w = B.shape
    p = _pattern(B, THIN_WIN * scale, THIN_RUN, 1)
    progress(0.85)
    if wide:
        f = max(1, int(scale))
        small = _shrink_cols(B - p, f)
        p2 = _pattern(small, WIDE_WIN * scale / f, max(19, (nb // 3) | 1), 3)
        p2 = uniform_filter1d(p2, 5, axis=1)
        p = p + _grow_cols(p2, f, w)
    progress(1.0)
    return p.astype(np.float32), block


def _apply(ch, p, block, strength, progress=_noop):
    """Subtract the pattern from a uint8 channel in place, strip by strip,
    stretching it linearly between block centres."""
    h, w = ch.shape
    nb = p.shape[0]
    centers = (np.arange(nb) + 0.5) * block
    step = max(1, CHUNK_PIXELS // w)
    for y0 in range(0, h, step):
        rows = np.arange(y0, min(h, y0 + step))
        if nb == 1:
            pat = np.broadcast_to(p[0], (len(rows), w))
        else:
            idx = np.clip(np.searchsorted(centers, rows) - 1, 0, nb - 2)
            t = np.clip((rows - centers[idx]) / block, 0, 1)[:, None].astype(np.float32)
            pat = p[idx] * (1 - t) + p[idx + 1] * t
        strip = ch[y0:y0 + len(rows)].astype(np.float32)
        strip -= strength * pat
        np.clip(strip, 0, 255, out=strip)
        ch[y0:y0 + len(rows)] = np.rint(strip)
        progress(min(h, y0 + step) / h)


def remove_streaks(img, wide=True, horizontal=False, strength=1.0, progress=_noop):
    """Return a cleaned copy of a PIL image. `progress(fraction)` is called
    as the work goes on, from 0 to 1."""
    mode = img.mode
    alpha = img.getchannel("A") if mode in ("RGBA", "LA") else None
    if mode not in ("L", "RGB"):
        img = img.convert("L" if mode in ("LA", "1", "I;16", "I", "F") else "RGB")
    a = np.array(img)  # writable copy, cleaned in place
    if a.ndim == 2:
        a = a[:, :, None]
    view = a.transpose(1, 0, 2) if horizontal else a
    scale = max(1.0, view.shape[1] / REF_WIDTH)

    n = view.shape[2]
    for c in range(n):
        ch = view[:, :, c]
        # finding the streaks takes about two thirds of the time per channel
        p, block = _find_streaks(ch, wide, scale,
                                 lambda f, c=c: progress((c + 0.65 * f) / n))
        _apply(ch, p, block, strength,
               lambda f, c=c: progress((c + 0.65 + 0.35 * f) / n))

    result = Image.fromarray(a[:, :, 0] if a.shape[2] == 1 else a)
    if alpha is not None:
        result = result.convert("RGBA" if mode == "RGBA" else "LA")
        result.putalpha(alpha)
    return result


def output_path(src):
    return src.with_name(src.stem + SUFFIX + src.suffix)


def _jpeg_settings(im, quality):
    """Re-use the original's compression so the cleaned file stays about the
    same size and quality, unless a quality was asked for."""
    if quality is not None:
        return {"quality": quality, "subsampling": 0}
    kw = {}
    if getattr(im, "quantization", None):
        kw["qtables"] = im.quantization
    try:
        from PIL import JpegImagePlugin
        sampling = JpegImagePlugin.get_sampling(im)
        if sampling >= 0:
            kw["subsampling"] = sampling
    except Exception:
        pass
    return kw or {"quality": 95}


def process_file(src, args, progress=_noop):
    dst = output_path(src)
    with Image.open(src) as im:
        progress(0.0)
        im.load()
        progress(0.04)
        info = dict(im.info)
        exif = im.getexif()
        ext = src.suffix.lower()
        is_jpeg = im.format == "JPEG"
        jpeg_kw = _jpeg_settings(im, args.quality) if is_jpeg else {}
        source = ImageOps.exif_transpose(im) if args.auto_rotate else im
        cleaned = remove_streaks(source, wide=not args.thin_only,
                                 horizontal=args.horizontal, strength=args.strength,
                                 progress=lambda f: progress(0.04 + 0.92 * f))
    save_kw = {}
    if "dpi" in info:
        save_kw["dpi"] = info["dpi"]
    if "icc_profile" in info:
        save_kw["icc_profile"] = info["icc_profile"]
    if exif and not args.auto_rotate:
        save_kw["exif"] = exif.tobytes()
    if ext in (".jpg", ".jpeg"):
        save_kw.update(jpeg_kw or {"quality": args.quality or 95})
    elif ext in (".tif", ".tiff"):
        save_kw["compression"] = "tiff_lzw"
    elif ext == ".webp":
        save_kw["quality"] = args.quality or 95
    cleaned.save(dst, **save_kw)
    progress(1.0)
    return dst


class ProgressLine:
    """One terminal line: "[1/2] name.jpg  [#######-----]  58%  12s",
    redrawn in place. Prints nothing extra when output isn't a terminal."""

    WIDTH = 28

    def __init__(self, label):
        self.label = label
        self.start = time.time()
        self.last = 0.0
        self.live = sys.stdout.isatty()
        try:
            "\u2588\u2591".encode(sys.stdout.encoding or "ascii")
            self.full, self.empty = "\u2588", "\u2591"
        except (UnicodeEncodeError, LookupError):
            self.full, self.empty = "#", "-"
        if not self.live:
            print(label, end=" ... ", flush=True)

    def _write(self, text):
        cols = shutil.get_terminal_size((80, 20)).columns - 1
        if len(text) > cols:  # shorten the file name, keep the bar
            cut = len(text) - cols + 1
            name = self.label[:max(4, len(self.label) - cut)] + "\u2026"
            text = name + text[len(self.label):]
            text = text[:cols]
        sys.stdout.write("\r" + text.ljust(cols))
        sys.stdout.flush()

    def __call__(self, frac):
        if not self.live:
            return
        now = time.time()
        if now - self.last < 0.1 and frac < 1.0:
            return
        self.last = now
        frac = min(1.0, max(0.0, frac))
        filled = int(round(frac * self.WIDTH))
        bar = self.full * filled + self.empty * (self.WIDTH - filled)
        self._write(f"{self.label}  [{bar}] {frac * 100:3.0f}%  {now - self.start:.0f}s")

    def finish(self, message):
        if self.live:
            self._write(f"{self.label} ... {message}")
            sys.stdout.write("\n")
        else:
            print(message)
        sys.stdout.flush()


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
    ap.add_argument("--quality", type=int, default=None,
                    help="JPEG/WebP quality (default: JPEGs keep the original's compression)")
    ap.add_argument("--auto-rotate", action="store_true",
                    help="apply the EXIF rotation before cleaning")
    args = ap.parse_args()

    files = collect(args.paths)
    if not files:
        print("No images found.")
        return 1
    failed = 0
    for i, f in enumerate(files, 1):
        line = ProgressLine(f"[{i}/{len(files)}] {f.name}")
        t = time.time()
        try:
            dst = process_file(f, args, line)
            line.finish(f"saved {dst.name} ({time.time() - t:.0f}s)")
        except MemoryError:
            failed += 1
            line.finish("FAILED: not enough memory for an image this big")
        except Exception as e:  # keep going with the rest
            failed += 1
            line.finish(f"FAILED: {e}")
    print(f"\nDone: {len(files) - failed} cleaned" + (f", {failed} failed" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
