"""Perceptual fingerprints of the stored message pictures (``hash_media``, ``crawl_channels --hash-images``).

Two 64-bit hashes per image, computed with Pillow and numpy (no extra dependency):

* **pHash** (Zauner 2010): the image is reduced to 32 × 32 grayscale, its 2-D discrete cosine transform
  taken, and the 8 × 8 lowest frequencies — the DC term excluded — compared with their median. Robust to
  re-encoding, resizing and mild colour or contrast changes; the hash ``network.image_copies`` matches on.
* **dHash**: 9 × 8 grayscale, one bit per horizontal gradient sign — a second, independent fingerprint
  kept for audits (the matching does not read it).

A near-uniform image (a blank, a flat colour) has no usable fingerprint — every bit is noise and it would
match every other flat image — so it is skipped, like an unreadable file. So is an image that **varies along
one axis only** (horizontal or vertical bands, a two-colour split, a flat flag): all its low frequencies but
those of one row or one column of the block are zero, or what a JPEG leaves of zero, so the hash holds a few
bits of the image and noise, and two such images lie within a few bits of each other without showing the same
thing. It is told by where the energy of the block lies (:data:`PHASH_MIN_OFF_AXIS`), not by frequencies tied
at the median: a JPEG breaks those ties, and a mirror-symmetric picture, half of whose frequencies are exactly
zero, has them without being an image of bands. Files are hashed once per Telegram photo id: a forward shares
its source's file, so it shares its fingerprint.
"""

import logging
import os
from collections.abc import Callable

from django.conf import settings

import numpy as np
from scipy.fft import dct

logger = logging.getLogger(__name__)

#: Side of the grayscale thumbnail the DCT runs on, and of the low-frequency block kept.
PHASH_SIZE = 32
PHASH_BLOCK = 8
#: Standard deviation (0–255 grayscale) below which a thumbnail counts as uniform and is not hashed.
MIN_GRAY_STD = 4.0
#: Least share of the block's energy (the DC term aside) that must lie off its first row, and off its first
#: column, for an image to be hashed: under it the image varies along one axis only. Images of bands saved as
#: JPEG, at any quality, stay under a hundred-thousandth; of the sixty thousand stored pictures of a real corpus
#: the lowest stood at two thousandths (validation/image_bands.py).
PHASH_MIN_OFF_AXIS = 1e-4
#: The bits of a hash that hold the first row and the first column of the block (``_to_signed`` packs the
#: block row by row, its first cell in the highest bit).
_FIRST_ROW_BITS = sum(1 << (PHASH_BLOCK * PHASH_BLOCK - 1 - column) for column in range(PHASH_BLOCK))
_FIRST_COLUMN_BITS = sum(1 << (PHASH_BLOCK * PHASH_BLOCK - 1 - PHASH_BLOCK * row) for row in range(PHASH_BLOCK))
_ALL_BITS = (1 << (PHASH_BLOCK * PHASH_BLOCK)) - 1


def _to_signed(bits: np.ndarray) -> int:
    """Pack 64 booleans into a signed 64-bit integer (the range a BigIntegerField stores)."""
    value = 0
    for bit in bits.ravel():
        value = (value << 1) | int(bool(bit))
    return value - (1 << 64) if value >= 1 << 63 else value


def varies_on_both_axes(freq: np.ndarray) -> bool:
    """Whether the low-frequency block ``freq`` is that of an image varying along both axes: at least
    :data:`PHASH_MIN_OFF_AXIS` of its energy, the DC term aside, lies off its first row, and as much off its
    first column. Bands across the image put all of it in the first column, bands down the image in the first
    row."""
    energy = float(np.square(freq).sum() - freq[0, 0] ** 2)
    if energy <= 0:
        return False
    along_row = float(np.square(freq[0, 1:]).sum())
    along_column = float(np.square(freq[1:, 0]).sum())
    return min(energy - along_row, energy - along_column) >= PHASH_MIN_OFF_AXIS * energy


