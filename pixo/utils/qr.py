"""Pure-Python ISO/IEC 18004 QR Code encoder (Byte mode, ECC Level L, Versions 1-6)."""

from __future__ import annotations

from typing import List, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap

# Total data codewords & ECC codewords per block (single block for Versions 1-5 at ECC-L;
# Version 6-L uses 2 blocks of 68 data + 18 ECC).
_VERSION_SPECS = {
    1: {"size": 21, "data_bytes": 19, "ecc_per_block": 7, "blocks": 1, "align": []},
    2: {"size": 25, "data_bytes": 34, "ecc_per_block": 10, "blocks": 1, "align": [6, 18]},
    3: {"size": 29, "data_bytes": 55, "ecc_per_block": 15, "blocks": 1, "align": [6, 22]},
    4: {"size": 33, "data_bytes": 80, "ecc_per_block": 20, "blocks": 1, "align": [6, 26]},
    5: {"size": 37, "data_bytes": 108, "ecc_per_block": 26, "blocks": 1, "align": [6, 30]},
    6: {"size": 41, "data_bytes": 136, "ecc_per_block": 18, "blocks": 2, "align": [6, 34]},
}

# GF(256) tables with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        root = _EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_encode(data: List[int], ecc_len: int) -> List[int]:
    gen = _rs_generator(ecc_len)
    res = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data) :]


