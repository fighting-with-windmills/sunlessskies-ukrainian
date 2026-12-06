# Runtime probe

BepInEx 5 plugin that logs English strings the game asks TMP/UGUI to render.
It is a development tool: it is **not** shipped in the installer.

## Build

The build script expects BepInEx 5.4.23.6 x64 next to the game DLLs.

```powershell
# one-time: unpack BepInEx under probe\vendor\bepinex
.\probe\build.ps1 -Install
```

`-Install` copies BepInEx and the plugin into `D:\Games\SunlessSkies_t` and
nothing else. It never launches the game.

## Run

1. Launch the **patched** test copy (`D:\Games\SunlessSkies_t`), not the live
   game.
2. Play normally (or visit the areas you care about).
3. Logs appear in `D:\Games\SunlessSkies_t\BepInEx\probe\session-*.jsonl`.
4. Import them:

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
python tools/coverage.py close --hash <hash> --build <build> --note "fixed in 0.6.0"
```

Whitelisted items leave the queue but stay in `found.jsonl`.
