#!/usr/bin/env python3
"""Which images get no fingerprint for varying along one axis only, on made-up images and on the stored pictures.

Backs docs/image-copies.md § 1. Fingerprints (the images of bands, the threshold that tells them, the
mirror-symmetric pictures), the note of ``PHASH_MIN_OFF_AXIS`` in ``crawler/image_hash.py`` and the entry of the
changelog on the images of bands.

A pHash compares the 63 low frequencies of an image with their median. An image of bands has all of them but
seven at zero, so its hash holds a few bits of the image, and two unrelated flags lie within the default distance
of each other. ``crawler.image_hash`` leaves such an image without a fingerprint, and tells it by the share of the
block's energy that lies off its first row and off its first column (``varies_on_both_axes``). The script reads:

* **flags**: three bands across or down the image, in several sizes, saved as PNG and as JPEG at two qualities.
  How many get a fingerprint, the largest share of energy off the axis, and what they gave without the rule:
  how many pairs of different flags lay within the default distance.
* **mirror-symmetric pictures**: half their frequencies are exactly zero and tie at the median without their
  being images of bands. How many get a fingerprint, how many bits it sets, and how often two different ones
  lie within the default distance, beside pictures that are not symmetric.
* **the stored pictures** of the project: how many the rule leaves without a fingerprint, the smallest shares
  of energy off the axis among the others, and how many stored fingerprints are those of an image of bands —
  told by their bits, or only by reading the file again (``hash_media --rehash`` drops those).

    python validation/image_bands.py                  # two minutes on 8 processors, for sixty thousand pictures
    python validation/image_bands.py --pictures 0     # the made-up images alone, a few seconds

Read when it was written: none of the 840 flags got a fingerprint, their share of energy off the axis 1.7e-06 at
most against a threshold of 1e-04; without the rule half the 338,100 pairs of different flags lay within the
default distance of 6, and a rule reading the frequencies tied at the median hashed 64 of the 672 JPEG. All 120
mirror-symmetric pictures got a fingerprint, on 12 to 20 bits (median 16), and 0.6% of their pairs lay within the
default distance, against none of the pairs of 120 pictures that are not symmetric. Of the 60,721 stored
pictures of a real corpus two were images of bands, both told by the bits of their stored fingerprint and none
needing to be hashed again; the lowest share off the axis among the others was 0.0002, one in a thousand was
under 0.019.

The figures of the third part are those of the corpus the script is run on. It reads the stored picture files
and their fingerprints, and writes nothing but its own images, in a temporary folder it removes.
"""

from __future__ import annotations

import argparse
import itertools
import multiprocessing
import os
import random
import shutil
import tempfile

import _setup

#: The made-up flags: their sizes, the JPEG qualities, and how many colourings of each.
SIZES = ((300, 200), (640, 427), (724, 543), (724, 407), (1000, 667), (1280, 853), (1400, 933))
QUALITIES = (20, 50, 75, 90)
COLOURS = ("#ffffff", "#0000a0", "#c80000", "#ff8c00", "#00823c", "#fad200", "#000000", "#78b4ff")
COLOURINGS = 12
#: Mirror-symmetric pictures, and pictures that are not, made for the comparison.
PICTURES = 120


def block(path: str):
    """The low-frequency block of the image at ``path`` as ``image_hash`` computes it, or ``None`` when the
    image is unreadable or uniform."""
    from crawler import image_hash

    import numpy as np
    from PIL import Image
    from scipy.fft import dct

    try:
        with Image.open(path) as image:
            image.load()
            gray = image.convert("L")
    except (OSError, ValueError):
        return None
    side = image_hash.PHASH_SIZE
    small = np.asarray(gray.resize((side, side), Image.Resampling.LANCZOS), dtype=float)
    if small.std() < image_hash.MIN_GRAY_STD:
        return None
    return dct(dct(small, axis=0, norm="ortho"), axis=1, norm="ortho")[
        : image_hash.PHASH_BLOCK, : image_hash.PHASH_BLOCK
    ]


