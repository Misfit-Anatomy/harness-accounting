"""
Pure-Python offline ISO/IEC 18004 QR Code SVG generator (Byte mode, ECC Level L).
Zero external dependencies — safe for air-gapped / stdlib-only deployments.
Supports Versions 1 through 10 (up to 271 UTF-8 bytes, comfortably covering
all `otpauth://totp/...` URIs).
"""

from __future__ import annotations

# GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(deg: int) -> list[int]:
    poly = [1]
    for i in range(deg):
        nxt = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, c in enumerate(poly):
            nxt[j] ^= c
            nxt[j + 1] ^= _gf_mul(c, root)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    msg = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = msg[i]
        if coef != 0:
            for j in range(1, len(gen)):
                msg[i + j] ^= _gf_mul(gen[j], coef)
    return msg[len(data):]


# Version specs for ECC Level L:
# version -> (total_codewords, ec_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw)
_VERSION_L_SPECS: dict[int, tuple[int, int, int, int, int, int]] = {
    1: (26, 7, 1, 19, 0, 0),
    2: (44, 10, 1, 34, 0, 0),
    3: (70, 15, 1, 55, 0, 0),
    4: (100, 20, 1, 80, 0, 0),
    5: (134, 26, 1, 108, 0, 0),
    6: (172, 18, 2, 68, 0, 0),
    7: (196, 20, 2, 78, 0, 0),
    8: (242, 24, 2, 97, 0, 0),
    9: (292, 30, 2, 116, 0, 0),
    10: (346, 18, 2, 68, 2, 69),
}

