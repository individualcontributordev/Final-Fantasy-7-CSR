"""Guard Scorpion music: skip the AKAO music-start ops after BMUSC (matches the Makou edit of rc13)."""
from field_edit import jmp


def edit(ops):
    bmusc = next(o for o in ops if o.raw == bytes.fromhex("f600"))
    music = next(o for o in ops if o.raw == bytes.fromhex("f000"))
    assert ops[0].jumps and ops[0].raw[0] == 0x10
    ops[0].to = bmusc
    ops.insert(ops.index(bmusc) + 1, jmp(0x10, music))
