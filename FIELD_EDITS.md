# Editing field scripts (the Makou Reactor way, from scripts)

Use `scripts/field_edit.py`. It edits at op level and rewrites exactly what Makou Reactor rewrites on save, so the result has no fragments or leftover bytes. Do not use `field_patch.py` for edits (superseded; its LZS encoder is still imported by `field_edit.py`). Do not patch bytes in place or lengthen scripts by hand.

Worked example (rc14, Guard Scorpion boss music): entity `cl`, slot 6 "Go away" in `nmkin_5`. CSR+ jumped over the cutscene straight to `MUSIC`, skipping `BMUSC 0`. Edit: first `JMPF` retargets to `BMUSC`; a new `JMPF` after `BMUSC` jumps to `MUSIC`. Edit file: `scripts/edits/nmkin5_scorpion_music.py`. Output is byte-identical to the Makou-saved field after decompression.

## 1. Read the script
```
python scripts/field_edit.py IMAGE STEM ENTITY SLOT --list     # op dump: offset, hex
```
- SLOT is the physical slot (0 = Init+Main together, 1..31). STEM is lowercase (`nmkin_5`).
- Opcode names/lengths: `scripts/libs/ff7_field_data.py`. Field layouts: Makou `Opcode.h`/`Opcode.cpp`. Jumps: `JMPF` (0x10) targets `pos + off + 1`.

## 2. Write an edit file
`scripts/edits/<name>.py` defines `edit(ops)`. Mutate the list: insert, replace or delete whole `Op`s. Jump operands are symbolic (`op.to` = target Op, `None` = slot end) and are recomputed on save. Build jumps with `jmp(0x10, target_op)`; retarget with `op.to = other`. Raises if a recomputed jump no longer fits its operand width. Use `from field_edit import jmp, Op`.

## 3. Apply
Back up the BIN first (`.pre-<name>`); DuckStation locks it, so `shutdown_system` first.
```
python scripts/field_edit.py cache/csr-plus/FINALFANTASY7_D1.bin nmkin_5 cl 6 scripts/edits/nmkin5_scorpion_music.py [--dry-run]
python scripts/repair_mode2_edc.py pristine/FINALFANTASY7_D1.bin cache/csr-plus/FINALFANTASY7_D1.bin -o cache/csr-plus/FINALFANTASY7_D1.bin
```
Run both without `-I` (`-I` breaks the `libs.*` import from the script directory).

What `field_edit.py` rewrites (same as Makou):
1. The slot blob (op-level; no fragments).
2. Later slot-table entries (+delta) and `pos_texts` (+delta).
3. The delta is absorbed by the padding before the AKAO blobs, so section sizes and pointers stay unchanged while there is slack. Only when it is used up does the section grow (AKAO kept 4-aligned, section pointers `ptrs[1..6]` shifted, AKAO offset table shifted).
4. The field is re-LZS-compressed (round trip asserted).
5. The FIELD dir record size (both-endian at record offsets 10 and 14).
6. The `FIELD.BIN` file table entry `(lba, size)` (gunzipped), repacked with zopfli (`pip install zopfli`) into the original length, mtime zeroed.

Asserted, else it aborts: compressed field fits its original sector count and does not overflow into the next file; table entry is unique; gzip fits `FIELD.BIN`'s size. Only compressed size differs from Makou's output (different LZS encoder, ~3 bytes); the game does not care.

Gotchas: Disc keys are lowercase, dir record names uppercase; a `\0` written via `python -c` in bash gets mangled, use a script file.

## 4. Test
See `TESTING.md`. Diff the decompressed field against the backup: only the intended ops should differ.

## 5. Release (do not push; publishing is the user's call)
```
python scripts/build_base_layer.py cache/csr-plus/FINALFANTASY7_D1.bin --version X.Y.Zrc#
python scripts/verify_builder_config.py --disc 1 --base csr-plus --no-cache
python scripts/validate_manifest.py
```
Then every mod layer is pinned to the old base: recut them in the Modding repo (`scripts/ff7mod.py rebuild csr-plus`, needs `pip install zopfli` and `FF7_CSR_ROOT` as a Windows-style path, e.g. `D:/projects/ff7-modding/Final-Fantasy-7-CSR`).
