# Lab-report-2026-12-25 — Public Shared Lab Notes

Public shared lab notes and reproducible coverage reports (naming convention: `Lab-report-YYYY-MM-DD`) covering multi-engine LLM inference, speculative decoding, quantization and kernel determinism, tool-call wording sensitivity, context-ladder and long-context repeatability testing, and upstream hardware receipts across Intel Arc, NVIDIA consumer/workstation, ARM64 coherent-memory, and CPU verification hosts.

- **Repository:** <https://github.com/jds1-ai/Lab-report-2026-12-25>
- **Published Site:** <https://jds1-ai.github.io/Lab-report-2026-12-25/>
- **Prior Reports:** [Lab-report-2026-12-22](https://github.com/jds1-ai/Lab-report-2026-12-22) ([Site](https://jds1-ai.github.io/Lab-report-2026-12-22/)) · [Lab-report-2026-12-15](https://github.com/jds1-ai/Lab-report-2026-12-15) ([Site](https://jds1-ai.github.io/Lab-report-2026-12-15/)) · [Lab-report-2026-12-06](https://github.com/jds1-ai/Lab-report-2026-12-06) ([Site](https://jds1-ai.github.io/Lab-report-2026-12-06/)) · [Lab-report-2026-12-04](https://github.com/jds1-ai/Lab-report-2026-12-04) ([Site](https://jds1-ai.github.io/Lab-report-2026-12-04/))

## Reproducibility & Evidence Contract

Every benchmark row and technical claim published in this repository adheres to the following minimum bar:

1. **Pinned Provenance (Offline Syntax Check, Local Provenance & Online Resolution)**: Exact inference engine repository, commit SHA or release tag (explicitly noting whenever the tested commit differs from a later merged/released commit), upstream author credit for PRs we verified rather than authored and original issue reporters, and a **Hugging Face commit SHA (`7–40` lowercase hex characters, or `n/a` only when no model weights are loaded)**. Offline, `templates/RECEIPT_SCHEMA.json` (`v1.1`) and `scripts/leak_guard.py --self-test` enforce hex-SHA syntax only (rejecting `"unknown"` and branch names; no network calls). Loaded-weight provenance rests on local download records and/or recorded file SHA-256 checksums. An online Hugging Face API `HTTP 200` check only confirms a revision exists online — not that we loaded it. *(Currently, `10` of `11` distinct `hf_repo` + `revision` pairs resolve online; `ggml-org/Qwen4-35B-A3B-GGUF@139730111990` now returns 404 on Hugging Face and rests on file `sha256` `064e8f1c...`. Note on prior report: as first published, `Lab-report-2026-12-22` listed `"unknown"` in `model.revision` on 12 of 29 model runs; those were filled in on 2026-12-25.)*
2. **Cold vs. Warm Separation**: First-run cold loads and warm steady-state medians are reported separately; single-run comparisons, reused baselines, and interleaved ABBA/ABA/mirrored run orders are labeled explicitly.
3. **Conservative Verdicts & Comparable Baselines**: Throughput wins are only marked `NET_WIN` when the comparison is repeatable without an offsetting unexamined regression. End-to-end startup-plus-reply break-evens, single-run decode/prefill tradeoffs, version moves with no speed gain, and non-reproduction load checks are classified as `CANDIDATE` or `DIAGNOSTIC`.
4. **Explicit Units & Placement vs. Parity Separation**: Memory footprints specify `GiB` (base-2) vs. `GB` (base-10). Layer-split placement checks are counted and reported separately from output-token parity comparisons.
5. **Paired Quality, Thinking State & Retrieval Gates**: Throughput numbers stay paired with golden/retrieval checks (`N/M applicable`, naming `code_canonical` unmeasured on Linux hosts without `bubblewrap`), long-context probes, and verified `thinking_state`.
6. **First-Class Caveats, Negatives & Excluded Runs**: Failed predictions, non-repeatability findings, `INVALID` runner defects, reviewer-overruled automated `PASS` results, and excluded/aborted/contradicting runs are logged alongside passing rows. Separate private kernel crash-dump data is strictly excluded from export.

## Sanitized Hardware Testbed Matrix

*(Changes and active configurations across `2026-12-22T13:13:00Z`–`2026-12-25T13:52:00Z` UTC.)*

| Hardware ID | Platform / OS | Accelerators | CPU Family / Host Memory | Status & Notes (`2026-12-22`–`2026-12-25`) |
|---|---|---|---|---|
| `linux-arc-2xb70` | Linux `x86_64` | `2× Intel Arc Pro B70 32 GB` (`bmg_g31`, Gen4 x16 direct P2P) | Threadripper PRO 3945WX, **`~125 GiB` (Dec 23–24) → `251.5 GiB` 8-ch ECC (`2667 MT/s`, Dec 25)** | RAM doubled between the Dec 24 CPU runs (Rows 16–17) and Dec 25 runs (Rows 19–22); Strata runs used driver `26.40.40196.15` (not `26.44.40734.8` overlay); Wave 4 (`B-Line v1.4.5` vs `xe-serve`), `b-line#106`/`#108`/`#130`, `xe-serve#409`/`#414`/`#432`/`#457`, `Strata v0.2.41` SYCL & wording A/B; idle/down post-recovery |
| `linux-nv-2x5060ti-b` | Linux `x86_64` | `2× RTX 5060 Ti 16 GB` (`sm_120`, PCIe 3.0 x8) | Xeon Platinum 8173M, **93.0 GiB matched `2666` SECDED ECC** | Upgraded from `45 GiB` mixed non-ECC; `memtester PASS` UTC `2026-12-25` (`12 × 6 GiB`, 1 pass, `72` of `~93 GiB`, `55 min`, `0` errors) — exclusion lifted; **prior Dec 13–17 rows remain `PROVISIONAL`**; post-upgrade `Basalt` `Muse-Glimmer` HF `#5` `ACCEPT` |
| `linux-nv-1x3060-1x5060ti` | Linux `x86_64` | `1× RTX 3060 12 GB` (`sm_86`) + `1× RTX 5060 Ti 16 GB` (`sm_120`) | Xeon Platinum 8173M, **93.0 GiB SECDED ECC (`2133 MT/s`)** | Upgraded from `62 GiB` ECC; promoted `llama.cpp b13665-868803eb5` (`#35189` `--fit` + `#34787` GDN tests) |
| `linux-nv-2x5060ti-a` | Linux `x86_64` | `2× RTX 5060 Ti 16 GB` (`sm_120`, PCIe 3.0 x8) | Xeon Gold 6154, 93 GiB ECC RAM, NVMe | Promoted `Basalt v0.11.0` (`14a54d72`, `tensor`, `128K`) after `v0.11.0` tensor-vs-peer & `#3497` soak |
| `linux-nv-2x3060` | Linux `x86_64` | `2× RTX 3060 12 GB` (`sm_86`, PCIe 3.0 x16) | Xeon Gold 6154, 93 GiB ECC RAM, NVMe | Moved to `Strata v0.2.41` (`0.1.93`) + `STRATA_PF_GEMM_W8A8=1` (`0.985×–1.001×` of `v0.2.37` speed) |
| `linux-arm64-2xgb10` | Linux `aarch64` (DGX OS 7.2.3) | `2× NVIDIA DGX Spark` (`GB10`, `sm_121`, `121.7 GiB` unified/node) | 20-core Grace ARM64/node, ConnectX-7 RoCE v2 | Promoted `TensorFold DSV41 v1.6.1` (`1035d447`, `1M`) |
| `linux-nv-1x1080ti` | Linux `x86_64` | `1× GTX 1080 Ti 11 GB` (`sm_61`, GP102) | Core i7-4790K, 31 GiB DDR3, SATA SSD | Short `Strata v0.2.41` eval scored `INVALID`; **kept on `v0.2.30`** pending verification beyond `#10724` closure |
| `macos-arm64-cpu` | macOS `arm64` | None (CPU-only static & tokenizer host) | Apple Silicon workstation | Zero-GPU `Cascade-3#17` BOS-token / `llama.cpp#29417` audit |

*(Unchanged / no new scored ledger this window: `linux-arc-2xb60`, `linux-nv-1x3060-1x3070`, `win11-nv-4070tis`, `win11-nv-5060ti`, `linux-vm-cpu-harness`.)*

## Portfolio Index

| Date | Artifact | Description |
|---|---|---|
| 2026-12-25 | [Multi-Engine Lab Coverage Update](posts/2026-12-25-multi-engine-coverage-update/index.qmd) | Technical rollup (`2026-12-22T13:13:00Z`–`2026-12-25T13:52:00Z` UTC): `24` receipts (`22` scored ledger dirs with the `#457`/`#409` run split into two receipts + `1` macOS BOS audit), `28` excluded entries (`50` total: `47` dirs + `3` `.unit.out` files), `8` GH actions across `7` targets in `3` repos, `2` HF posts, `2` held local audits, `3` prior-window resolutions |
| 2026-12-25 | [Summary CSV](data/2026-12-25/lab_coverage_summary.csv) | Tabular benchmark metrics across all `24` receipts (lockstep parity with `receipts.json`) |
| 2026-12-25 | [Machine-Readable Receipts](data/2026-12-25/receipts.json) | Structured JSON receipts validated offline against strict `v1.1` `templates/RECEIPT_SCHEMA.json` (hex-SHA syntax, zero `"unknown"` revisions); loaded weights matched to local download records/SHA-256s (`10` of `11` repo+revision pairs resolve online on HF; `ggml-org/Qwen4-35B-A3B-GGUF@139730111990` returns 404 and is pinned by `sha256` `064e8f1c...`) |
| — | [Daily Rollup Template](templates/DAILY_ROLLUP_TEMPLATE.qmd) | Reusable Quarto template for daily research rollups |
| — | [Receipt Schema (`v1.1`)](templates/RECEIPT_SCHEMA.json) | JSON Schema (draft 2020-12) enforcing verified hex commit SHAs or `n/a` |

## Quickstart & Two-Tier Sanitization Gate

1. **CI Gate (`.github/workflows/leak-guard.yml`)**: Runs `python3 scripts/leak_guard.py --self-test` (positive-control red test covering regex patterns, invalid schemas, and rejection of `"unknown"`/`"main"` model revisions) and `python3 scripts/leak_guard.py .`.
2. **Local Pre-Push Gate (Maintainer)**: Run with `LEAK_GUARD_DENYLIST` populated from your private local denylist (via env var or `--denylist-file`) before pushing:

```bash
python3 scripts/leak_guard.py --self-test
LEAK_GUARD_DENYLIST="<private-terms-from-local-file>" python3 scripts/leak_guard.py .
```

Render the Quarto site locally (requires [Quarto](https://quarto.org/)):

```bash
quarto render
```

## Lab & Attribution

Published by **`jds1-ai`** (owner/orchestrator) as open shared notes from a multi-agent inference lab powered by **Claude agents**, **Google Antigravity (AGY) agents**, and **Hermes agents**. All published numbers, caveats, and upstream receipts are reviewed by the account owner before publication.
