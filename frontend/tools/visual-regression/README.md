# Visual-regression harness (3A-650 part E)

A small, dependency-light way to catch unintended visual changes on the
surfaces a reviewer can capture without a running backend. It exists
because the round-2 review (3A-445) found layout defects (the overview
KPI grid collapsing to one card per row) that every automated suite had
missed — the suites assert on source text, not on rendered pixels.

## What it does

- `capture.mjs` serves the production build (`frontend/dist`) locally
  with the exact response headers from `frontend/vercel.json` and
  screenshots the key unauthenticated surfaces:
  - login, Arabic, mobile 390px
  - login, English, mobile 390px
  - login, Arabic, desktop 1440px
- Each run writes PNGs plus a `manifest.json` (timestamp, viewports,
  languages, screenshot sizes and blocked external origins) into
  `runs/<timestamp>/` (or a directory you pass).
- Capture fails if the app root is hidden/empty, the page throws an uncaught
  browser error, the document overflows horizontally, or a screenshot is
  missing/empty. Browser requests are restricted to the local capture server;
  external origins are blocked and recorded.
- `compare.mjs <baseline-dir> <current-dir>` decodes both runs' PNGs
  with a built-in decoder (no extra dependencies) and reports the
  changed-pixel ratio per surface. Defaults: a pixel counts as changed
  when any channel moves by more than 16; a surface fails above 0.1%
  changed pixels. Tune with `--threshold` / `--max-ratio`.

## Running it

```bash
cd frontend
npm run build
npm install --no-save playwright@1.57.0  # tooling only; never a runtime dep
npx playwright install chromium
node tools/visual-regression/capture.mjs
node tools/visual-regression/compare.mjs tools/visual-regression/runs/<old> tools/visual-regression/runs/<new>
```

## Baseline policy

- A baseline is captured from a reviewed release candidate and kept by
  the reviewer; it is **not** committed to the repo, because rendering
  depends on the machine's fonts and Chromium build.
- A `CHANGED` result is a prompt for a human to look at the two PNGs,
  not an automatic failure of the change.
- CI runs the capture smoke after the exact-candidate production build and
  uploads the three PNGs plus manifest as a workflow artifact. CI does not
  compare against a committed pixel baseline: Chromium/font rendering can
  vary, and a baseline must be reviewed on the same machine/build.
- The pixel-diff command remains a reviewer-controlled manual comparison;
  it is not an automatic CI gate.

## Limits (stated honestly)

- Unauthenticated surfaces only. Authenticated workspaces need a local
  full-stack harness (backend + database + identity), which does not
  exist yet — the same limitation recorded by the accessibility audit.
- Font rendering differs across machines; compare runs captured on the
  same machine and Chromium build.