# Alignment pattern center coordinates (versions 1..10)
_ALIGNMENT_CENTERS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Precomputed 15-bit format info strings for ECC Level L (01) and masks 0..7
# (BCH(15,5) masked with 101010000010010)
def _bch_format_info(ec_bits: int, mask: int) -> int:
    data = (ec_bits << 3) | mask
    rem = data << 10
    gen = 0b10100110111
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= gen << (i - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _bch_version_info(version: int) -> int:
    rem = version << 12
    gen = 0b1111100100101
    for i in range(17, 11, -1):
        if rem & (1 << i):
            rem ^= gen << (i - 12)
    return (version << 12) | rem


def _select_version(byte_len: int) -> int:
    for v in range(1, 11):
        spec = _VERSION_L_SPECS[v]
        data_cw = spec[2] * spec[3] + spec[4] * spec[5]
        count_bits = 8 if v <= 9 else 16
        capacity_bits = data_cw * 8
        needed_bits = 4 + count_bits + byte_len * 8
        if needed_bits <= capacity_bits:
            return v
    raise ValueError(f"QR payload too long ({byte_len} bytes; max 271 bytes).")


def _encode_data_codewords(payload: bytes, version: int) -> list[int]:
    spec = _VERSION_L_SPECS[version]
    total_data_cw = spec[2] * spec[3] + spec[4] * spec[5]
    count_bits = 8 if version <= 9 else 16

    bits: list[int] = []

    def append_bits(val: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    # Byte mode indicator: 0100
    append_bits(0b0100, 4)
    append_bits(len(payload), count_bits)
    for b in payload:
        append_bits(b, 8)

    max_bits = total_data_cw * 8
    term_len = min(4, max_bits - len(bits))
    append_bits(0, term_len)

    while len(bits) % 8 != 0:
        bits.append(0)

    cws: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for j in range(8):
            val = (val << 1) | bits[i + j]
        cws.append(val)

    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(cws) < total_data_cw:
        cws.append(pad_bytes[idx % 2])
        idx += 1
    return cws


def _interleave_blocks(data_cws: list[int], version: int) -> list[int]:
    _, ec_len, g1_blocks, g1_dcw, g2_blocks, g2_dcw = _VERSION_L_SPECS[version]
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for _ in range(g1_blocks):
        blk = data_cws[offset: offset + g1_dcw]
        offset += g1_dcw
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_len))
    for _ in range(g2_blocks):
        blk = data_cws[offset: offset + g2_dcw]
        offset += g2_dcw
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_len))

    result: list[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for blk in data_blocks:
            if i < len(blk):
                result.append(blk[i])
    for i in range(ec_len):
        for blk in ec_blocks:
            if i < len(blk):
                result.append(blk[i])
    return result


def _make_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool) -> None:
        modules[r][c] = val
        is_func[r][c] = True

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_core = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, in_outer and (on_border or in_core))

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = (i % 2) == 0
        set_func(6, i, val)
        set_func(i, 6, val)

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS[version]
    for cy in centers:
        for cx in centers:
            if is_func[cy][cx]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = max(abs(dr), abs(dc)) != 1
                    set_func(cy + dr, cx + dc, val)

    # Dark module
    set_func(4 * version + 9, 8, True)

    # Reserve format info areas
    for i in range(9):
        if not is_func[8][i]:
            set_func(8, i, False)
        if not is_func[i][8]:
            set_func(i, 8, False)
    for i in range(8):
        if not is_func[8][size - 1 - i]:
            set_func(8, size - 1 - i, False)
    for i in range(7):
        if not is_func[size - 1 - i][8]:
            set_func(size - 1 - i, 8, False)

    # Version info for v >= 7
    if version >= 7:
        vinfo = _bch_version_info(version)
        for i in range(18):
            bit = bool((vinfo >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            set_func(r, c, bit)
            set_func(c, r, bit)

    return modules, is_func


def _place_codewords(modules: list[list[bool]], is_func: list[list[bool]], codewords: list[int]) -> None:
    size = len(modules)
    bits: list[int] = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)

    bit_idx = 0
    upward = True
    c = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                col = c + dc
                if not is_func[r][col]:
                    if bit_idx < len(bits):
                        modules[r][col] = bool(bits[bit_idx])
                        bit_idx += 1
        upward = not upward
        c -= 2


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _apply_format_info(modules: list[list[bool]], mask: int) -> None:
    size = len(modules)
    # ECC Level L indicator = 01
    fmt = _bch_format_info(0b01, mask)

    for i in range(6):
        modules[8][i] = bool((fmt >> i) & 1)
    modules[8][7] = bool((fmt >> 6) & 1)
    modules[8][8] = bool((fmt >> 7) & 1)
    modules[7][8] = bool((fmt >> 8) & 1)
    for i in range(9, 15):
        modules[14 - i][8] = bool((fmt >> i) & 1)

    for i in range(8):
        modules[size - 1 - i][8] = bool((fmt >> i) & 1)
    for i in range(8, 15):
        modules[8][size - 15 + i] = bool((fmt >> i) & 1)
    modules[4 * ((size - 17) // 4) + 9][8] = True


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0

    # Rule 1: runs of 5+ same color
    for r in range(size):
        run = 1
        for c in range(1, size):
            if modules[r][c] == modules[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2

    for c in range(size):
        run = 1
        for r in range(1, size):
            if modules[r][c] == modules[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2

    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = modules[r][c]
            if v == modules[r][c + 1] == modules[r + 1][c] == modules[r + 1][c + 1]:
                score += 3

    return score


def build_qr_matrix(data: str) -> list[list[bool]]:
    payload = data.encode("utf-8")
    version = _select_version(len(payload))
    data_cws = _encode_data_codewords(payload, version)
    final_cws = _interleave_blocks(data_cws, version)

    base, is_func = _make_base_matrix(version)
    _place_codewords(base, is_func, final_cws)

    size = len(base)
    best_score = None
    best_matrix = None
    for mask in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format_info(cand, mask)
        sc = _penalty_score(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_matrix = cand
    return best_matrix  # type: ignore[return-value]


def generate_qr_svg(data: str, module_size: int = 5, border: int = 4, dark: str = "#0f172a") -> str:
    """Return a clean standalone SVG QR code string for `data`."""
    matrix = build_qr_matrix(data)
    n = len(matrix)
    dim = (n + 2 * border) * module_size
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" role="img" aria-label="Authenticator QR code" shape-rendering="crispEdges">',
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>',
    ]
    path_cmds: list[str] = []
    for r, row in enumerate(matrix):
        y = (r + border) * module_size
        for c, val in enumerate(row):
            if val:
                x = (c + border) * module_size
                path_cmds.append(f"M{x},{y}h{module_size}v{module_size}h-{module_size}z")
    parts.append(f'<path d="{"".join(path_cmds)}" fill="{dark}"/>')
    parts.append("</svg>")
    return "".join(parts)
