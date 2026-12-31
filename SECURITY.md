# Security policy

## Reporting a problem

Please do not open a public issue with exploit details. Use
GitHub's private vulnerability reporting for this repository if it
is available (Security tab), with a minimal reproduction against
your own checkout.

This linter reads files from the repository it checks and never
fetches URLs, uploads anything, or needs a token. A crafted
repository that makes it crash, hang, read outside the checkout, or
print a misleading clean report counts as a security problem.

## Supported versions

Only the latest release is supported. The package is early
(0.1.0, alpha), so fixes land in a new release and the `v1` Action
tag moves to it; pin a full commit SHA if you need a fixed build.

## Running it on other people's code

Run it with read-only permissions, as in
[examples/consumer-workflow.yml](examples/consumer-workflow.yml).
The score is a guide for spotting drift, not a safety or quality
grade, and disabled checks are named in the report.
