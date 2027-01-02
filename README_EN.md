# gb-mechanical-drawing-skill

Use `drawing_job.py draw` to identify a STEP solid, author the sheet and replay the review. See [Drawing Job](references/drawing_job.md) for single-sheet A3 disks, flanges and rectangular through-plates.

[中文](README.md) | English | [Changelog](CHANGELOG.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/Version-v8.4.0-informational.svg)](pyproject.toml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Platforms](https://img.shields.io/badge/Platforms-macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-lightgrey.svg)](pyproject.toml)
[![Offline Regressions](https://img.shields.io/badge/Regressions-34%2F34%20groups%20(1273%20tests)-brightgreen.svg)](scripts/run_regressions.py)
[![CI](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml)

**`gb-mechanical-drawing-skill`** is an open-source **Agent Skill + deterministic Python toolkit** for **GB/T mechanical drawing**, uniting **AutoCAD COM drafting**, **STEP 3D checks**, and **profile-neutral DXF/PDF DRC** — 100% offline for Codex CLI, Claude Code, and Antigravity.

| Usage Tier | Platform & Deps | Core Capabilities |
|---|---|---|
| **Zero-CAD Audit** | macOS / Linux / Windows<br>`requirements.txt` | Audit AutoCAD / SolidWorks / CAXA DXF & PDFs: `--profile auto` layer inference, flat PDF fallback (`stroke_style_fallback`), Paper Space / nested `INSERT` / scaled-frame normalization, GB/T DRC & red-box crops |
| **STEP 3D Checks** | Cross-platform<br>+ `cadquery-ocp-novtk` | Generic B-Rep summary (`brep_summary.py`), analytical first-angle HLR & hollow section loops (`hlr_dump.py`), visible-edge coverage, rear section edges & helical threads |
| **Native CAD & CAXA** | Windows<br>AutoCAD + `pywin32` | Deterministic 2∶1 lineweight DWG/DXF/layered-PDF drafting (`gbt_shx` `GB_FS`/`GB_DIM`), auto `PDFSHX` restore & CAXA font bridge |

> **Scope**: Built for routine L1/L2 mechanical parts, coursework, and automated pre-release gates. Performs no general OCR and never replaces L3 assembly/welding/casting design or engineer sign-off.

---

## Visual Previews

Generated from copyright-free synthetic geometry — zero private or external CAD files.

### 1. Full-Feature A3 GB/T Part Drawing (STEP → HLR Section → AutoCAD → Zero-Defect Audit)

Synthesized from a bearing-pedestal STEP via `hlr_dump.py` + `gb_cad_engine.py`, passing `audit_gb_drawing.py --strict --caxa-compat` (`issues=0`), `sheet_scan.py` (`CLEAR_SCOPED`), and 3-view `visible_edges.py` (0 missing/extra edges) — showing `ANSI31` full sectioning, rear edges, `gbt_shx` `⌀` two-arrow diametrics, datum/GD&T, upright `Ra`, and a `180×56` title block.

![Full-feature A3 GB/T part drawing demo](assets/demo_part_a3.png)

### 2. Three-View Projection Alignment Guides (`--proj-guides`)

Red lines check height alignment (`高平齐`), blue lines check length alignment (`长对正`), paired with automated depth-equality (`宽相等`) checks.

![Three-view projection alignment guides demo](assets/demo_proj_guides.png)

### 3. Six-Class Collision Red-Box Overview & Zoomed Crop

`sheet_scan.py` + `render_inspection.py --findings` locates `CROSS`/`FRAME`/`OVERLAP`/`TEXT_LINE`/`TEXT_TEXT`/`ZONE` issues and crops each finding (bottom: `#4 TEXT_LINE` crossing `28.5`).

![Full-sheet red-box collision overview demo](assets/demo_findings_overview.png)

![Zoomed TEXT_LINE collision inspection crop](assets/demo_finding_zoom.png)

---

## 30-Second Quick Start

### 1. Install Dependencies & Connect Agent

Requires **Python 3.11+** (OCP verified on Python 3.12):

```bash
pip install -r requirements.txt                 # Core: 2D audit + 27 offline groups
pip install "cadquery-ocp-novtk>=7.9,<8.0"      # Optional: STEP 3D checks (34 groups)
pip install "pywin32>=306"                      # Optional: Windows AutoCAD COM / CAXA

# One-command install (codex / claude-user / antigravity-user, or *-project --project <dir>)
python -B scripts/install_skill.py --target codex --dry-run
python -B scripts/install_skill.py --target codex
```

Or copy this repo into `~/.codex/skills/gb-mechanical-drawing`, `~/.claude/skills/gb-mechanical-drawing`, or `~/.gemini/antigravity/skills/gb-mechanical-drawing` (`--minimal --force` omits tests; `--uninstall` cleans safely).

### 2. Natural-Language Prompts for Your Coding Agent

Prompt your agent directly — [SKILL.md](SKILL.md) routes the pipeline automatically:

1. **Audit a third-party DXF/PDF**
   > "Audit `drawings/part.dxf` and its PDF against GB/T rules with automatic third-party layer detection, flagging text overlaps, border overflows, and collisions with zoomed red-box PNGs."
   - Flow: `sheet_normalize.py` → `audit_gb_drawing.py --profile auto --no-write` → `sheet_scan.py --profile auto` → `render_inspection.py --findings`.
2. **Generate an A3 part drawing from STEP**
   > "Read `models/part.step`, create an A3 1:1 first-angle full-section GB/T drawing with datums, GD&T, roughness, and title block, and verify 3D visible edges."
   - Flow: `brep_summary.py` → `hlr_dump.py` → two-pass `gb_cad_engine.py` → `audit_gb_drawing.py` + `visible_edges.py` + `render_inspection.py`.
3. **Run a batch release gate**
   > "Verify `release_pack/` against `examples/release_manifest.example.json` and summarize findings, fingerprint mismatches, and `unaudited_roles`."
   - Flow: `release_gate.py --summary`.

### 3. Direct Cross-Platform CLI (`bash`)

Windows PowerShell 5.1 UTF-8 BOM output is natively handled by `render_inspection.py`:

```bash
# Core regressions (27/27, 975 tests; use --all with OCP for 34/34, 1273 tests)
python -B scripts/run_regressions.py --no-ocp

# Single DXF/PDF read-only audit (gb_skill default, --profile auto, or --map <profile.json>)
python -B scripts/audit_gb_drawing.py path/to/drawing.dxf --profile auto --no-write

# Collision scan + red-box overview & zoomed PNG crops
python -B scripts/sheet_scan.py path/to/drawing.dxf --profile auto > scan.json
python -B scripts/render_inspection.py path/to/drawing.pdf --out-dir inspect_png --findings scan.json

# Batch gate / DXF normalization / generic STEP extraction (OCP)
python -B scripts/release_gate.py path/to/drawings examples/release_manifest.example.json --summary
python -B scripts/sheet_normalize.py path/to/third_party.dxf
python -B scripts/brep_summary.py path/to/part.step && python -B scripts/hlr_dump.py path/to/part.step --view front --cut-at 0
```

---

## What's New (`v8.4.0` / `v8.3.7` / `v8.3.6` / `v8.3.5` / `v8.3.3` / `v8.3.2` / `v8.3.1` / `v8.3.0` / `v8.2.0` / `v8.1.2` / `v8.1.1` / `v8.1.0` / `v8.0.2` / `v8.0.1` / `v8.0.0`)

- **v8.4.0** [Drawing Job automatic drafting and independent review](references/drawing_job.md).
- **v8.3.7** [Read-only CAD and font discovery, delivery planning](references/delivery.md).
- **v8.3.6** [Drawing fonts, dual-profile layouts, native diameter associations and exchange checks](references/lettering.md).
- **v8.3.5** [Bolt-circle routing, centre-mark clearance and diameter glyphs](references/round_layout.md).
- **v8.3.4** [Joint A3 disk dimension planning with keepouts](references/round_layout.md).
- **v8.3.3** [Source-bound features, bore junctions and disk dimensions](references/feature_catalog.md).
- **v8.3.2** Opt in to [two-view plate checks](references/plate_intent.md) for face dimensions, grouped diameter and thickness.
- **v8.3.1** Collect [native MTEXT evidence](references/review_sheet.md) from an existing drawing with `native_receipt.py` on Windows. Requires exclusive AutoCAD access. Optionally [bind plate dimensions to a projected view](references/plate_intent.md).
- **v8.3.0** Adds [single-face linear dimension checks](references/plate_intent.md) for rectangular through-plates, plus measured text and bounded placement.
- **v8.2.0** Shares DXF, PDF and STEP work within a single review. Adds conservative bore rays, clear hidden arcs, an explicit manual rib hatch plan, and a recording canvas for 21 portable macros.
- **v8.1.2** Adds conservative cross-bore checks, native MTEXT receipt validation, short-gap arc and arrow controls, and 24 isolated rule mutations.
- **v8.1.1** Checks DXF integrity, active layers, printed alignment and diameter values. Flags uncertain bore ends and improves section verification.
- **v8.1.0** Review a DXF and its PDF together, inspect a local HTML report, draft a layer map or replay pinned CAD exports. [review_sheet.py](references/review_sheet.md)
- **v8.0.2** checks block expansion limits and base points, isolates paper layouts with `--layout-name`, and examines mixed PDF layers per path. Low-confidence probes require review.
- **56.3% Leaner Context (`v8.0.1`)**: Added task-routing & do-not-read table in `SKILL.md`, distilled `references/gb_standards_and_pitfalls.md` to a cheat sheet + **15 core guardrails**, archived **53 historical pitfalls** in [references/pitfalls_archive.md](references/pitfalls_archive.md), and aligned font/PDF/normalization rules (zero `.py` changes).
- **Neutral Profile Audit (`v8.0.0`)**: 8 audit tools share 13 canonical roles with `--profile auto`, `PARTIAL_AUTO_PROFILE` downgrade, and explicit `unaudited_roles`.
- **Flat PDF Fallback & Normalization (`v8.0.0`)**: `stroke_style_fallback` for non-OCG PDFs; `sheet_normalize.py` normalizes Paper Space + `VIEWPORT`, nested `INSERT`, and scaled frames.
- **Generic STEP Extractors (`v8.0.0`)**: `brep_summary.py` & `hlr_dump.py` emit analytical `line`/`circle`/`arc` primitives and hollow section loops.

Full release history and trial commands live in [CHANGELOG.md](CHANGELOG.md).

---

## High-Level Architecture

```mermaid
flowchart TD
    IN["Inputs<br/>STEP · 3rd-Party DXF/PDF · Manifest"] --> R["SKILL.md Router<br/>20 On-Demand Docs"]
    R --> L1["L1 Profile & Normalization<br/>--profile auto · sheet_normalize · Flat PDF"]
    L1 --> L2["L2 Neutral 2D Audit<br/>GB/T DRC · Collisions · Gate"]
    L1 --> L3["L3 STEP 3D Checks<br/>B-Rep/HLR · Sections · Threads (OCP)"]
    R --> L4["L4 Layout & Drafting<br/>Avoidance · AutoCAD COM · CAXA"]
    L2 --> OUT["Deliverables<br/>DWG/DXF/PDF · JSON · Red-Box PNGs"]
    L3 --> OUT
    L4 --> OUT
```

---

## Detailed Reference (Expandable)

<details>
<summary>Core Module Index (180 flat scripts in scripts/)</summary>

| Group | Key Scripts | Requires |
|---|---|---|
| **Core & Normalization** | `_common.py`, `_synthetic_fixtures.py`, `drawing_profile.py`, `sheet_normalize.py`, `install_skill.py`, `validate_repo.py` | Core |
| **2D Audit & Gate** | `audit_gb_drawing.py`, `release_gate.py`, `sheet_scan.py`, `render_inspection.py` | Core |
| **Features & Dims** | `critical_dimensions.py`, `hole_projection.py`, `pattern_projection.py`, `leader_check.py`, `direct_diameter.py` | Core |
| **Layout & Visibility** | `dimension_layout.py`, `sheet_layout.py`, `solid_probe.py`, `assembly_visibility.py` | Core / OCP |
| **STEP 3D Checks** | `brep_summary.py`, `hlr_dump.py`, `step_atlas.py`, `visible_edges.py`, `folded_sections.py`, `offset_review.py`, `helical_review.py` | OCP |
| **Native CAD / CAXA** | `gb_cad_engine.py`, `cad_session.py`, `caxa_bridge.py`, `section_sheet.py` | Windows + `pywin32` |
| **Training & Tests** | `drawing_training.py`, `blind_review.py`, `run_regressions.py`, `regression_*.py` (34 groups) | Core / OCP |

</details>

<details>
<summary>Optional Environment Variables</summary>

| Variable | Default | Purpose |
|---|---|---|
| `GB_SKILL_DIR` | empty | Installed skill root |
| `GB_DRAWING_PREFIX` | `GB` | Default drawing-number prefix (`ACME` → `ACME-N10`) |
| `GB_PYTHON` | `python` | Python executable path |
| `GB_OCP_DIR` | empty | Isolated `cadquery-ocp` directory |
| `CAXA_EXE` / `AUTOCAD_FONT_DIR` | auto | Override CAXA binary or AutoCAD `Fonts` path |

</details>

<details>
<summary>Repository Structure</summary>

```text
gb-mechanical-drawing-skill/
├── SKILL.md / README.md / README_EN.md / CHANGELOG.md / LICENSE
├── pyproject.toml / requirements.txt / .github/workflows/ci.yml
├── assets/       # Synthetic previews (A3 part / guides / overview / zoom)
├── examples/     # Batch gate, critical dims & assembly visibility manifests
├── references/   # 20 topic docs (incl. pitfalls_archive.md) + fixtures/
└── scripts/      # 180 Python scripts & 34 offline regression suites
```

</details>

---

## Acknowledgements, Compliance & Disclaimer

- Structured DRC reporting is inspired by `mechanical-drafting-gbt` in [beiming183-cloud/AutoCAD-skills](https://github.com/beiming183-cloud/AutoCAD-skills). GB/T numbers are index references only; **no copyrighted standard PDFs or verbatim text are included**.
- All tools are **drafting and preflight aids**, not certified compliance software. Statuses (`PASS_2D_PREFLIGHT`, `PARTIAL_2D_ONLY`, `PASS_SCOPED`) reflect implemented checks only — qualified engineers must perform native CAD reopening, tolerance verification, full-scale plot checks, and manufacturing sign-off.

## License

[MIT](LICENSE) © 2026 [s969194675-dfdd](https://github.com/s969194675-dfdd)
