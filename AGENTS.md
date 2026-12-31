# Work on platform-blueprints

Before you change anything, read [`README.md`](README.md) and [`values.schema.json`](charts/workload/values.schema.json).

## Run the checks

1. Set `PLATFORM_CONFIG` to a `platform-config` checkout. Without it, the tests don't check the cluster rules.
2. From the repository root, run `python3 -m unittest discover -s tests -v`.
3. From the repository root, run `bash tests/check_version.sh`.
4. Report any checks that couldn't run.

## Rules for changes

- For the same settings, keep the output the same unless the change is meant to alter it.
- Raise the chart version with every change under `charts/`.
- Never edit, delete, or replace a published release.
- With every new rule, add a refused example to the tests.
- Propose a pull request.
- Keep credentials out of Git.
- Leave the cluster and cloud accounts untouched.
