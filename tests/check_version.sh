#!/usr/bin/env bash
# A published chart version never changes. This compares the chart in this folder
# with the release of the same version, and fails when they differ.
# Needs Helm and curl. Works without credentials on a public repository.
# GitHub allows few anonymous requests, so CI passes GH_TOKEN to raise that limit.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
helm=${HELM:-helm}
# GitHub Actions sets these three.
api=${GITHUB_API_URL:-https://api.github.com}
server=${GITHUB_SERVER_URL:-https://github.com}
repository=${GITHUB_REPOSITORY:-platform-factory/platform-blueprints}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

version=$("$helm" show chart "$root/charts/workload" | sed -n 's/^version: //p')
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "The version in charts/workload/Chart.yaml must look like 1.2.3, not '$version'." >&2
  exit 1
fi
tag="workload-$version"

# Print the HTTP status of an API path. A request that gets no answer stops the script.
status() {
  local token=()
  if [ -n "${GH_TOKEN:-}" ]; then token=(--header "Authorization: Bearer $GH_TOKEN"); fi
  # The odd expansion is for the old bash on macOS, which calls an empty list an error.
  curl --silent --show-error --location --retry 3 --output /dev/null --write-out '%{http_code}' \
    ${token[@]+"${token[@]}"} "$api/repos/$repository$1"
}

release=$(status "/releases/tags/$tag")
if [ "$release" = 404 ]; then
  # GitHub also answers 404 for a repository it will not show. That is not a new version.
  repo=$(status "")
  if [ "$repo" != 200 ]; then
    echo "Cannot read $repository (HTTP $repo), so $tag could not be checked." >&2
    exit 1
  fi
  echo "$tag is a new version. It has not been published yet."
  exit 0
fi
if [ "$release" != 200 ]; then
  echo "GitHub answered HTTP $release for the release $tag, so it could not be checked." >&2
  exit 1
fi

# Compare the files, not the archives. An archive also holds the time it was made.
mkdir "$work/published" "$work/current"
curl --fail --silent --show-error --location --retry 3 --output "$work/published.tgz" \
  "$server/$repository/releases/download/$tag/$tag.tgz"
tar -xzf "$work/published.tgz" -C "$work/published"
"$helm" package "$root/charts/workload" --destination "$work" >/dev/null
tar -xzf "$work/$tag.tgz" -C "$work/current"

if ! diff -r "$work/published" "$work/current"; then
  echo >&2
  echo "The chart changed, but version $version is already published and cannot change." >&2
  echo "Raise the version in charts/workload/Chart.yaml." >&2
  exit 1
fi
echo "The chart is the same as the published $tag."
