# Scan Streak Remover

Removes the straight lines that portable and sheet-fed document scanners leave
across scans. A speck of dust or a scratch on the scanner's sensor shows up as a
line running the whole way down the page, or from partway down. The tool
removes both:

- **thin lines**, 1 to a few pixels wide, bright or dark
- **wider faint bands**, where a strip of the page comes out slightly lighter or darker

Texture that doesn't run straight down the page, like wood grain, paper fibre
or text, is left alone.

![Before and after](docs/before-after.png)

## Use it (Windows)

1. Install [Python](https://www.python.org/downloads/) and tick **Add python.exe to PATH** during setup.
2. Drag scanned images, or a folder of them, onto **`Scan Streak Remover.bat`**.

The first run installs the libraries it needs (numpy, Pillow, SciPy). Cleaned
copies are saved next to the originals as `name (clean).jpg`. The originals are
never changed. Files already ending in `(clean)` are skipped when you drop a folder.

Supported formats: JPG, PNG, TIFF, BMP, WebP.

## Command line

```
python scan_streak_remover.py FILE_OR_FOLDER [...] [options]
```

| Option | What it does |
| --- | --- |
| `--thin-only` | Remove only the thin lines, leave the wider bands |
| `--horizontal` | The streaks run left to right instead of top to bottom |
| `--strength 0.8` | Remove only part of each streak (default 1.0) |
| `--quality 95` | JPEG/WebP quality of the saved copy (default 95) |
| `--auto-rotate` | Apply the photo's EXIF rotation before cleaning |

## How it works

For each colour channel:

1. Every 16 rows are reduced to their per-column median. This shrinks the work
   and averages away anything that doesn't run down the page.
2. **Thin lines:** each column is compared with a 9-pixel-wide median of its
   neighbours. What stands out, and keeps standing out for about 110 rows, is a streak.
3. **Wide bands:** the same test with a 121-pixel neighbourhood, but the
   difference has to hold for about a third of the page height, so large
   features in the image itself aren't mistaken for bands.
4. The streak pattern is stretched back to full size and subtracted.

Because the pattern is measured down the page, lines that only start partway
down are handled too.

## License

[MIT](LICENSE)
