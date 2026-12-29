# Working on platform-blueprints

Read [README.md](README.md) and [values.schema.json](charts/workload/values.schema.json). Run `python3 -m unittest discover -s tests -v` and `bash tests/check_version.sh` from the repository root. Set `PLATFORM_CONFIG` to a platform-config checkout, or the cluster rules are not checked. Report any checks that could not run.

For the same settings, keep the output the same unless the change is meant to alter it. Raise the chart version with every change under `charts/`. Never edit, delete or replace a published release. Add a refused example to the tests with every new rule. Propose a pull request, keep credentials out of Git and leave the cluster and cloud accounts untouched.
