# platform-blueprints

To run a service on the platform, write two short files per environment. The `workload` chart in this repository turns them into Kubernetes YAML. A chart is a versioned template that [Helm](https://helm.sh) fills in with your settings. Services share the chart, so a fix made here reaches each service when its team moves to the version that has the fix.

The chart runs one container in one of four ways, as listed in the following table:

| `type` | Use it for | What it creates |
|---|---|---|
| `http` | A service that answers web requests | Deployment and an internal Service |
| `worker` | A process that keeps running and takes no requests | Deployment |
| `job` | Work that runs once | Job |
| `cronjob` | Work that runs on a schedule | CronJob |

## Run a service

A service has one or more workloads: the parts of it that run on their own, such as a web server and a worker. Each workload has a folder per environment in the service's repository, such as `k8s/dev/status-api/`. The folders under `k8s/staging/` and `k8s/prod/` look the same, with their own settings.

To run a workload in dev, follow these steps in the service's repository:

1. In the workload's folder, create a `Chart.yaml` file. It says which chart version this environment uses. Pick a version from the [chart releases](https://github.com/platform-factory/platform-blueprints/releases). The following example uses `1.4.0`:

   ```yaml
   apiVersion: v2
   name: status-api
   version: 0.0.0 # Helm requires this line. Nothing reads it.
   dependencies:
     - name: workload
       version: 1.4.0
       repository: https://github.com/platform-factory/platform-blueprints/releases/download/workload-1.4.0
   ```

2. In the same folder, create a `values.yaml` file. It holds every setting that the service runs with. The following example is for an `http` service. For one complete file per type, see the [example values files](examples/).

   ```yaml
   workload:
     name: status-api
     type: http
     image:
       repository: us-central1-docker.pkg.dev/example-mgmt/workloads/status-api
       tag: a1b2c3d4e5f6-20260101T090000Z
       digest: sha256:0000000000000000000000000000000000000000000000000000000000000000
     replicas: 1
     resources:
       requests: {cpu: 50m, memory: 96Mi}
       limits: {cpu: 250m, memory: 256Mi}
     env:
       LOG_LEVEL: info
   ```

3. If the folder has a `kustomization.yaml` file, remove it. Argo CD, the tool that keeps a cluster matching Git, would use that file instead of the chart.
4. Add `k8s/*/*/charts/` and `k8s/*/*/Chart.lock` to the `.gitignore` file, because the first command in the next step creates them.
5. Render the chart and review the result:

   ```bash
   helm dependency update k8s/dev/status-api &&
     helm template status-api k8s/dev/status-api --namespace orders
   ```

   The namespace is your team's domain, which is `orders` in this example.

6. Open a pull request.

In the cluster, Argo CD renders the chart the same way when it finds a `Chart.yaml` file.

### Run several workloads from one image

All workloads of a service share its image, and each one can start a different program in it. Name the workload `SERVICE--WORKLOAD`, where `SERVICE` is the service's name and `WORKLOAD` is the workload's own name. Then set `command` to the program that it runs.

The following example is the worker of a service called `checkout`, in `k8s/dev/worker/values.yaml`:

```yaml
workload:
  name: checkout--worker
  type: worker
  image:
    repository: us-central1-docker.pkg.dev/example-mgmt/workloads/checkout
    tag: a1b2c3d4e5f6-20260101T090000Z
    digest: sha256:0000000000000000000000000000000000000000000000000000000000000000
  command: ["python", "worker.py"]
  replicas: 1
  resources:
    requests: {cpu: 50m, memory: 96Mi}
    limits: {cpu: 250m, memory: 256Mi}
```

A workload with the same name as its service keeps the plain name, as `status-api` does in [Run a service](#run-a-service).

## Settings

The chart has no defaults. It refuses a missing or unknown setting, so `values.yaml` alone shows what runs.

> **Caution:** Keep every setting under `workload:`. Helm ignores anything outside it and doesn't warn you.

The following table describes each setting. For the exact rules, see the [values schema](charts/workload/values.schema.json).

| Setting | Required for | Value |
|---|---|---|
| `name` | All types | The service's name, or `SERVICE--WORKLOAD` when the two names differ. At most 51 characters. |
| `type` | All types | `http`, `worker`, `job`, or `cronjob`. |
| `image.repository` | All types | The image path without a tag. The last part must be the service's name. |
| `image.tag` | `http`, `worker` | A release tag, or `unpublished` before the first release. With `unpublished`, the chart creates nothing. A `job` or `cronjob` can also use `unpublished`. |
| `image.digest` | All types, except with the `unpublished` tag | `sha256:` and 64 characters. Names one exact image. For more information, see [Name the image](#name-the-image). |
| `replicas` | `http`, `worker` | How many copies run. |
| `schedule` | `cronjob` | Five fields, each a number, `*`, or `*/N`. The time is UTC on Google Kubernetes Engine (GKE). |
| `backoffLimit` | `job`, `cronjob` | Retries after a failure, from 0 to 3. |
| `activeDeadlineSeconds` | `job`, `cronjob` | Stop after this many seconds, retries included. At most 3600. |
| `resources` | All types | `requests` and `limits`, each with `cpu`, such as `250m`, and `memory`, such as `256Mi`. |
| `healthPath` | Optional, `http` only | Where the service answers when it's ready. `/healthz` if you leave it out. |
| `disk` | Optional, `http` and `worker` only | `true` mounts the workload's own disk at `/data`. For more information, see [Keep data on a disk](#keep-data-on-a-disk). |
| `secret` | Optional | `true` mounts the workload's own secret at `/var/run/pf-app`. Not together with `disk`. For more information, see [Use a password or key](#use-a-password-or-key). |
| `command` | Optional | What to run instead of the image's own command, one word per item. |
| `env` | Optional | Plain settings, as text. Quote numbers, as in `"3"`. Never put a password or key here. |

### Name the image

From version 1.3.0, an `http` or `worker` service names its release with both `image.tag` and `image.digest`. The publish workflow reports both for every image. The chart writes them as `REPOSITORY:TAG@DIGEST`.

The cluster pulls the image by its digest, so a different image behind the same tag can't start. The tag tells people which release is running. Nothing checks that the tag and the digest name the same image, so copy both from the same workflow run.

A `job` or `cronjob` names its image with `image.digest` alone.

### Keep data on a disk

The `disk: true` setting mounts a disk at `/data` that belongs to this workload alone. The chart doesn't make the disk. The platform first has to allow it for the service and create it, as described in [Disks and buckets](https://github.com/platform-factory/platform-config/tree/main/fleet#disks-and-buckets). Until then, the pod waits.

A disk has one writer, so the workload runs as one copy. In every release, the old copy stops before the new one starts, and the service doesn't answer for a short time.

### Use a password or key

A password is stored with the rest of the workload's settings, in a locked file that only the cluster can open. The `secret: true` setting mounts it:

```text
k8s/dev/status-api/
  Chart.yaml
  values.yaml                      secret: true
  templates/status-api-app.yaml    the locked file
```

The file is named after the workload, with `-app` at the end. To make it, see [Give a service a secret](https://github.com/platform-factory/platform-config/tree/main/fleet/secrets#give-a-service-a-secret). The platform first has to allow a secret for the service.

Each key of the secret is a read-only file, such as `/var/run/pf-app/API_KEY`. It isn't an environment variable, because those end up in logs and crash reports more easily.

When the locked file changes, a web service or worker starts new pods with the new value. The chart refuses to render without the locked file, or with a plain `Secret` in its place.

## Behavior that the chart sets

The chart decides the following behavior for you:

- The container runs without root, with a read-only file system and no extra privileges.
- The container runs as the service account with the workload's name and gets no Kubernetes token.
- An `http` service listens on port 8080 and answers `/healthz`, or its `healthPath`, when it's ready.
- An `http` service without a disk keeps answering for 60 seconds before it stops, while the load balancer moves visitors away. It must finish within 90 seconds in total.
- A scheduled run doesn't start while the previous one is still going.

## Rules that the cluster sets

The cluster has its own rules, and this chart can't loosen them:

- A service needs a file in [`platform-apps`](https://github.com/platform-factory/platform-apps).
- The [`platform-config`](https://github.com/platform-factory/platform-config) repository limits the service's image, network, and total resources.
- An `http` or `worker` service names its release with a `tag` and a `digest`. A `job` or `cronjob` names one exact image with a `digest` alone.
- The image must have the same name as the service.
- The `type` must match the workload's `profile` in `platform-apps`.

## Limitations

The chart can't do the following:

- Create a disk, a database, a bucket, or a queue.
- Put a password or key in an environment variable. For a file, see [Use a password or key](#use-a-password-or-key).
- Give a service a public address. Request one in [`edge-config`](https://github.com/platform-factory/edge-config).
- Change the container of a `job` that already exists. Kubernetes refuses that, so the old Job has to be deleted first.

## Upgrade the chart version

The service's team decides when to upgrade. For each workload, follow these steps:

1. In `k8s/dev/WORKLOAD/Chart.yaml`, where `WORKLOAD` is the workload's folder, change the version in both lines under `dependencies`: `version` and `repository`.
2. Render the chart again to see the result, as described in [Run a service](#run-a-service).
3. Open a pull request.
4. Check dev.
5. Repeat these steps for staging, and then for production.

## Publish a chart version

In the same pull request, change the chart and raise `version` in the [chart's `Chart.yaml` file](charts/workload/Chart.yaml). After the merge, the [publish workflow](.github/workflows/publish.yml) runs the tests again and creates the GitHub release `workload-VERSION`, where `VERSION` is the chart version. The release has the chart in it.

A published version must never change, because services might be running on it. Two things protect it:

- The `chart` check refuses a chart that differs from the published one with the same version.
- GitHub's immutable releases setting locks a release's files and tag after the release is published. That setting has to be on in this repository. The publish workflow fails if a new release isn't locked.

## Use your own copy

In a fork, turn on immutable releases before the first merge, and use your own repository in the `repository` line. This works only while the repository is public.

In a private organization, Helm can't download release files this way. Instead, publish the chart to your own chart registry and change the `repository` line to point to it.