def off_axis(freq) -> float:
    """The share of the block's energy, the DC term aside, off the row or the column that holds most of it."""
    import numpy as np

    energy = float(np.square(freq).sum() - freq[0, 0] ** 2)
    if energy <= 0:
        return 0.0
    return min(energy - float(np.square(freq[0, 1:]).sum()), energy - float(np.square(freq[1:, 0]).sum())) / energy


def unruled(freq) -> int:
    """The pHash of a block without any rule on bands: a bit for each frequency above the median."""
    import numpy as np

    coeffs = freq.ravel()[1:]
    bits = 0
    for bit in np.concatenate([[False], coeffs > np.median(coeffs)]):
        bits = (bits << 1) | int(bit)
    return bits


def stored(name: str) -> tuple[str, float | None]:
    """``(what the file is, its share of energy off the axis)``."""
    from django.conf import settings

    from crawler import image_hash

    path = os.path.join(settings.MEDIA_ROOT, name)
    if not os.path.exists(path):
        return "missing", None
    freq = block(path)
    if freq is None:
        return "unreadable or uniform", None
    return ("picture" if image_hash.varies_on_both_axes(freq) else "bands"), off_axis(freq)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pictures", type=int, default=None, help="stored pictures read (default: all; 0: none)")
    parser.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2)), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from crawler import image_hash
    from webapp.models import ImageFingerprint, MessagePicture

    import numpy as np
    from PIL import Image, ImageDraw

    distance = 6  # the default of --image-copy-distance
    rng = random.Random(args.seed)
    folder = tempfile.mkdtemp(prefix="pulpit-image-bands-")
    try:
        # ── flags ──
        colourings = rng.sample(list(itertools.permutations(COLOURS, 3)), COLOURINGS)
        flags = []  # (colouring and direction, the rule's answer, share off the axis, hash without the rule)
        for (width, height), colours, across in itertools.product(SIZES, colourings, (True, False)):
            image = Image.new("RGB", (width, height))
            for index, colour in enumerate(colours):
                box = (
                    (0, index * height // 3, width, (index + 1) * height // 3)
                    if across
                    else (index * width // 3, 0, (index + 1) * width // 3, height)
                )
                image.paste(colour, box)
            for kind, options in (("png", {}), *((f"q{quality}", {"quality": quality}) for quality in QUALITIES)):
                path = os.path.join(folder, f"flag.{'png' if kind == 'png' else 'jpg'}")
                image.save(path, **options)
                freq = block(path)
                flags.append(((colours, across), image_hash.fingerprint(path), off_axis(freq), unruled(freq), kind))
        hashed = sum(1 for flag in flags if flag[1] is not None)
        jpegs = [flag for flag in flags if flag[4] != "png"]
        pairs = [(a, b) for a, b in itertools.combinations(flags, 2) if a[0] != b[0]]
        near = sum(1 for a, b in pairs if image_hash.hamming(a[3], b[3]) <= distance)
        print(
            f"Flags of three bands: {len(flags)} images ({len(SIZES)} sizes, {COLOURINGS} colourings, across and "
            f"down, PNG and JPEG at {' and '.join(map(str, QUALITIES))})"
        )
        print(
            f"  with a fingerprint: {hashed}; largest share of energy off the axis: {max(f[2] for f in flags):.1e} "
            f"(JPEG: {max(f[2] for f in jpegs):.1e}); the threshold is {image_hash.PHASH_MIN_OFF_AXIS:g}"
        )
        print(
            f"  without the rule, of {len(pairs)} pairs of different flags {near} lay within a distance of "
            f"{distance} ({near / len(pairs):.1%}); with no frequency tied at the median: "
            f"{sum(1 for f in jpegs if bin(f[3]).count('1') == 31)} of the {len(jpegs)} JPEG, "
            f"{sum(1 for f in flags if f[4] == 'png' and bin(f[3]).count('1') == 31)} of the PNG"
        )

        # ── mirror-symmetric pictures, and pictures that are not ──
        def texture(seed: int) -> Image.Image:
            noise = np.random.default_rng([args.seed, seed]).random((16, 16)) * 255
            return Image.fromarray(noise.astype(np.uint8), "L").resize((256, 256), Image.Resampling.BICUBIC)

        def emblem(seed: int) -> Image.Image:
            draw_rng = random.Random(args.seed * 1000 + seed)
            image = Image.new("RGB", (512, 512), "#ffffff")
            draw = ImageDraw.Draw(image)
            for _ in range(6):
                x0, y0 = draw_rng.randint(0, 236), draw_rng.randint(0, 492)
                x1, y1 = draw_rng.randint(x0 + 5, 256), draw_rng.randint(y0 + 5, 512)
                colour = tuple(draw_rng.randint(0, 255) for _ in range(3))
                shape = draw.rectangle if draw_rng.random() < 0.5 else draw.ellipse
                for left, right in ((x0, x1), (511 - x1, 511 - x0)):
                    shape([left, y0, right, y1], fill=colour)
            return image

        for label, make, extension in (
            ("Mirror-symmetric pictures (shapes mirrored left to right)", emblem, "png"),
            ("Pictures that are not symmetric (smooth random textures)", texture, "png"),
        ):
            hashes = []
            for seed in range(PICTURES):
                path = os.path.join(folder, f"picture.{extension}")
                make(seed).save(path)
                found = image_hash.fingerprint(path)
                if found is not None:
                    hashes.append(found[0] & 0xFFFFFFFFFFFFFFFF)
            set_bits = [bin(value).count("1") for value in hashes]
            close = sum(1 for a, b in itertools.combinations(hashes, 2) if image_hash.hamming(a, b) <= distance)
            total = len(hashes) * (len(hashes) - 1) // 2
            print(f"{label}: {PICTURES} images")
            print(
                f"  with a fingerprint: {len(hashes)}; bits set: {min(set_bits)} to {max(set_bits)} (median "
                f"{int(np.median(set_bits))}); pairs within a distance of {distance}: {close} of {total} "
                f"({close / total:.2%})"
            )
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    # ── the stored pictures ──
    if args.pictures == 0:
        return
    files = dict(MessagePicture.objects.exclude(picture="").values_list("telegram_id", "picture"))
    rows = dict(ImageFingerprint.objects.filter(kind=ImageFingerprint.KIND_PICTURE).values_list("telegram_id", "phash"))
    connections.close_all()
    chosen = sorted(files.items())
    if args.pictures is not None:
        chosen = random.Random(args.seed).sample(chosen, min(args.pictures, len(chosen)))
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        read = pool.map(stored, [name for _photo, name in chosen], chunksize=200)
    kinds: dict[str, int] = {}
    for kind, _share in read:
        kinds[kind] = kinds.get(kind, 0) + 1
    shares = sorted(share for kind, share in read if kind == "picture")
    bands = [photo for (photo, _name), (kind, _share) in zip(chosen, read, strict=True) if kind == "bands"]
    with_row = [photo for photo in bands if photo in rows]
    told = [photo for photo in with_row if not image_hash.has_structure(rows[photo])]
    print(f"\nStored pictures: {len(chosen)} files of {len(files)}, {len(rows)} fingerprints stored")
    print("  " + ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items(), key=lambda item: -item[1])))
    if shares:
        print(
            f"  share of energy off the axis among the pictures: smallest {shares[0]:.4f}, one in a thousand under "
            f"{shares[len(shares) // 1000]:.4f}, one in a hundred under {shares[len(shares) // 100]:.3f}"
        )
    print(
        f"  images of bands: {len(bands)}; {len(with_row)} of them have a stored fingerprint, {len(told)} told by "
        f"its bits and not read, {len(with_row) - len(told)} to be dropped by hashing the files again"
    )
    unread = sum(1 for value in rows.values() if not image_hash.has_structure(value))
    tied = sum(1 for value in rows.values() if bin(value & 0xFFFFFFFFFFFFFFFF).count("1") != 31)
    print(
        f"  stored fingerprints not read for lying on one row or column of the block: {unread} of {len(rows)}; with "
        f"a frequency tied at the median (other than 31 bits set): {tied}"
    )


if __name__ == "__main__":
    main()
