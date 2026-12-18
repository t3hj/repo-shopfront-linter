# Contributing

Thanks for looking. Small, verified fixes are the easiest to merge.

## Run it

```bash
python -m unittest discover -s tests -v
python -m shopfront_linter . --topics "github-actions,lint,readme,developer-tools,python" --repo "t3hj/repo-shopfront-linter"
```

Python 3.10+, standard library only — please keep it that way so the
Action stays a checkout and a run, with nothing to install.

## Adding a check

- Put it in `shopfront_linter/core.py` with a stable dotted name,
  e.g. `readme.local-links`.
- Every finding needs a fix line a maintainer can act on.
- Heuristics are warnings or info, never errors. Reserve errors for
  things that are plainly broken: no README, no licence, dead local
  links, badges for another repository.
- Add a test that fails without your change.

## Pull requests

Say what you verified and what you did not. If a check would flag
this repository itself, fix the repository in the same pull request
or explain why the finding is wrong.