def _encode_data(payload: bytes) -> Tuple[int, List[int]]:
    n = len(payload)
    # Byte mode overhead: 4 bits mode + 8 bits length + 4 bits terminator = 16 bits (2 bytes)
    version = None
    for v in range(1, 7):
        if n + 2 <= _VERSION_SPECS[v]["data_bytes"]:
            version = v
            break
    if version is None:
        raise ValueError("Payload too long for QR Versions 1-6")

    spec = _VERSION_SPECS[version]
    total_data_bits = spec["data_bytes"] * 8

    bits: List[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(n, 8)
    for b in payload:
        push(b, 8)

    # Terminator up to 4 zero bits
    rem = total_data_bits - len(bits)
    push(0, min(4, max(0, rem)))

    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes: List[int] = []
    for i in range(0, len(bits), 8):
        byte = 0
        for b in bits[i : i + 8]:
            byte = (byte << 1) | b
        data_bytes.append(byte)

    pad_cycle = [0xEC, 0x11]
    idx = 0
    while len(data_bytes) < spec["data_bytes"]:
        data_bytes.append(pad_cycle[idx % 2])
        idx += 1

    blocks = spec["blocks"]
    ecc_len = spec["ecc_per_block"]
    if blocks == 1:
        codewords = data_bytes + _rs_encode(data_bytes, ecc_len)
    else:
        blk_size = len(data_bytes) // blocks
        data_blocks = [
            data_bytes[i * blk_size : (i + 1) * blk_size] for i in range(blocks)
        ]
        ecc_blocks = [_rs_encode(blk, ecc_len) for blk in data_blocks]
        codewords = []
        for col in range(blk_size):
            for blk in data_blocks:
                codewords.append(blk[col])
        for col in range(ecc_len):
            for eblk in ecc_blocks:
                codewords.append(eblk[col])

    return version, codewords


def _place_finder(grid: List[List[int]], locked: List[List[bool]], r0: int, c0: int) -> None:
    size = len(grid)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = r0 + dr, c0 + dc
            if 0 <= r < size and 0 <= c < size:
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    dark = (
                        dr in (0, 6)
                        or dc in (0, 6)
                        or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    grid[r][c] = 1 if dark else 0
                else:
                    grid[r][c] = 0
                locked[r][c] = True


def _place_alignment(grid: List[List[int]], locked: List[List[bool]], cr: int, cc: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = cr + dr, cc + dc
            if locked[r][c]:
                return
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = cr + dr, cc + dc
            dark = abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)
            grid[r][c] = 1 if dark else 0
            locked[r][c] = True


def _format_bits(mask_id: int) -> List[int]:
    # ECC Level L = 01 (2 bits) + mask_id (3 bits)
    data = (0b01 << 3) | mask_id
    rem = data << 10
    gen = 0b10100110111
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= gen << shift
    fmt = ((data << 10) | rem) ^ 0b101010000010010
    return [(fmt >> i) & 1 for i in range(14, -1, -1)]


def _apply_format(grid: List[List[int]], mask_id: int) -> None:
    size = len(grid)
    bits = _format_bits(mask_id)
    # Top-left around finder
    tl_coords = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    for bit, (r, c) in zip(bits, tl_coords):
        grid[r][c] = bit

    # Top-right & bottom-left
    other_coords = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for bit, (r, c) in zip(bits, other_coords):
        grid[r][c] = bit


def _mask_fn(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _penalty(grid: List[List[int]]) -> int:
    n = len(grid)
    score = 0
    # Rule 1: runs of 5+
    for r in range(n):
        run = 1
        for c in range(1, n):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Rule 3: finder-like patterns
    p1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    p2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for r in range(n):
        row = grid[r]
        for c in range(n - 10):
            seg = row[c : c + 11]
            if seg == p1 or seg == p2:
                score += 40
    for c in range(n):
        for r in range(n - 10):
            seg = [grid[r + k][c] for k in range(11)]
            if seg == p1 or seg == p2:
                score += 40
    # Rule 4: dark ratio
    dark = sum(sum(row) for row in grid)
    pct = (dark * 100) // (n * n)
    score += (abs(pct - 50) // 5) * 10
    return score


def generate_qr_matrix(text: str) -> List[List[int]]:
    payload = text.encode("utf-8")
    version, codewords = _encode_data(payload)
    spec = _VERSION_SPECS[version]
    size = spec["size"]

    grid = [[0] * size for _ in range(size)]
    locked = [[False] * size for _ in range(size)]

    _place_finder(grid, locked, 0, 0)
    _place_finder(grid, locked, 0, size - 7)
    _place_finder(grid, locked, size - 7, 0)

    align_pts = spec["align"]
    for cr in align_pts:
        for cc in align_pts:
            _place_alignment(grid, locked, cr, cc)

    # Timing patterns
    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        if not locked[6][i]:
            grid[6][i] = bit
            locked[6][i] = True
        if not locked[i][6]:
            grid[i][6] = bit
            locked[i][6] = True

    # Dark module
    grid[size - 8][8] = 1
    locked[size - 8][8] = True

    # Reserve format info cells
    for i in range(9):
        if i != 6:
            locked[8][i] = True
            locked[i][8] = True
    for i in range(size - 8, size):
        locked[8][i] = True
    for i in range(size - 7, size):
        locked[i][8] = True

    # Bitstream from codewords + remainder bits
    bitstream: List[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bitstream.append((cw >> shift) & 1)

    # Zigzag placement
    b_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not locked[r][c]:
                    bit = bitstream[b_idx] if b_idx < len(bitstream) else 0
                    b_idx += 1
                    grid[r][c] = bit
        upward = not upward
        col -= 2

    best_grid = None
    best_score = 10**9
    for mask_id in range(8):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not locked[r][c] and _mask_fn(mask_id, r, c):
                    cand[r][c] ^= 1
        _apply_format(cand, mask_id)
        sc = _penalty(cand)
        if sc < best_score:
            best_score = sc
            best_grid = cand

    assert best_grid is not None
    return best_grid


def render_qr_pixmap(
    text: str,
    pixel_size: int = 160,
    dark_color: str = "#111318",
    light_color: str = "#FFFFFF",
) -> QPixmap:
    matrix = generate_qr_matrix(text)
    n = len(matrix)
    quiet = 2
    total = n + quiet * 2
    scale = max(2, pixel_size // total)
    img_dim = total * scale

    img = QImage(img_dim, img_dim, QImage.Format.Format_ARGB32)
    img.fill(QColor(light_color))
    painter = QPainter(img)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(dark_color))
    for r in range(n):
        for c in range(n):
            if matrix[r][c]:
                painter.drawRect((c + quiet) * scale, (r + quiet) * scale, scale, scale)
    painter.end()

    pix = QPixmap.fromImage(img)
    if img_dim != pixel_size:
        pix = pix.scaled(
            pixel_size,
            pixel_size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    return pix
