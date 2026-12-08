"""Image operations: loading, layout and saving for Instagram posts."""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

RESAMPLE = Image.Resampling.LANCZOS
WHITE = (255, 255, 255)

# Border and gap sizes are given in pixels of a post this wide, and scaled to the real output width.
REFERENCE_WIDTH = 1080

# Treat images within this tolerance of square as "square", not horizontal/vertical.
ORIENTATION_TOLERANCE = 0.03


def parse_ratio(value: str) -> tuple[int, int]:
    """Parse '3:4', '3x4' or '4/5' into (w, h)."""
    for sep in (":", "x", "/"):
        if sep in value:
            w, h = value.split(sep, 1)
            return int(w), int(h)
    raise ValueError(f"Invalid ratio {value!r}, expected something like 3:4")


def canvas_size(width: int, ratio: tuple[int, int]) -> tuple[int, int]:
    rw, rh = ratio
    return width, round(width * rh / rw)


def native_width(
    content: tuple[float, float],
    ratio: tuple[int, int],
    border: float = 0,
    gap: float = 0,
    slots: int = 1,
    fill: bool = False,
) -> float:
    """Canvas width at which content is placed at 1:1 scale, i.e. neither down- nor upscaled.

    content is the size of one slot's image; slots are stacked vertically with gap between them.
    Border and gap are in REFERENCE_WIDTH pixels. fit: content must fit inside its slot;
    fill: content must cover its slot (and gets cropped).
    """
    rw, rh = ratio
    slot_w = 1 - 2 * border / REFERENCE_WIDTH                                  # x canvas width
    slot_h = (rh / rw - (2 * border + (slots - 1) * gap) / REFERENCE_WIDTH) / slots
    if slot_w <= 0 or slot_h <= 0:
        raise ValueError("Border/gap is too large for the canvas")
    by_w, by_h = content[0] / slot_w, content[1] / slot_h
    return min(by_w, by_h) if fill else max(by_w, by_h)


def load(path: Path) -> Image.Image:
    """Open an image, apply EXIF rotation and convert it to sRGB RGB."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    icc = img.info.get("icc_profile")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            dst = ImageCms.createProfile("sRGB")
            img = ImageCms.profileToProfile(img, src, dst, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            pass
    return img.convert("RGB")


def save(img: Image.Image, path: Path, quality: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    img.save(
        path,
        "JPEG",
        quality=quality,
        subsampling=0,
        optimize=True,
        icc_profile=srgb,
    )


def orientation(img: Image.Image) -> str:
    ratio = img.width / img.height
    if ratio > 1 + ORIENTATION_TOLERANCE:
        return "horizontal"
    if ratio < 1 - ORIENTATION_TOLERANCE:
        return "vertical"
    return "square"


def fit_on_canvas(
    content: Image.Image,
    size: tuple[int, int],
    border: int = 0,
    color: tuple[int, int, int] = WHITE,
) -> Image.Image:
    """Scale content to fit inside size minus border on every side, center on a solid canvas."""
    cw, ch = size
    max_w, max_h = cw - 2 * border, ch - 2 * border
    if max_w <= 0 or max_h <= 0:
        raise ValueError("Border is too large for the canvas")
    scale = min(max_w / content.width, max_h / content.height)
    new_size = (max(1, round(content.width * scale)), max(1, round(content.height * scale)))
    resized = content.resize(new_size, RESAMPLE)
    canvas = Image.new("RGB", size, color)
    canvas.paste(resized, ((cw - new_size[0]) // 2, (ch - new_size[1]) // 2))
    return canvas


def fill_canvas(content: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale and center-crop content so it completely fills size."""
    return ImageOps.fit(content, size, RESAMPLE, centering=(0.5, 0.5))


