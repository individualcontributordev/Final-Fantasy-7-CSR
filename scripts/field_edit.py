"""Makou-Reactor-style script edit of one FIELD/*.DAT in an FF7 PSX disc image.

  python field_edit.py IMAGE STEM ENTITY SLOT EDIT.py [--dry-run]
  python field_edit.py IMAGE STEM ENTITY SLOT --list

SLOT is the physical slot (0 = Init+Main together, 1..31). EDIT.py defines
``edit(ops)`` where ``ops`` is a list of ``Op``; mutate it (insert/replace/delete whole
ops). Jump operands are symbolic (``op.to`` = target Op or None for the slot end), so they
are recomputed on save, as Makou does. Build jumps with ``jmp(0x10, target_op)``.

What it rewrites, like Makou: the slot blob, later slot-table entries (+delta), pos_texts,
the pre-AKAO padding (absorbs the delta; the section only grows when there is none),
the LZS stream, the FIELD dir record size, the FIELD.BIN file-table entry (gzip repacked
with zopfli into the original length). Then run repair_mode2_edc.py.
"""
import argparse, gzip, importlib.util, struct, sys, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from field_patch import lzs_encode
from libs.ff7_field import JUMPS, SECTOR, USER, USER_OFF, Disc, _extent, _u32, decode, iso_dir, jump_target, lzs


class Op:
    def __init__(self, raw: bytes, to: "Op | None" = None, jumps: bool = False):
        self.raw, self.to, self.jumps = bytes(raw), to, jumps

    def __repr__(self):
        return f"Op({self.raw.hex()}{' ->' + self.to.raw.hex() if self.to else ''})"


def jmp(opcode: int, to: "Op | None") -> Op:
    """Unconditional jump op with a symbolic target (None = end of slot)."""
    assert opcode in JUMPS, hex(opcode)
    f = JUMPS[opcode]
    return Op(bytes([opcode]) + b"\0" * (f[0] + f[1] - 1), to, True)


def load_ops(blob: bytes) -> list[Op]:
    dec = decode(blob)
    by_pos = {p: Op(r) for p, r in dec}
    for p, r in dec:
        t = jump_target(p, r)
        if t is not None:
            op = by_pos[p]
            op.jumps = True
            if t != len(blob) and t not in by_pos:
                raise ValueError(f"jump at {p} targets mid-op {t}")
            op.to = by_pos.get(t)
    return [by_pos[p] for p, _ in dec]


def dump_ops(ops: list[Op]) -> bytes:
    pos, p = {}, 0
    for op in ops:
        pos[id(op)] = p
        p += len(op.raw)
    end, out = p, bytearray()
    for op in ops:
        raw, here = bytearray(op.raw), pos[id(op)]
        if op.jumps:
            off, size, shift, back = JUMPS[raw[0]]
            tgt = end if op.to is None else pos[id(op.to)]
            j = here - tgt if back else tgt - here - shift
            if not 0 <= j < 1 << 8 * size:
                raise ValueError(f"jump at {here} -> {tgt} does not fit {size} byte(s)")
            raw[off : off + size] = j.to_bytes(size, "little")
        out += raw
    return bytes(out)


def edit_field(raw: bytes, entity: str, slot: int, fn) -> bytes:
    """Apply fn(ops) to one slot of a decompressed field; returns the new decompressed field."""
    ptrs = list(struct.unpack_from("<7I", raw, 0))
    offs = [p - ptrs[0] + 28 for p in ptrs]
    sec = bytearray(raw[offs[0] : offs[1]])
    nb, pos_texts, nb_akao = sec[2], *struct.unpack_from("<HH", sec, 4)
    names = [bytes(sec[0x20 + 8 * i : 0x28 + 8 * i]).split(b"\0")[0].decode("latin1") for i in range(nb)]
    ent = names.index(entity)
    tbl = 0x20 + 8 * nb + 4 * nb_akao
    pos_akao = _u32(sec, 0x20 + 8 * nb) if nb_akao else len(sec)
    slots = [(i, j) for i in range(nb) for j in range(32)]
    val = {k: struct.unpack_from("<H", sec, tbl + 64 * k[0] + 2 * k[1])[0] for k in slots}
    a = val[(ent, slot)]
    greater = sorted(v for v in set(val.values()) if v > a)
    b = greater[0] if greater else min(x for x in (pos_akao, pos_texts) if x)
    ops = load_ops(bytes(sec[a:b]))
    fn(ops)
    blob = dump_ops(ops)
    delta = len(blob) - (b - a)
    # padding between the last text and the AKAO blobs absorbs the growth
    gap, tend = 0, 0
    if nb_akao and pos_texts:
        beg = struct.unpack_from("<H", sec, pos_texts + 2)[0]
        last = max(struct.unpack_from(f"<{beg // 2 - 1}H", sec, pos_texts + 2))
        tend = sec.find(b"\xff", pos_texts + last) + 1
        gap = pos_akao - tend
    new = bytearray(sec[:a]) + blob + sec[b:]
    ins = pos_akao + delta  # AKAO start inside `new`
    akao_shift = 0
    if delta <= gap:  # absorbed by the padding: section size and AKAO stay put
        if delta >= 0:
            del new[ins - delta : ins]
        else:
            new[ins:ins] = b"\0" * -delta
    else:  # padding used up: section grows, AKAO stays 4-aligned
        del new[ins - gap : ins]
        pad = -(pos_akao + delta - gap) % 4 if nb_akao else 0
        new[ins - gap : ins - gap] = b"\0" * pad
        akao_shift = delta - gap + pad
    for k, v in val.items():  # later slots move by delta; aliases of the edited slot do not
        if v >= b:
            struct.pack_into("<H", new, tbl + 64 * k[0] + 2 * k[1], v + delta)
    if pos_texts >= b:
        struct.pack_into("<H", new, 4, pos_texts + delta)
    for n in range(nb_akao):
        o = 0x20 + 8 * nb + 4 * n
        struct.pack_into("<I", new, o, _u32(new, o) + akao_shift)
    d_sec = len(new) - len(sec)
    for n in range(1, 7):
        ptrs[n] += d_sec
    head = struct.pack("<7I", *ptrs)
    return head + raw[28 : offs[0]] + bytes(new) + raw[offs[1] :]


