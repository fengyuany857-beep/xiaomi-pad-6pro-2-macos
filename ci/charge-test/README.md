# Liuqin 0.2.0 upstream 0.5.26 candidate build

This file is copied into the Codemagic provenance bundle by the three manual
`charge-test-* -20` workflows. It is a build record for the isolated candidate
line and does not change the formal 19 or formal 20 branches.

## Candidate source

- Candidate branch: `p9/liuqin-0.1.20-upstream-p8`
- Candidate package version: `0.2.0`
- Candidate pack path: `pack/0.2.0`
- Upstream project: `fangjiejiee/xiaomi-pad-6pro-2-macos`
- Upstream tag commit: `521019d6c244082653b61a24c4ecaab3224fbc78`
- Upstream tag tree: `61e5512764f9128331000e5675ed236f1a754c24`
- Candidate commit and tree are recorded and checked by Codemagic at build time.

## Manual workflows

- `charge-test-macos-20`
- `charge-test-linux-20`
- `charge-test-package-20`

The 19 workflows remain separate and are not part of this candidate line.

## Scope and evidence boundary

This line starts from upstream 0.5.26 and carries selected function-level
slices together with the 0.2.0 manual build configuration. The candidate
history records the following selected changes:

- gated GPU ring-depth policy and its host check (`3415f78`)
- battery stale-state and sample-epoch gate plus the stale-state ABI callsite
  (`f0527f2`, `19a0b32`)
- Metal pipeline and screen-path ABI adaptations, with the required Metal/Mesa
  header build mirroring (`60c14e4`, `719ace5`, `1195d31`, `ac67bcd`)
- candidate-ABI UBWC, provenance and preflight gates (`767ae0e`, `5681ed8`,
  `96e7c1d`, `8b0cca1`)

These are selective ported slices. The formal 20 GPU ring-depth, battery
stale-state, P0 and feature-gate assets, local touch diagnostics, and Wi-Fi log
archive were not copied wholesale into this upstream candidate. Their
function-level equivalence and runtime behavior remain subject to separate
comparison and validation.

Build logs, provenance, artifact hashes, signing output and installer output
must be retained with the Codemagic build record. Darwin/Xcode, installation,
four-state power behavior, physical refresh rate, 144 Hz touch fallback,
touch-to-photon, Wi-Fi sleep/wake, and long-duration thermal behavior remain
unverified until evidence is collected on the target hardware.
