"""Compare two pages by their picture: the same sheet, or only a similar one?

Two scans of a sheet are never identical in every pixel. The paper lies differently, and the
scanner adds noise. So the second picture is first laid over the first one. Then each small
area has to show the same print. A single other digit is enough to tell two pages apart.
"""

from functools import lru_cache

import numpy as np
from PIL import Image

WIDTH = 1130
STEP = 6
# About four digits of small print.
WINDOW = (3, 6)
SAME = 0.87
# The recognised numbers differ: a misread digit or another document, so look more closely.
SAME_DOUBTFUL = 0.9
SPECK = 60


@lru_cache(maxsize=4)
def load(path):
    with Image.open(path, formats=["JPEG"]) as image:
        gray = image.convert("L")
    width = WIDTH if gray.width <= gray.height else round(WIDTH * 1.414)
    height = round(gray.height * width / gray.width)
    # Receipts can be very long.
    return gray.resize((width, min(height, 4 * width)), Image.Resampling.LANCZOS)


def paper(gray):
    histogram = gray.histogram()[100:]
    return 100 + histogram.index(max(histogram))


def ink(gray):
    """0 for the paper, 1 for print. Contrast and shade of the paper no longer matter."""
    white = paper(gray)
    return np.clip((white - np.asarray(gray, np.float32)) / white - 0.12, 0, 0.5) * 2


def offset(a, b):
    """How far b has to move to lie on a, and how well it fits then."""
    a, b = a - a.mean(), b - b.mean()
    match = np.fft.irfft2(np.fft.rfft2(a) * np.conj(np.fft.rfft2(b)), a.shape)
    place = np.unravel_index(match.argmax(), match.shape)
    moved = [int(p if p <= size // 2 else p - size) for p, size in zip(place, match.shape)]
    return *moved, match.max() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6)


def matrix(rows):
    return np.hstack([rows, [[0], [0], [1]]])


def refine(a, b, size, reach):
    """Position, slope and scale from the offsets of many tiles. Tiles that differ are left out."""
    edge = np.hanning(size)[:, None] * np.hanning(size)
    here, there = [], []
    for y in range(0, a.shape[0] - size + 1, size // 2):
        for x in range(0, a.shape[1] - size + 1, size // 2):
            left, right = a[y : y + size, x : x + size], b[y : y + size, x : x + size]
            if min(left.sum(), right.sum()) < 30:
                continue
            dy, dx, fit = offset(left * edge, right * edge)
            if fit > 0.35 and max(abs(dy), abs(dx)) <= reach:
                here.append((y + size / 2, x + size / 2, 1))
                there.append((y + size / 2 - dy, x + size / 2 - dx))
    here, there = np.array(here), np.array(there)
    keep = np.ones(len(here), bool)
    for _ in range(6):
        if keep.sum() < 4:
            return None
        found = np.linalg.lstsq(here[keep], there[keep], rcond=None)[0]
        error = np.abs(here @ found - there).max(1)
        better = error <= max(1.5, 2 * np.median(error))
        if (better == keep).all():
            break
        keep = better
    scale = max(abs(found[0, 0] - 1), abs(found[1, 1] - 1))
    return found if scale < 0.12 and abs(found[0, 1]) < 0.08 else None


def lay(gray, move, size):
    values = (move[1, 1], move[0, 1], move[2, 1], move[1, 0], move[0, 0], move[2, 0])
    return ink(
        gray.transform(
            size, Image.Transform.AFFINE, values, Image.Resampling.BICUBIC, fillcolor=paper(gray)
        )
    )


def overlay(first, second):
    """The print of both pages, the second one laid over the first."""
    target = ink(first)
    small = [
        ink(g.resize((g.width // 4, g.height // 4), Image.Resampling.BOX)) for g in (first, second)
    ]
    height = max(s.shape[0] for s in small)
    small = [np.pad(s, ((0, height - s.shape[0]), (0, 0))) for s in small]
    dy, dx, _ = offset(*small)
    move = np.array([[1, 0], [0, 1], [-4 * dy, -4 * dx]], float)
    for size, reach in ((256, 60), (160, 16), (128, 8)):
        found = refine(target, lay(second, move, first.size), size, reach)
        if found is not None:
            move = (matrix(found) @ matrix(move))[:, :2]
    return target, lay(second, move, first.size)


def areas(values):
    """Sums over windows that overlap each other."""
    rows, columns = values.shape[0] // STEP, values.shape[1] // STEP
    cells = values[: rows * STEP, : columns * STEP].reshape(rows, STEP, columns, STEP)
    total = np.pad(cells.sum((1, 3), dtype=np.float64), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    high, wide = WINDOW
    return total[high:, wide:] - total[:-high, wide:] - total[high:, :-wide] + total[:-high, :-wide]


def soften(values):
    for _ in range(2):
        padded = np.pad(values, ((1, 1), (0, 0)), mode="edge")
        values = ((padded[:-2] + 2 * padded[1:-1] + padded[2:]) / 4).T
    return values


def likeness(a, b):
    """The worst matching area with print, from 0 to 1. The paper gives way by two pixels."""
    a, b = soften(a), soften(b)
    count = WINDOW[0] * WINDOW[1] * STEP * STEP
    left, right = areas(a), areas(b)
    spread = areas(a * a) - left * left / count
    best = np.zeros_like(left)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            moved = np.roll(b, (dy, dx), (0, 1))
            total = areas(moved)
            other = areas(moved * moved) - total * total / count
            both = spread * other
            match = (areas(a * moved) - left * total / count) / np.sqrt(np.maximum(both, 0) + 9)
            # Inside a black bar or a large logo, there is nothing to compare but the shade.
            flat = (np.maximum(spread, other) < 0.01 * count) & (abs(left - total) < 0.1 * count)
            best = np.maximum(best, np.where(flat, 1.0, match))
    more, less = np.maximum(left, right), np.minimum(left, right)
    # Dust on empty paper is no print. The margin shows the edge of the sheet.
    use = (more > 25) & ~((less < 2) & (more < SPECK))
    use[: WINDOW[1]] = use[-WINDOW[1] :] = False
    use[:, : WINDOW[1] // 2] = use[:, -WINDOW[1] // 2 :] = False
    return float(best[use].min()) if use.any() else 1.0


def same_page(first, second, limit=SAME):
    first, second = load(first), load(second)
    if (
        first.width != second.width
        or abs(first.height / first.width / (second.height / second.width) - 1) > 0.1
    ):
        return False
    return likeness(*overlay(first, second)) >= limit
