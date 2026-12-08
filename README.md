# instaprep

Turn edited JPGs (e.g. Lightroom exports) into Instagram-ready posts of one uniform size,
so mixed horizontal/vertical shots can share a carousel without Instagram cropping them.

Default output: **3:4** JPEG (quality 100, no chroma subsampling), sRGB, at the **full resolution of the
source** — nothing is downscaled. Change with `--ratio 4:5`, or force a size with `--width 1440`.
Border/gap values are in pixels of a 1080px-wide post and scale with the real output size.

## Requirements

- Python 3.10 or newer
- [Pillow](https://python-pillow.org/) and [Click](https://click.palletsprojects.com/) (installed automatically)

## Installation

### Option 1: pipx (recommended for everyday use)

Installs `instaprep` as a global command in its own isolated environment:

```sh
pipx install git+https://github.com/AlanTheKnight/instaprep.git
instaprep --help
```

Upgrade later with `pipx upgrade instaprep`. Don't have pipx? `brew install pipx && pipx ensurepath`
(macOS) or `python3 -m pip install --user pipx && python3 -m pipx ensurepath`.

### Option 2: Poetry (for development)

```sh
git clone https://github.com/AlanTheKnight/instaprep.git
cd instaprep
poetry install
poetry run instaprep --help
```

Use `poetry shell` (or `eval $(poetry env activate)` on Poetry 2) to get `instaprep` on your PATH
without the `poetry run` prefix.

### Option 3: pip + virtualenv

```sh
git clone https://github.com/AlanTheKnight/instaprep.git
cd instaprep
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
instaprep --help
```

## Commands

```sh
# Two horizontals on top of each other -> one 3:4 post with no border
# (3:2 shots fit exactly; other shapes, e.g. 4:3, are center-cropped slightly)
instaprep stack a.jpg b.jpg
instaprep stack a.jpg b.jpg --fit                    # never crop, pad the sides instead
instaprep stack a.jpg b.jpg --gap 20 --border 40     # with white spacing

# White border around any image (vertical or horizontal)
instaprep pad photo.jpg --border 60

# One 3:2 horizontal -> two 3:4 verticals (seamless swipe)
instaprep split wide.jpg
instaprep split pano.jpg --parts 3                    # crops to fit ratio; --mode pad to pad instead

# Mixed folder -> numbered uniform carousel
#   consecutive horizontals are stacked in pairs, everything else padded
instaprep auto ./export -o ./post
instaprep auto ./export --horizontal split            # split horizontals instead of stacking

# Remove AI/edit-provenance metadata (C2PA Content Credentials, e.g. from Adobe Generative
# Remove, plus XMP edit history) - lossless, the image data is not re-encoded
instaprep clean ./export -o ./post
instaprep clean photo.jpg --in-place                  # overwrite the original
instaprep clean ./export --all                        # also drop EXIF/IPTC (keeps color profile)
```

`stack`, `pad`, `split` and `auto` already write their posts without any of this metadata.

Common options: `-o/--out` (default `./instagram`), `-r/--ratio`, `-w/--width`,
`-c/--color` (padding color, e.g. `black` or `#f5f5f5`), `-q/--quality`.

## License

[MIT](LICENSE)
