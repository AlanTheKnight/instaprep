"""instaprep command line interface."""

from __future__ import annotations

from pathlib import Path

import click
from PIL import Image, ImageColor

from . import imaging

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}


class Settings:
    def __init__(self, ratio: str, width: int | None, color: str, quality: int, out_dir: Path):
        self.ratio = imaging.parse_ratio(ratio)
        self.width = width
        self.color = ImageColor.getrgb(color)[:3]
        self.quality = quality
        self.out_dir = out_dir

    def canvas(self, native_width: float) -> tuple[int, int]:
        """Post size: the requested width, or else the width that keeps the source at full resolution."""
        width = self.width or max(imaging.REFERENCE_WIDTH, round(native_width))
        return imaging.canvas_size(width, self.ratio)

    @staticmethod
    def px(value: int, size: tuple[int, int]) -> int:
        """Scale a border/gap given in reference pixels to the actual canvas width."""
        return round(value * size[0] / imaging.REFERENCE_WIDTH)

    def write(self, img: Image.Image, name: str) -> None:
        path = self.out_dir / name
        imaging.save(img, path, self.quality)
        click.echo(f"  -> {path}  ({img.width}x{img.height})")


def common_options(f):
    options = [
        click.option("-o", "--out", "out_dir", type=click.Path(file_okay=False, path_type=Path),
                     default="instagram", show_default=True, help="Output directory."),
        click.option("-r", "--ratio", default="3:4", show_default=True,
                     help="Post aspect ratio, width:height (Instagram allows 3:4, 4:5, 1:1)."),
        click.option("-w", "--width", type=int, default=None,
                     help="Output width in px (height follows the ratio). "
                          "Default: full source resolution, never downscaled."),
        click.option("-c", "--color", default="white", show_default=True,
                     help="Padding/background color (name or #hex)."),
        click.option("-q", "--quality", default=100, show_default=True, help="JPEG quality."),
    ]
    for option in reversed(options):
        f = option(f)
    return f


def make_settings(out_dir, ratio, width, color, quality) -> Settings:
    try:
        return Settings(ratio, width, color, quality, out_dir)
    except ValueError as e:
        raise click.BadParameter(str(e)) from e


def expand_inputs(paths: tuple[Path, ...]) -> list[Path]:
    """Expand directories into their image files (sorted by name)."""
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(f for f in p.iterdir() if f.suffix.lower() in IMAGE_SUFFIXES))
        else:
            files.append(p)
    if not files:
        raise click.UsageError("No input images found.")
    return files


def stack_post(s: Settings, images: list[Image.Image], gap: int, border: int, fill: bool) -> Image.Image:
    if fill:
        native = max(imaging.native_width(im.size, s.ratio, border, gap, len(images), fill=True)
                     for im in images)
    else:
        width = max(im.width for im in images)
        heights = sum(round(im.height * width / im.width) for im in images)
        work_gap = gap * width / (imaging.REFERENCE_WIDTH - 2 * border)
        native = imaging.native_width((width, heights + work_gap * (len(images) - 1)), s.ratio, border)
    size = s.canvas(native)
    return imaging.stack(images, size, s.px(gap, size), s.px(border, size), s.color, fill)


def pad_post(s: Settings, img: Image.Image, border: int) -> Image.Image:
    size = s.canvas(imaging.native_width(img.size, s.ratio, border))
    return imaging.fit_on_canvas(img, size, s.px(border, size), s.color)


def split_posts(s: Settings, img: Image.Image, parts: int, mode: str, border: int) -> list[Image.Image]:
    strip = (img.width / parts, img.height)
    size = s.canvas(imaging.native_width(strip, s.ratio, border, fill=mode == "crop"))
    return imaging.split(img, size, parts, mode, s.px(border, size), s.color)


INPUTS = click.argument("inputs", nargs=-1, required=True,
                        type=click.Path(exists=True, path_type=Path))


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option()
def main():
    """Turn edited JPGs into Instagram-ready posts.

    Every command outputs posts of the same aspect ratio (default 3:4), so the results
    can be mixed freely in one carousel. Images are kept at full resolution unless
    --width is given. Border and gap sizes are in pixels of a 1080px-wide post and
    scale with the actual output width.
    """


@main.command("stack")
@INPUTS
@click.option("-g", "--gap", default=0, show_default=True, help="Space between images, px.")
@click.option("-b", "--border", default=0, show_default=True, help="Outer border, px.")
@click.option("--fill/--fit", default=True, show_default=True,
              help="fill: crop images slightly so they cover the post with no padding bars; "
                   "fit: keep them uncropped and pad the sides.")
@common_options
def stack_cmd(inputs, gap, border, fill, **opts):
    """Stack images on top of each other into one post.

    Two 3:2 horizontals stacked with no gap/border make exactly one 3:4 post.
    Other shapes (e.g. a 4:3 shot) are center-cropped to fit, unless --fit.

        instaprep stack top.jpg bottom.jpg -g 20 -b 40
    """
    s = make_settings(**opts)
    files = expand_inputs(inputs)
    click.echo(f"Stacking {', '.join(f.name for f in files)}")
    img = stack_post(s, [imaging.load(f) for f in files], gap, border, fill)
    s.write(img, "_".join(f.stem for f in files) + "_stack.jpg")


@main.command("pad")
@INPUTS
@click.option("-b", "--border", default=40, show_default=True,
              help="Minimum white border on every side, px.")
