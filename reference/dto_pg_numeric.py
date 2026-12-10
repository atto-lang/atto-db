"""Proposed bounded finite PostgreSQL NUMERIC reference, not an Atto ABI.

Signed integer coefficient (up to 128 decimal digits), scale 0..64.
Preserves declared scale and rejects noncanonical groups, non-finite values,
loss of fractional digits, and out-of-profile data. Zero has positive sign.
"""
import struct

MAX_COEFF = 10**128 - 1
MAX_SCALE = 64
MAX_GROUPS = 33


def encode(coefficient, scale):
    if type(coefficient) is not int or type(scale) is not int:
        raise ValueError("integer coefficient and scale required")
    if not -MAX_COEFF <= coefficient <= MAX_COEFF or not 0 <= scale <= MAX_SCALE:
        raise ValueError("numeric profile bound")
    sign = 0x4000 if coefficient < 0 else 0
    magnitude = abs(coefficient)
    if magnitude == 0:
        return struct.pack(">hhHH", 0, 0, 0, scale)
    fractional_groups = (scale + 3) // 4
    pad = fractional_groups * 4 - scale
    magnitude *= 10**pad
    groups = []
    while magnitude:
        magnitude, group = divmod(magnitude, 10000)
        groups.append(group)
    weight = len(groups) - fractional_groups - 1
    groups.reverse()
    while groups and groups[-1] == 0:
        groups.pop()
    return struct.pack(">hhHH", len(groups), weight, sign, scale) + b"".join(
        struct.pack(">H", g) for g in groups
    )


def decode(data):
    if type(data) is not bytes or not 8 <= len(data) <= 8 + 2 * MAX_GROUPS:
        raise ValueError("numeric length")
    count, weight, sign, scale = struct.unpack(">hhHH", data[:8])
    if not 0 <= count <= MAX_GROUPS or len(data) != 8 + count * 2:
        raise ValueError("numeric group count")
    if sign not in (0, 0x4000) or scale > MAX_SCALE or not -16 <= weight <= 31:
        raise ValueError("numeric header")
    groups = struct.unpack(f">{count}H", data[8:])
    if any(g >= 10000 for g in groups):
        raise ValueError("numeric group range")
    if count == 0:
        coefficient = 0
    else:
        if not groups[0] or not groups[-1]:
            raise ValueError("noncanonical leading/trailing group")
        magnitude = 0
        for group in groups:
            magnitude = magnitude * 10000 + group
        shift = 4 * (weight - count + 1) + scale
        if shift >= 0:
            coefficient = magnitude * 10**shift
        else:
            coefficient, remainder = divmod(magnitude, 10**(-shift))
            if remainder:
                raise ValueError("fractional precision loss")
        if sign:
            coefficient = -coefficient
    if encode(coefficient, scale) != data:
        raise ValueError("noncanonical numeric")
    return coefficient, scale