def disc_write(img: bytearray, lba: int, data: bytes) -> None:
    for s in range((len(data) + USER - 1) // USER):
        off = (lba + s) * SECTOR + USER_OFF
        chunk = data[s * USER : (s + 1) * USER]
        img[off : off + len(chunk)] = chunk


def rec_offset(img, dir_lba: int, dir_size: int, name: str) -> tuple[int, int]:
    """(absolute sector index, offset in sector user data) of a directory record."""
    blob, i = _extent(img, dir_lba, dir_size), 0
    while i < len(blob):
        n = blob[i]
        if n == 0:
            i = (i // USER + 1) * USER
            continue
        nm = blob[i + 33 : i + 33 + blob[i + 32]].split(b";")[0].decode().upper()
        if nm == name:
            return dir_lba + i // USER, i % USER
        i += n
    raise KeyError(name)


def set_dir_size(img: bytearray, dir_lba, dir_size, name, size) -> None:
    sec, off = rec_offset(img, dir_lba, dir_size, name)
    base = sec * SECTOR + USER_OFF + off + 10
    img[base : base + 4] = struct.pack("<I", size)
    img[base + 4 : base + 8] = struct.pack(">I", size)


def apply(img: bytearray, stem: str, entity: str, slot: int, fn) -> dict:
    d = Disc(img)
    lba, size, _ = d.files[stem]
    dat = _extent(img, lba, size)
    old_c = _u32(dat, 0)
    raw = lzs(dat[4 : 4 + old_c])
    new_raw = edit_field(raw, entity, slot, fn)
    enc = lzs_encode(new_raw)
    assert lzs(enc) == new_raw, "LZS round trip failed"
    new_size = 4 + len(enc)
    sectors = lambda n: (n + USER - 1) // USER
    nxt = min((l for l, _, _ in d.files.values() if l > lba), default=None)
    assert nxt is None or lba + sectors(new_size) <= nxt, f"{stem}: {new_size} bytes overflow into next file"
    old_sectors = sectors(size)
    assert sectors(new_size) <= old_sectors, f"{stem}: needs {sectors(new_size)} sectors, has {old_sectors}"
    disc_write(img, lba, (struct.pack("<I", len(enc)) + enc).ljust(old_sectors * USER, b"\0")[: old_sectors * USER])
    fdir = iso_dir(img, "FIELD")
    set_dir_size(img, *iso_dir(img, "")["FIELD"][:2], stem.upper() + ".DAT", new_size)
    # FIELD.BIN: 8-byte header (gunzipped size, ?) + gzip; entry is (lba, size) of this file
    fl, fs, _ = fdir["FIELD.BIN"]
    fb = _extent(img, fl, fs)
    tab = bytearray(zlib.decompressobj(31).decompress(fb[8:]))
    pat = struct.pack("<II", lba, size)
    assert tab.count(pat) == 1, f"FIELD.BIN entry for {stem} not unique ({tab.count(pat)})"
    i = tab.find(pat)
    tab[i : i + 8] = struct.pack("<II", lba, new_size)
    import zopfli.gzip as zg

    gz = zg.compress(bytes(tab), numiterations=15)
    gz = gz[:4] + b"\0\0\0\0" + gz[8:]  # zero mtime like the original
    assert len(gz) + 8 <= fs, f"FIELD.BIN gzip {len(gz) + 8} > {fs}"
    assert gzip.decompress(gz) == bytes(tab)
    disc_write(img, fl, (fb[:8] + gz).ljust(fs, b"\0"))
    return {"raw": (len(raw), len(new_raw)), "file": (size, new_size), "gzip": len(gz)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("image"); ap.add_argument("stem"); ap.add_argument("entity"); ap.add_argument("slot", type=int)
    ap.add_argument("edit", nargs="?"); ap.add_argument("--list", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    img = bytearray(Path(a.image).read_bytes())
    if a.list:
        captured = {}
        d = Disc(img); lba, size, _ = d.files[a.stem.lower()]
        dat = _extent(img, lba, size)
        edit_field(lzs(dat[4 : 4 + _u32(dat, 0)]), a.entity, a.slot, lambda ops: captured.setdefault("ops", list(ops)))
        pos = 0
        for op in captured["ops"]:
            print(f"{pos:5d}  {op.raw.hex()}"); pos += len(op.raw)
        return
    spec = importlib.util.spec_from_file_location("edit_mod", a.edit)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    info = apply(img, a.stem.lower(), a.entity, a.slot, m.edit)
    print(a.stem, info, "(dry run)" if a.dry_run else "(written)")
    if not a.dry_run:
        Path(a.image).write_bytes(img)


if __name__ == "__main__":
    main()