@common_options
def pad_cmd(inputs, border, **opts):
    """Fit each image (any orientation) onto the post canvas with a white border.

        instaprep pad DSC0001.jpg DSC0002.jpg -b 60
    """
    s = make_settings(**opts)
    for f in expand_inputs(inputs):
        click.echo(f"Padding {f.name}")
        s.write(pad_post(s, imaging.load(f), border), f"{f.stem}_pad.jpg")


@main.command("split")
@INPUTS
@click.option("-n", "--parts", default=2, show_default=True, help="Number of vertical slices.")
@click.option("-m", "--mode", type=click.Choice(["crop", "pad"]), default="crop", show_default=True,
              help="If slices don't match the ratio: center-crop them, or pad them.")
@click.option("-b", "--border", default=0, show_default=True, help="Border around each slice, px.")
@common_options
def split_cmd(inputs, parts, mode, border, **opts):
    """Split each wide image into side-by-side posts (a seamless swipe carousel).

    A 3:2 horizontal split in two gives two 3:4 verticals with no cropping.

        instaprep split panorama.jpg -n 3
    """
    s = make_settings(**opts)
    for f in expand_inputs(inputs):
        click.echo(f"Splitting {f.name} into {parts}")
        for i, img in enumerate(split_posts(s, imaging.load(f), parts, mode, border), 1):
            s.write(img, f"{f.stem}_split{i}.jpg")


@main.command("auto")
@INPUTS
@click.option("--horizontal", type=click.Choice(["stack", "split", "pad"]), default="stack",
              show_default=True,
              help="What to do with horizontals: stack consecutive pairs, split each, or pad each.")
@click.option("-b", "--border", default=40, show_default=True,
              help="Border for padded singles (verticals, squares, leftover horizontals), px.")
@click.option("-g", "--gap", default=0, show_default=True, help="Gap between stacked images, px.")
@click.option("--stack-border", default=0, show_default=True, help="Outer border of stacked posts, px.")
@click.option("--stack-fill/--stack-fit", default=True, show_default=True,
              help="Stacked pairs: crop slightly to cover the post, or keep uncropped and pad.")
@common_options
def auto_cmd(inputs, horizontal, border, gap, stack_border, stack_fill, **opts):
    """Build a uniform carousel from a mixed set of photos, keeping their order.

    \b
    - consecutive horizontals are paired and stacked (or split / padded, see --horizontal)
    - verticals, squares and an unpaired horizontal are padded onto the canvas
    Outputs are numbered 01_, 02_, ... in carousel order.

        instaprep auto ./export -o ./post
    """
    s = make_settings(**opts)
    files = expand_inputs(inputs)
    images = [(f, imaging.load(f)) for f in files]
    n = 0

    def emit(img: Image.Image, label: str) -> None:
        nonlocal n
        n += 1
        s.write(img, f"{n:02d}_{label}.jpg")

    i = 0
    while i < len(images):
        f, img = images[i]
        kind = imaging.orientation(img)
        if kind == "horizontal" and horizontal == "stack" and i + 1 < len(images) \
                and imaging.orientation(images[i + 1][1]) == "horizontal":
            f2, img2 = images[i + 1]
            click.echo(f"Stacking {f.name} + {f2.name}")
            emit(stack_post(s, [img, img2], gap, stack_border, stack_fill), f"{f.stem}_{f2.stem}")
            i += 2
            continue
        if kind == "horizontal" and horizontal == "split":
            click.echo(f"Splitting {f.name}")
            for j, part in enumerate(split_posts(s, img, 2, "crop", 0), 1):
                emit(part, f"{f.stem}_split{j}")
        else:
            click.echo(f"Padding {f.name} ({kind})")
            emit(pad_post(s, img, border), f.stem)
        i += 1


@main.command("clean")
@INPUTS
@click.option("-o", "--out", "out_dir", type=click.Path(file_okay=False, path_type=Path),
              default="instagram", show_default=True, help="Output directory.")
@click.option("--in-place", is_flag=True, help="Overwrite the input files instead of writing to --out.")
@click.option("--all", "strip_all", is_flag=True,
              help="Also remove EXIF (camera, lens, date, GPS), IPTC and comments. "
                   "The color profile is always kept.")
def clean_cmd(inputs, out_dir, in_place, strip_all):
    """Remove AI/edit-provenance metadata from JPEGs, without re-encoding them.

    Strips Content Credentials (C2PA, e.g. what Adobe adds after Generative Remove,
    which Instagram reads for its "AI info" label) and XMP edit history. EXIF and the
    color profile are kept unless --all.

    Posts made by stack/pad/split/auto are already written without any of this metadata.

        instaprep clean ./export -o ./post
    """
    remove = {"c2pa", "xmp"} | ({"exif", "iptc", "comment"} if strip_all else set())
    for f in expand_inputs(inputs):
        if f.suffix.lower() not in {".jpg", ".jpeg"}:
            click.echo(f"Skipping {f.name}: only JPEG is supported")
            continue
        try:
            data, removed = imaging.strip_metadata(f.read_bytes(), remove)
        except ValueError as e:
            click.echo(f"Skipping {f.name}: {e}")
            continue
        target = f if in_place else out_dir / f.name
        if not in_place and target.resolve() == f.resolve():
            raise click.UsageError(f"{target} is the input file; use --in-place to overwrite it.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        click.echo(f"Cleaned {f.name}: removed {', '.join(removed) or 'nothing'}  -> {target}")


if __name__ == "__main__":
    main()
