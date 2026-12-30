"""AES-256 decryption of single blocks, enough to read the user ID Assistant stores."""


def _times(a, b):
    """Multiply in the AES field."""
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = a << 1 ^ (0x11B if a & 0x80 else 0)
        b >>= 1
    return result


def _make_box():
    box = []
    for value in range(256):
        # The inverse is value to the power of 254.
        inverse = 1
        for _ in range(254):
            inverse = _times(inverse, value)
        out = 0x63
        for shift in range(5):
            out ^= inverse << shift | inverse >> (8 - shift)
        box.append(out & 0xFF)
    return box


BOX = _make_box()
INVERSE_BOX = [BOX.index(value) for value in range(256)]
UNMIX = [[_times(value, factor) for value in range(256)] for factor in (14, 11, 13, 9)]


def _round_keys(key):
    words = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    constant = 1
    for i in range(8, 60):
        word = words[-1]
        if i % 8 == 0:
            word = [BOX[value] for value in word[1:] + word[:1]]
            word[0] ^= constant
            constant = _times(constant, 2)
        elif i % 8 == 4:
            word = [BOX[value] for value in word]
        words.append([a ^ b for a, b in zip(words[i - 8], word)])
    return [sum(words[i:i + 4], []) for i in range(0, 60, 4)]


def decrypt(key, data):
    """Decrypt whole blocks, each on its own."""
    if len(key) != 32 or len(data) % 16:
        raise ValueError("needs a 32-byte key and whole blocks")
    keys = _round_keys(key)
    out = b""
    for start in range(0, len(data), 16):
        state = [a ^ b for a, b in zip(data[start:start + 16], keys[14])]
        for number in range(13, -1, -1):
            # Undo the row shift and the box, add the round key, then undo the column mix.
            state = [INVERSE_BOX[state[(i - 4 * (i % 4)) % 16]] ^ keys[number][i] for i in range(16)]
            if number:
                state = [
                    UNMIX[0][state[c + r]] ^ UNMIX[1][state[c + (r + 1) % 4]]
                    ^ UNMIX[2][state[c + (r + 2) % 4]] ^ UNMIX[3][state[c + (r + 3) % 4]]
                    for c in range(0, 16, 4) for r in range(4)
                ]
        out += bytes(state)
    return out