def stack(
    images: list[Image.Image],
    size: tuple[int, int],
    gap: int = 0,
    border: int = 0,
    color: tuple[int, int, int] = WHITE,
    fill: bool = True,
) -> Image.Image:
    """Stack images vertically, separated by gap, on the canvas.

    fill: each image is center-cropped to an equal-height slot so the stack covers the whole
    canvas (inside border) with no padding bars. Otherwise images keep their aspect ratio and
    the stack is fitted onto the canvas, padding with color where it doesn't match.
    Two 3:2 images stacked with no gap/border form exactly a 3:4 post either way.
    """
    if fill:
        inner_w, inner_h = size[0] - 2 * border, size[1] - 2 * border
        total_h = inner_h - gap * (len(images) - 1)
        if inner_w <= 0 or total_h < len(images):
            raise ValueError("Border/gap is too large for the canvas")
        canvas = Image.new("RGB", size, color)
        y = border
        for i, im in enumerate(images):
            slot_h = total_h // len(images) + (1 if i < total_h % len(images) else 0)
            canvas.paste(fill_canvas(im, (inner_w, slot_h)), (border, y))
            y += slot_h + gap
        return canvas
    # Normalise to the widest source to keep as much resolution as possible before final resize.
    width = max(im.width for im in images)
    scaled = [im.resize((width, round(im.height * width / im.width)), RESAMPLE) for im in images]
    # Gap is given in final-canvas pixels; convert it to working-resolution pixels.
    total_h = sum(im.height for im in scaled)
    inner_w = size[0] - 2 * border
    work_gap = round(gap * width / inner_w) if inner_w > 0 else 0
    content = Image.new("RGB", (width, total_h + work_gap * (len(scaled) - 1)), color)
    y = 0
    for im in scaled:
        content.paste(im, (0, y))
        y += im.height + work_gap
    return fit_on_canvas(content, size, border, color)


def split(
    img: Image.Image,
    size: tuple[int, int],
    parts: int = 2,
    mode: str = "crop",
    border: int = 0,
    color: tuple[int, int, int] = WHITE,
) -> list[Image.Image]:
    """Cut an image into `parts` equal vertical strips, left to right.

    A 3:2 image split in two gives two 3:4 halves. If the strips don't match the target
    ratio, `mode` decides whether to center-crop ("crop") or pad with color ("pad").
    """
    strip_w = img.width / parts
    out = []
    for i in range(parts):
        box = (round(i * strip_w), 0, round((i + 1) * strip_w), img.height)
        strip = img.crop(box)
        if mode == "crop" and border == 0:
            out.append(fill_canvas(strip, size))
        elif mode == "crop":
            inner = (size[0] - 2 * border, size[1] - 2 * border)
            out.append(fit_on_canvas(fill_canvas(strip, inner), size, border, color))
        else:
            out.append(fit_on_canvas(strip, size, border, color))
    return out


# JPEG metadata segments, identified by marker and payload prefix.
XMP_PREFIXES = (b"http://ns.adobe.com/xap/1.0/\x00", b"http://ns.adobe.com/xmp/extension/\x00")


def _segment_kind(marker: int, payload: bytes) -> str | None:
    if marker == 0xEB:                                       # APP11: JUMBF, carries C2PA manifests
        return "c2pa"
    if marker == 0xE1 and payload.startswith(XMP_PREFIXES):
        return "xmp"
    if marker == 0xE1 and payload.startswith(b"Exif\x00"):
        return "exif"
    if marker == 0xED:                                       # APP13: Photoshop / IPTC
        return "iptc"
    if marker == 0xFE:
        return "comment"
    return None


def strip_metadata(data: bytes, remove: set[str]) -> tuple[bytes, list[str]]:
    """Drop metadata segments of the given kinds from JPEG bytes without re-encoding the image.

    Kinds: c2pa (Content Credentials, e.g. Adobe's "AI generated/edited" manifest), xmp (edit
    history, incl. Lightroom masks and generative edits), exif, iptc, comment.
    Returns the new bytes and the kinds that were actually removed.
    """
    if data[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG file")
    out = bytearray(data[:2])
    removed: list[str] = []
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError(f"Corrupt JPEG: expected marker at byte {i}")
        marker = data[i + 1]
        if marker == 0xFF:                                   # fill byte
            i += 1
            continue
        if marker == 0xDA or marker == 0xD9:                 # start of scan / end: copy the rest as is
            out += data[i:]
            break
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:         # markers without a length field
            out += data[i:i + 2]
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        end = i + 2 + length
        kind = _segment_kind(marker, data[i + 4:end])
        if kind in remove:
            if kind not in removed:
                removed.append(kind)
        else:
            out += data[i:end]
        i = end
    return bytes(out), removed
