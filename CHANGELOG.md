# Changelog

## v0.5.1 — 2026-12-06

### Changed

- Release policy now requires a **patch** bump before push (`0.5.0` → `0.5.1`)
  instead of a minor bump.

## v0.5.0 — 2026-12-06

### Changed

- Finished the `Driver` → `Машиніст` rename: 177 whole-word replacements across
  `events` (147) and `qualities` (30), including dative/instrumental forms.
- `merge_to_main` is now **allow**; `push` still requires a **minor** version
  bump (`release.bump_before_push`).
- `harness release --push` refuses a patch-only bump relative to the latest tag.

## v0.4.0 — 2026-12-06

### Added

- Repository harness (`tools/harness/`): task packets, append-only ledger,
  policy, context digest, `doctor`, `pause`/`resume`, gates and release.
- `AGENTS.md`, `docs/harness/README.md` and `docs/harness/policies.md`.
- `opencode.json` guardrails and a `harness` worker agent profile.
- Unit tests (`tests/`) and a harness self-check step in CI.

### Changed

- `README.md` documents the harness and its commands.

### Release policy

- Version lives in `docs/harness/policy.json` (`0.4.0`).
- Commit, local tag and push are allowed; force-push is denied.
- Release gate runs `compile`, `validate_jsonl`, tests, `verify`, `qa`,
  `apply --dry-run`, runtime findings and a clean-tree check.

## v0.3.8 — 2026-12-05

### Added

- Zone arrival messages (`NodeZone.MessageReplacement`): 715 scene rows /
  668 unique strings.
- Chart data (`SceneData`): 1 491 labels, descriptions and entrance messages;
  `tools/scenedata.py` parses and patches them with post-write validation.
- `The Fastidious Inspector` → `Прискіплива Інспекторка` across the corpus.

### Fixed

- `Dementine Reach` corruption in scenes and chart data.
