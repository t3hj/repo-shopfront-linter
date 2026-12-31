# Repo Shopfront Linter

[![CI](https://github.com/t3hj/repo-shopfront-linter/actions/workflows/ci.yml/badge.svg)](https://github.com/t3hj/repo-shopfront-linter/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

Your code can be good and still look abandoned. A missing licence, a
README with broken links, no topics, a badge pointing at another
repository, a version claim from two releases ago — visitors read
those signals in seconds and leave.

![Shopfront Linter demo](docs/demo.gif)

Repo Shopfront Linter checks the presentation layer in CI, so it
stays tidy after the launch-week polish fades. Deterministic,
local-first, standard library only: no account, no telemetry,
nothing uploaded. Current release: v0.1.0 (2026).

## Install

```bash
pip install "git+https://github.com/t3hj/repo-shopfront-linter.git"
```

Or clone and run it in place with Python 3.10 or newer.

## Quick start

Run it on the checkout first:

```bash
shopfront-linter .
```

Add the GitHub-side metadata when you have it:

```bash
shopfront-linter . \
  --description "Tidy tables from plain lists for maintainers" \
  --topics "cli,python,tables" \
  --homepage "https://t3hj.github.io/repo-shopfront-linter/" \
  --repo "acme/widget"
```

Description, topics and homepage live in GitHub settings rather than
the checkout, so pass them in. The Action below fills description,
homepage and repo from the repository itself; topics have no such
default, so pass them explicitly or the topics check will warn.
Anything found in `pyproject.toml` or `package.json` is used as a
fallback for description and version.

## Example output

```text
Shopfront score: 73/100 (1 error(s), 2 warning(s), 20 checks)
ERROR [licence.exists] No licence file
      fix: Add a LICENSE file — without one, nobody may reuse the code.
WARN  [metadata.topics] No topics supplied
      fix: Add 3-8 topics so the repo is findable by subject.
```

Every finding names the check, the problem and the fix. The score
starts at 100 and deducts 15 per error, 5 per warning and 1 per
info note. A tidy repository normally scores 99, not 100: the
social-preview-uploaded note is always an info finding, because a
checkout cannot prove the image is uploaded in Settings. Set
`min-score` with that in mind. The score is a guide for spotting
drift, not a quality grade.

## What it checks

| Area | Checks |
|---|---|
| README | Exists, H1 title, not thin, install/usage section, code example, licence mentioned, image alt text |
| Links | Local README links point at files that exist |
| Placeholders | `TODO`, `TBD`, `lorem ipsum`, unfilled template text |
| Licence | File present, standard licence text GitHub can detect, copyright year |
| Metadata | Description length, 3–8 lowercase-hyphen topics, https homepage |
| Badges | CI badge points at this repository, not another one |
| Social preview | `docs/social-preview.png` present at 1280×640 |
| Stale claims | Old years with no current year, version in README vs project version |
| Community | CONTRIBUTING guide, issue templates, CI workflow |

## GitHub Action

```yaml
- uses: actions/checkout@v4
- uses: t3hj/repo-shopfront-linter@v1
  with:
    fail-on: warning
    min-score: "80"
    topics: "cli,python,tables"
```

The report lands in the job summary as a table. `fail-on` takes
`error` (the default), `warning` or `never`.

## Configuration

Drop a `.shopfront.json` in the repository root to disable checks
that do not fit, or to pin the metadata:

```json
{
  "disable": ["community.issue-templates"],
  "metadata": {"topics": ["cli", "python", "tables"]}
}
```

Output formats: `--format text` (default), `json` for tooling, and
`markdown` for pull request comments.

## What it cannot check

GitHub settings are not in the checkout. The linter verifies the
social preview source image exists at the right size, but whether
it is uploaded under Settings → Social preview, and whether the
description and topics you pass match the sidebar, is on you. It
also never fetches URLs: a homepage can be well-formed and dead.
Stale-claim checks are heuristics that flag things worth a look,
not proof a claim is wrong.

## Development

```bash
python -m unittest discover -s tests -v
python -m shopfront_linter . --topics "github-actions,lint,readme,developer-tools,python" --repo "t3hj/repo-shopfront-linter" --homepage "https://github.com/t3hj/repo-shopfront-linter"
```

MIT licensed. Built by Tehj Patel. See [CONTRIBUTING.md](CONTRIBUTING.md)
and the [dogfood report](examples/dogfood.md).
