# Dogfood report — 18 December 2026

Run against three of the author's own repositories before release.
Metadata that lives in GitHub settings was passed in where known;
where it was not supplied, the linter says so rather than guessing.

## This repository

```text
Shopfront score: 99/100 (0 error(s), 0 warning(s), 21 checks)
INFO  [social-preview.uploaded] Social preview source found; whether it is uploaded in GitHub Settings cannot be checked from a checkout
```

The one remaining note is the honest limit of a local check: the
1280×640 source image is in `docs/`, uploading it in Settings is a
manual step after the first push.

Earlier in the same session this repository scored 57/100 — thin
README, no licence, no topics, no social preview, no CI. The
linter also caught its own README naming placeholder patterns in a
table, which led to the rule that placeholders quoted as code are
documentation, not leftovers.

## Agent Receipts

```text
Shopfront score: 99/100 (0 error(s), 0 warning(s), 21 checks)
INFO  [social-preview.uploaded] Social preview source found; whether it is uploaded in GitHub Settings cannot be checked from a checkout
```

## Portfolio website

Run without description or topics, because those were not to hand:

```text
Shopfront score: 72/100 (0 error(s), 5 warning(s), 20 checks)
WARN  [readme.install] No install / quick start / usage section found
WARN  [metadata.description] No repository description supplied or found in project files
WARN  [metadata.topics] No topics supplied
WARN  [social-preview.exists] No social preview image in the repo (docs/social-preview.png)
WARN  [community.ci] No GitHub Actions workflow
INFO  [licence.year] Copyright year is 2024; current year is 2026
```

Some of these are website-shaped rather than faults — a portfolio
does not need an install section — which is what `.shopfront.json`
disables are for. The missing social preview and stale copyright
year are real.
