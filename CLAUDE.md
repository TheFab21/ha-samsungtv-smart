# Project conventions

## Versioning

**Bump `custom_components/samsungtv_smart/manifest.json` on every change, without
being asked.** Every PR that touches the integration carries its own version
bump — the maintainer should never have to ask for it.

- Bug fix / logging / docs-only change affecting the integration → patch
  (`8.12.3` → `8.12.4`).
- New feature or user-visible option → minor (`8.12.x` → `8.13.0`).
- Put the bump in the same PR as the change. A separate `chore: bump` commit
  inside that PR is fine.

Releases themselves are published by the maintainer.

## Guidance given to users

Applies to docs, issue replies and answers to the maintainer.

- **UI first.** Give the Home Assistant UI steps whenever they exist. Offer YAML
  only when there is no UI for it, and say so. Check the current Home Assistant
  docs rather than memory: what needed YAML last year may have a UI now.
- **HACS is now the Marketplace.** Since Home Assistant 2026.11 it is built in,
  under Settings → Marketplace. Write "Marketplace", and mention HACS only for
  Home Assistant 2026.10 and older.