def _examine(path: str) -> tuple[tuple[int, int, int, int] | None, bool]:
    """``(fingerprint of the image at path or None, whether the file could be read)``."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as img:
            img.load()
            width, height = img.size
            gray = img.convert("L")
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        logger.debug("cannot hash %s: %s", path, exc)
        return None, False
    resample = Image.Resampling.LANCZOS
    small = np.asarray(gray.resize((PHASH_SIZE, PHASH_SIZE), resample), dtype=float)
    if small.std() < MIN_GRAY_STD:
        return None, True
    freq = dct(dct(small, axis=0, norm="ortho"), axis=1, norm="ortho")[:PHASH_BLOCK, :PHASH_BLOCK]
    if not varies_on_both_axes(freq):
        return None, True  # bands, a two-colour split
    coeffs = freq.ravel()[1:]  # drop the DC term: it carries brightness, not structure
    phash_bits = np.concatenate([[False], coeffs > np.median(coeffs)])
    diff = np.asarray(gray.resize((PHASH_BLOCK + 1, PHASH_BLOCK), resample), dtype=float)
    dhash_bits = diff[:, 1:] > diff[:, :-1]
    return (_to_signed(phash_bits), _to_signed(dhash_bits), width, height), True


def fingerprint(path: str) -> tuple[int, int, int, int] | None:
    """``(phash, dhash, width, height)`` of the image at ``path``, or ``None`` when it is unreadable, uniform or
    varies along one axis only (module docstring)."""
    return _examine(path)[0]


def has_structure(phash: int) -> bool:
    """Whether a stored pHash can be the fingerprint of an image varying along both axes: it has a bit set off
    the first row of the block and a bit set off its first column.

    Until 0.32 an image of bands was hashed all the same, on the few bits of the one row or column that holds
    its frequencies: such a row is not read as a fingerprint (``network.image_copies``), whether or not the file
    is hashed again. This tells only the bands whose other frequencies were exactly zero. Saved as JPEG they
    were not, and the row cannot be told from a picture's by its bits: those files have to be hashed again
    (``hash_media --rehash``).
    """
    bits = phash & _ALL_BITS
    return bool(bits & ~_FIRST_ROW_BITS & _ALL_BITS) and bool(bits & ~_FIRST_COLUMN_BITS & _ALL_BITS)


def hamming(a: int, b: int) -> int:
    """Bits that differ between two signed 64-bit hashes."""
    return ((a ^ b) & 0xFFFFFFFFFFFFFFFF).bit_count()


def hash_stored_pictures(
    *,
    limit: int | None = None,
    rehash: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Fingerprint every stored message-picture file not fingerprinted yet (or all with ``rehash``).

    One file per Telegram photo id. A fingerprint whose ``file_name`` no longer matches the stored file
    (the photo was re-downloaded) is refreshed, and the fingerprint of a file that is read and gets none — an
    image of bands hashed under an earlier rule, met again with ``rehash`` — is dropped; that of a file that
    cannot be read is left as it is. Returns ``{"hashed", "skipped", "dropped", "unchanged"}`` counts
    (``skipped``: unreadable, uniform or bands, the dropped ones included).
    """
    from webapp.models import ImageFingerprint, MessagePicture

    existing = dict(
        ImageFingerprint.objects.filter(kind=ImageFingerprint.KIND_PICTURE).values_list("telegram_id", "file_name")
    )
    files: dict[int, str] = {}
    for tid, name in (
        MessagePicture.objects.exclude(picture="").values_list("telegram_id", "picture").iterator(chunk_size=5000)
    ):
        files.setdefault(tid, name)
    todo = [(tid, name) for tid, name in files.items() if rehash or existing.get(tid) != name]
    if limit is not None:
        todo = todo[: max(int(limit), 0)]
    counts = {"hashed": 0, "skipped": 0, "dropped": 0, "unchanged": len(files) - len(todo)}
    total = len(todo)
    for i, (tid, name) in enumerate(todo, start=1):
        result, readable = _examine(os.path.join(settings.MEDIA_ROOT, name))
        if result is None:
            counts["skipped"] += 1
            if readable and tid in existing:
                dropped, _ = ImageFingerprint.objects.filter(
                    telegram_id=tid, kind=ImageFingerprint.KIND_PICTURE
                ).delete()
                counts["dropped"] += dropped
        else:
            phash, dhash, width, height = result
            ImageFingerprint.objects.update_or_create(
                telegram_id=tid,
                kind=ImageFingerprint.KIND_PICTURE,
                defaults={"phash": phash, "dhash": dhash, "width": width, "height": height, "file_name": name},
            )
            counts["hashed"] += 1
        if progress and (i % 500 == 0 or i == total):
            progress(f"hashing images … {i}/{total}")
    return counts
