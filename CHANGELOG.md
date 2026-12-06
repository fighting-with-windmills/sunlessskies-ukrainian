# Changelog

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
- Commit and local tag are allowed for agents; push asks for approval.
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
