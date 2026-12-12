"""Patch decompressed bytes of one FIELD/*.DAT in an FF7 PSX disc image, in place.

  python field_patch.py IMAGE STEM --find HEX --replace HEX     (same length, find must be unique)
  python field_patch.py IMAGE STEM --roundtrip                   (re-encode only, prove the codec)

The compressed result must fit the file's existing sectors; sizes elsewhere never change.
Run repair_mode2_edc.py afterwards to refresh sector EDC/ECC.
"""
import argparse, struct, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from libs.ff7_field import SECTOR, USER, USER_OFF, Disc, _extent, lzs


def lzs_encode(raw: bytes) -> bytes:
    """Okumura LZSS matching lzs(): ring 4096, cursor 4078, matches 3..18, distance <= 4095."""
    out, idx, i, n = bytearray(), defaultdict(list), 0, len(raw)
    flags_pos, bit = None, 8

    def add(pos):
        if pos + 2 < n:
            idx[raw[pos : pos + 3]].append(pos)

    while i < n:
        if bit == 8:
            flags_pos, bit = len(out), 0
            out.append(0)
        best_len = best_j = 0
        for j in reversed(idx.get(raw[i : i + 3], [])[-1024:]):
            if i - j > 4095:
                break
            k = 3
            while k < 18 and i + k < n and raw[j + k] == raw[i + k]:
                k += 1
            if k > best_len:
                best_len, best_j = k, j
        if best_len >= 3:
            start = (4078 + best_j) & 4095
            out += bytes((start & 255, (start >> 4 & 0xF0) | (best_len - 3)))
            step = best_len
        else:
            out[flags_pos] |= 1 << bit
            out.append(raw[i])
            step = 1
        for p in range(i, i + step):
            add(p)
        i += step
        bit += 1
    out[flags_pos] |= (0xFF << bit) & 0xFF  # unused flag bits: decoder never reads them
    return bytes(out)


def patch(img: bytearray, stem: str, find=None, repl=None) -> tuple[int, int]:
    lba, size, _ = Disc(img).files[stem]
    dat = _extent(img, lba, size)
    old_len = struct.unpack_from("<I", dat)[0]
    raw = lzs(dat[4 : 4 + old_len])
    if find is not None:
        assert len(find) == len(repl) and raw.count(find) == 1, "find must be unique, same length"
        raw = raw.replace(find, repl)
    enc = lzs_encode(raw)
    assert lzs(enc) == raw, "encoder round trip failed"
    new = struct.pack("<I", len(enc)) + enc
    assert len(new) <= size, f"compressed {len(new)} exceeds file {size}"
    new = new.ljust(size, b"\0")
    for s in range((size + USER - 1) // USER):
        off = (lba + s) * SECTOR + USER_OFF
        chunk = new[s * USER : (s + 1) * USER]
        img[off : off + len(chunk)] = chunk
    return old_len + 4, len(enc) + 4


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("image"); ap.add_argument("stem")
    ap.add_argument("--find"); ap.add_argument("--replace"); ap.add_argument("--roundtrip", action="store_true")
    a = ap.parse_args()
    img = bytearray(Path(a.image).read_bytes())
    old, new = patch(img, a.stem, bytes.fromhex(a.find) if a.find else None, bytes.fromhex(a.replace) if a.replace else None)
    if not a.roundtrip:
        Path(a.image).write_bytes(img)
    print(f"{a.stem}: compressed {old} -> {new} bytes", "(dry run)" if a.roundtrip else "(written)")
