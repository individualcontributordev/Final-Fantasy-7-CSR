# Playing the game to test a change

Agents drive DuckStation through its MCP server; the user plays the final BIN on a Linux laptop. Audio cannot be heard through the MCP, so music and sound changes are confirmed by the user by ear. Say so.

## Setup
- Boot the working BIN (`cache/csr-plus/FINALFANTASY7_D1.bin`, or a mod build from the Modding repo's `cache/`). `boot_game`, then `set_speed` fast-forward (and turbo) on. Keep it on for all navigation.
- DuckStation here is portable 0.1.12000 and reads save-state format 87 only. Use the memory-card route: the user's save is on the card in slot 1. Do not use save states from other builds.
- `load_state` swaps the disc to the path stored in the state. Check `get_disc_info.media_path` after loading.
- Leave the user's own DuckStation instance alone (port 2345); use another instance.
- The BIN is locked while running: `shutdown_system` before patching or repairing it.

## Controls (FF7 NTSC-U)
- Circle = confirm. Cross = cancel, and hold it to run.
- `press_button` takes `duration_frames`; `input_sequence` takes steps of `{buttons, duration_frames}`. Send only the directions the user states, literally.

## Loading the save
1. `reset`.
2. Press Start (4-frame presses, about 120 frames apart) until the "NEW GAME / Continue?" screen appears.
3. Mash Circle until the saved room appears.
4. Do not send movement before the load finishes (a "Checking Memory card" screen means it has not).

## Taking screenshots
`take_screenshot` with a path in the session scratchpad. Look at it before moving on: compare it with what the user described, not with what you expect.

## Checking a change
- Walk the exact route to the edited scene; run (hold Cross) through random battles.
- Confirm the scene by screenshot (name it to the user), then confirm the effect. For data/script changes, also diff the decompressed field against the pre-patch backup.
- Known route (Guard Scorpion, Disc 1), user's exact words: load save, run Down+Right (hold Cross), in the next scene run Up, mash Circle (turbo confirm) to pick up the materia, run Up to start the fight. Wait for the load to finish first (screenshot shows the pipe room). A random battle may interrupt; run from it.
- Report what was observed. Audio and anything you could not see is "unverified", not "works".
