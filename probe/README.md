# Runtime probe

Doorstop-based probe that logs English strings the game asks TMP/UGUI to
render. It is a development tool: it is **not** shipped in the installer.

## Why not BepInEx

This build ships a stripped `mscorlib.dll` without
`System.Reflection.Module.GetPEKind`, so the BepInEx 5 preloader fails with
`MissingMethodException` before any plugin loads. The probe therefore uses
UnityDoorstop directly and a standalone Harmony 2.4.3. BepInEx is not needed.

## Build

The build script expects:

- Doorstop files (`winhttp.dll`, `doorstop_config.ini`, `.doorstop_version`)
  from the BepInEx 5.4.23.6 x64 zip under `probe\vendor\bepinex`;
- standalone Harmony 2.4.3 under
  `probe\vendor\harmony\pkg\lib\net472\0Harmony.dll`.

```powershell
# one-time: unpack the two archives under probe\vendor
.\probe\build.ps1 -Install
```

`-Install` copies the Doorstop files, `ProbeLoader.dll` and `0Harmony.dll` into
`D:\Games\SunlessSkies_test`, rewrites `doorstop_config.ini`, and removes the old
broken `BepInEx` folder. It never launches the game.

## Run

1. Launch the **patched** test copy (`D:\Games\SunlessSkies_test`), not the live
   game.
2. Play normally (menu, chart, port, event, journal).
3. Check `D:\Games\SunlessSkies_test\probe\loader.log`:
   `loader start`, `log: ...`, `patched TMPro.TMP_Text::set_text`, `ready`.
4. Logs appear in `D:\Games\SunlessSkies_test\probe\logs\session-*.jsonl`.
5. Import them:

```powershell
python tools/coverage.py ingest
python tools/coverage.py open --check
python tools/coverage.py report
```

`open.tsv` is what the release gate reads. An empty file means no observed
untranslated text remains.

## What is logged

Only strings with more Latin letters than Cyrillic letters, at least two
characters, not containing `[qvd:`. Each `(text hash, scene)` pair is logged
once per session, with the hierarchy path and a build id
(`game version + Unity version + Assembly-CSharp hash`).

## Whitelist and fixes

```powershell
python tools/coverage.py whitelist --pattern "HIC SVNT DRACONES" --reason "diegetic Latin"
python tools/coverage.py close --hash <hash> --build <build> --note "fixed in 0.5.4"
```

Whitelisted items leave the queue but stay in `found.jsonl`.

## Uninstall

Delete from the game folder:

- `probe\`
- `winhttp.dll`
- `doorstop_config.ini`
- `.doorstop_version`

The game files themselves are untouched.
