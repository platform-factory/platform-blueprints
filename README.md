# platform-blueprints

To run a service on the platform, write two short files per environment. The `workload` chart in this repository turns them into Kubernetes YAML. A chart is a versioned template that [Helm](https://helm.sh) fills in with your settings. Services share the chart, so a fix made here reaches each service when its team moves to the new version.

The chart runs one container in one of four ways:

| `type` | Use it for | What it creates |
|---|---|---|
| `http` | A service that answers web requests | Deployment and an internal Service |
| `worker` | A process that keeps running and takes no requests | Deployment |
| `job` | Work that runs once | Job |
| `cronjob` | Work that runs on a schedule | CronJob |

## Run a service

A service has one or more workloads: the parts of it that run on their own, such as a web server and a worker. Each workload has a folder per environment in the service's repository, such as `k8s/dev/status-api/`. Put both files there. `k8s/staging/` and `k8s/prod/` look the same, with their own settings.

`Chart.yaml` says which chart version this environment uses. Pick one from the [releases](https://github.com/platform-factory/platform-blueprints/releases). `1.1.0` here is an example.

```yaml
apiVersion: v2
name: status-api
version: 0.0.0 # Helm requires this line. Nothing reads it.
dependencies:
  - name: workload
    version: 1.1.0
    repository: https://github.com/platform-factory/platform-blueprints/releases/download/workload-1.1.0
```

`values.yaml` holds every setting the service runs with. There is one complete file per type in [examples](examples/).

```yaml
workload:
  name: status-api
  type: http
  image:
    repository: us-central1-docker.pkg.dev/example-mgmt/workloads/status-api
    tag: a1b2c3d4e5f6-20260101T090000Z
  replicas: 1
  resources:
    requests: {cpu: 50m, memory: 96Mi}
    limits: {cpu: 250m, memory: 256Mi}
  env:
    LOG_LEVEL: info
```

See the result before you open a pull request. The namespace is your team's domain. Add `k8s/*/*/charts/` and `k8s/*/*/Chart.lock` to `.gitignore`, because the first command creates them.

```sh
helm dependency update k8s/dev/status-api &&
  helm template status-api k8s/dev/status-api --namespace orders
```

In the cluster, Argo CD (the tool that keeps a cluster matching Git) does the same when it finds a `Chart.yaml`. Remove any `kustomization.yaml` from the folder, because Argo CD would use that instead.

### Run several workloads from one image

All workloads of a service share its image, and each one can start a different program in it. Give a workload the name `<service>--<workload>` and say what it runs. This is the worker of a service called `checkout`, in `k8s/dev/worker/values.yaml`:

```yaml
workload:
  name: checkout--worker
  type: worker
  image:
    repository: us-central1-docker.pkg.dev/example-mgmt/workloads/checkout
    tag: a1b2c3d4e5f6-20260101T090000Z
  command: ["python", "worker.py"]
  replicas: 1
  resources:
    requests: {cpu: 50m, memory: 96Mi}
    limits: {cpu: 250m, memory: 256Mi}
```

A workload with the same name as its service keeps the plain name, as `status-api` does above.

## Settings

The chart has no defaults. It refuses a missing or unknown setting, so `values.yaml` alone shows what runs. **Keep every setting under `workload:`.** Helm ignores anything outside it and does not warn you. The exact rules are in [values.schema.json](charts/workload/values.schema.json).

| Setting | Needed for | Value |
|---|---|---|
| `name` | all | The service's name, or `<service>--<workload>` when the two names differ. At most 51 characters |
| `type` | all | `http`, `worker`, `job` or `cronjob` |
| `image.repository` | all | Image path without a tag. The last part must be the service's name |
| `image.tag` | one of these two | A release tag, or `unpublished` before the first release. The chart then creates nothing |
| `image.digest` | one of these two | `sha256:` and 64 characters. Names one exact image |
| `replicas` | `http`, `worker` | How many copies run |
| `schedule` | `cronjob` | Five fields, each a number, `*` or `*/N`. The time is UTC on GKE |
| `backoffLimit` | `job`, `cronjob` | Retries after a failure, 0 to 3 |
| `activeDeadlineSeconds` | `job`, `cronjob` | Stop after this many seconds, retries included. At most 3600 |
| `resources` | all | `requests` and `limits`, each with `cpu` (`250m`) and `memory` (`256Mi`) |
| `healthPath` | optional, `http` only | Where the service answers when it is ready. `/healthz` if you leave it out |
| `disk` | optional, `http` and `worker` | `true` mounts the workload's own disk at `/data`. See [Keep data on a disk](#keep-data-on-a-disk) |
| `command` | optional | What to run instead of the image's own command, one word per item |
| `env` | optional | Plain settings, as text. Quote numbers: `"3"`. Never put a password or key here |

### Keep data on a disk

`disk: true` mounts a disk at `/data` that belongs to this workload alone. The chart does not make the disk. The platform first has to allow it for the service and create it, as described in [platform-config](https://github.com/platform-factory/platform-config/tree/main/fleet#disks-and-buckets). Until then the pod waits.

A disk has one writer, so the workload runs as one copy. In every release the old copy stops before the new one starts, and the service does not answer for a short time.

## What the chart decides for you

- The container runs without root, with a read-only file system and no extra privileges.
- It runs as the service account with the workload's name and gets no Kubernetes token.
- An `http` service listens on port 8080 and answers `/healthz`, or its `healthPath`, when it is ready.
- An `http` service without a disk keeps answering for 60 seconds before it stops, while the load balancer moves visitors away. It must finish within 90 seconds in total.
- A scheduled run does not start while the previous one is still going.

The cluster has its own rules, and this chart cannot loosen them. A service needs a file in [platform-apps](https://github.com/platform-factory/platform-apps). [platform-config](https://github.com/platform-factory/platform-config) limits its image, network and total resources. An `http` or `worker` service names its release with a `tag`. A `job` or `cronjob` names one exact image with a `digest`. The image must have the same name as the service. The `type` must match the workload's `profile` in platform-apps.

## What it cannot do yet

- Create a disk, a database, a bucket or a queue.
- Mount a password, key or certificate.
- Give a service a public address. Request one in [edge-config](https://github.com/platform-factory/edge-config).
- Change the container of a `job` that already exists. Kubernetes refuses that, so the old Job has to be deleted first.

## Move to a newer chart version

The service's team decides when. In `k8s/dev/<workload>/Chart.yaml`, change the version on both lines, `version` and `repository`. Run the [two commands](#run-a-service) again to see the result, open a pull request and check dev. Then do the same for staging, and then production.

## Publish a chart version

Change the chart and raise `version` in [Chart.yaml](charts/workload/Chart.yaml) in the same pull request. After the merge, the [publish workflow](.github/workflows/publish.yml) runs the tests again and creates the GitHub release `workload-VERSION` with the chart in it.

A published version must never change, because services may be running on it. Two things protect it. The `chart` check refuses a chart that differs from the published one with the same version. GitHub's immutable releases setting locks a release's files and tag once it is published. That setting has to be on in this repository. The publish workflow fails if a new release is not locked.

## Use your own copy

In a fork, turn on immutable releases before the first merge, and use your own repository in the `repository` line. This works only while the repository is public. In a private organization, Helm cannot download release files this way. Publish the chart to your own chart registry instead and change the `repository` line to it.
