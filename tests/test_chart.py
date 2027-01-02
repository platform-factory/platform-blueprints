"""Render the workload chart the way a service does, and check what comes out.

Needs Helm and PyYAML. Set HELM to use a Helm that is not on the PATH.
"""

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from copy import deepcopy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts" / "workload"
HELM = os.getenv("HELM", "helm")
KINDS = {
    "http": ["apps/v1 Deployment", "v1 Service"],
    "worker": ["apps/v1 Deployment"],
    "job": ["batch/v1 Job"],
    "cronjob": ["batch/v1 CronJob"],
}
DIGEST = "sha256:" + "1" * 64
TAG = "a1b2c3d4e5f6-20260101T090000Z"
REMOVE = object()


def example(kind):
    return yaml.safe_load((ROOT / "examples" / f"{kind}.yaml").read_text())["workload"]


def changed(settings, changes):
    """Copy the settings and apply changes such as {"image.tag": "latest"}."""
    settings = deepcopy(settings)
    for path, value in changes.items():
        *parents, last = path.split(".")
        target = settings
        for key in parents:
            target = target.setdefault(key, {})
        if value is REMOVE:
            del target[last]
        else:
            target[last] = value
    return settings


def locked(name, value="AgB"):
    """What kubeseal writes."""
    def metadata():
        return {"name": name + "-app", "namespace": "orders"}

    return {"apiVersion": "bitnami.com/v1alpha1", "kind": "SealedSecret", "metadata": metadata(), "spec": {"encryptedData": {"KEY": value}, "template": {"metadata": metadata()}}}


def helm_template(settings, files=None):
    """Use the chart as a dependency, because that is how every service uses it."""
    version = yaml.safe_load((CHART / "Chart.yaml").read_text())["version"]
    with tempfile.TemporaryDirectory() as folder:
        parent = {
            "apiVersion": "v2",
            "name": "example",
            "version": "0.0.0",
            "dependencies": [
                {
                    "name": "workload",
                    "version": version,
                    "repository": "https://example.invalid",
                }
            ],
        }
        Path(folder, "Chart.yaml").write_text(json.dumps(parent))
        Path(folder, "charts").mkdir()
        Path(folder, "charts", "workload").symlink_to(CHART)
        Path(folder, "templates").mkdir()
        for name, content in (files or {}).items():
            Path(folder, "templates", name).write_text(yaml.safe_dump(content))
        # Argo CD names the release <domain>-<service>, so it never equals the service name.
        return subprocess.run(
            [HELM, "template", "orders-example", folder, "--namespace", "orders", "-f", "-"],
            input=json.dumps({"workload": settings}),
            capture_output=True,
            text=True,
            check=False,
        )


def render(settings, files=None):
    result = helm_template(settings, files)
    if result.returncode:
        raise AssertionError(result.stderr)
    return [obj for obj in yaml.safe_load_all(result.stdout) if obj]


def pod_spec(objects):
    for obj in objects:
        if obj["kind"] in ("Deployment", "Job"):
            return obj["spec"]["template"]["spec"]
        if obj["kind"] == "CronJob":
            return obj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    raise AssertionError("No object with a pod")


# One change to a working example per rule, and the words that show it was refused
# for that reason and not for another one.
REFUSED = [
    # Settings every type needs, and settings nobody has.
    ("no name", "http", {"name": REMOVE}, "missing property 'name'"),
    ("no type", "http", {"type": REMOVE}, "missing property 'type'"),
    ("no image", "http", {"image": REMOVE}, "missing property 'image'"),
    ("no resources", "http", {"resources": REMOVE}, "missing property 'resources'"),
    ("unknown setting", "http", {"port": 9090}, "additional properties 'port'"),
    ("unknown type", "http", {"type": "daemon"}, "at '/type'"),
    # Name.
    ("name that is a number", "http", {"name": 5}, "at '/name': got number"),
    ("name with capitals", "http", {"name": "Status-Api"}, "at '/name'"),
    ("name over 51 characters", "http", {"name": "a" * 52}, "at '/name': maxLength"),
    ("name differs from the image", "http", {"name": "other"}, "must end in the service's name, other"),
    ("image named after the workload", "http", {"name": "status-api--web", "image.repository": "example.com/status-api--web"}, "must end in the service's name, status-api"),
    ("image of another service", "http", {"name": "other--status-api"}, "must end in the service's name, other"),
    ("name with nothing after the hyphens", "http", {"name": "status-api--"}, "at '/name'"),
    ("name with three parts", "http", {"name": "status-api--web--x"}, "at '/name'"),
    ("name with three hyphens", "http", {"name": "status-api---web"}, "at '/name'"),
    # Command.
    ("command on one line", "http", {"command": "python worker.py"}, "at '/command': got string"),
    ("empty command", "http", {"command": []}, "at '/command': minItems"),
    ("empty word in a command", "http", {"command": ["python", ""]}, "at '/command/1': minLength"),
    ("command with a number", "http", {"command": ["sleep", 5]}, "at '/command/1': got number"),
    # Image.
    ("image on one line", "http", {"image": "example.com/status-api:v1"}, "at '/image': got string"),
    ("no repository", "http", {"image.repository": REMOVE}, "missing property 'repository'"),
    ("tag inside the repository", "http", {"image.repository": "example.com/status-api:v1"}, "at '/image/repository'"),
    ("unknown image setting", "http", {"image.pullPolicy": "Always"}, "additional properties 'pullPolicy'"),
    ("tag that can move", "http", {"image.tag": "latest"}, "at '/image/tag'"),
    ("tag that is a number", "http", {"image.tag": 1}, "at '/image/tag': got number"),
    ("digest that is a number", "job", {"image.digest": 1}, "at '/image/digest': got number"),
    ("short digest", "job", {"image.digest": "sha256:abc"}, "at '/image/digest'"),
    ("web service with a tag and no digest", "http", {"image.digest": REMOVE}, "at '/image': missing property 'digest'"),
    ("worker with a tag and no digest", "worker", {"image.digest": REMOVE}, "at '/image': missing property 'digest'"),
    ("job with a tag and a digest", "job", {"image.tag": TAG}, "at '/image/tag'"),
    ("cronjob with a tag and a digest", "cronjob", {"image.tag": TAG}, "at '/image/tag'"),
    ("neither tag nor digest", "http", {"image.tag": REMOVE, "image.digest": REMOVE}, "at '/image': 'anyOf' failed"),
    # Copies: only for the two types that keep running.
    ("http without replicas", "http", {"replicas": REMOVE}, "missing property 'replicas'"),
    ("worker without replicas", "worker", {"replicas": REMOVE}, "missing property 'replicas'"),
    ("replicas on a job", "job", {"replicas": 1}, "at '/replicas'"),
    ("replicas on a cronjob", "cronjob", {"replicas": 1}, "at '/replicas'"),
    ("negative replicas", "http", {"replicas": -1}, "at '/replicas': minimum"),
    ("replicas as text", "http", {"replicas": "1"}, "at '/replicas': got string"),
    # Retries and time limit: only for the two types that finish.
    ("job without retries", "job", {"backoffLimit": REMOVE}, "missing property 'backoffLimit'"),
    ("cronjob without retries", "cronjob", {"backoffLimit": REMOVE}, "missing property 'backoffLimit'"),
    ("job without a time limit", "job", {"activeDeadlineSeconds": REMOVE}, "missing property 'activeDeadlineSeconds'"),
    ("cronjob without a time limit", "cronjob", {"activeDeadlineSeconds": REMOVE}, "missing property 'activeDeadlineSeconds'"),
    ("retries on http", "http", {"backoffLimit": 1}, "at '/backoffLimit'"),
    ("retries on a worker", "worker", {"backoffLimit": 1}, "at '/backoffLimit'"),
    ("time limit on http", "http", {"activeDeadlineSeconds": 60}, "at '/activeDeadlineSeconds'"),
    ("time limit on a worker", "worker", {"activeDeadlineSeconds": 60}, "at '/activeDeadlineSeconds'"),
    ("retries as text", "job", {"backoffLimit": "1"}, "at '/backoffLimit': got string"),
    ("time limit as text", "job", {"activeDeadlineSeconds": "60"}, "at '/activeDeadlineSeconds': got string"),
    ("four retries", "job", {"backoffLimit": 4}, "at '/backoffLimit': maximum"),
    ("negative retries", "job", {"backoffLimit": -1}, "at '/backoffLimit': minimum"),
    ("more than an hour", "job", {"activeDeadlineSeconds": 3601}, "at '/activeDeadlineSeconds': maximum"),
    ("no time at all", "job", {"activeDeadlineSeconds": 0}, "at '/activeDeadlineSeconds': minimum"),
    # Schedule.
    ("cronjob without a schedule", "cronjob", {"schedule": REMOVE}, "missing property 'schedule'"),
    ("schedule on http", "http", {"schedule": "0 2 * * *"}, "at '/schedule'"),
    ("schedule on a worker", "worker", {"schedule": "0 2 * * *"}, "at '/schedule'"),
    ("schedule on a job", "job", {"schedule": "0 2 * * *"}, "at '/schedule'"),
    ("schedule that is a number", "cronjob", {"schedule": 5}, "at '/schedule': got number"),
    ("schedule in words", "cronjob", {"schedule": "@daily"}, "at '/schedule'"),
    ("schedule with four fields", "cronjob", {"schedule": "0 2 * *"}, "at '/schedule'"),
    # Resources.
    ("resources in a word", "http", {"resources": "small"}, "at '/resources': got string"),
    ("limits in a word", "http", {"resources.limits": "small"}, "at '/resources/limits': got string"),
    ("no requests", "http", {"resources.requests": REMOVE}, "missing property 'requests'"),
    ("no limits", "http", {"resources.limits": REMOVE}, "missing property 'limits'"),
    ("unknown resources setting", "http", {"resources.claims": []}, "additional properties 'claims'"),
    ("no memory limit", "http", {"resources.limits.memory": REMOVE}, "missing property 'memory'"),
    ("no cpu request", "http", {"resources.requests.cpu": REMOVE}, "missing property 'cpu'"),
    ("unknown resource", "http", {"resources.limits.gpu": "1"}, "additional properties 'gpu'"),
    ("cpu without a unit", "http", {"resources.limits.cpu": "1"}, "at '/resources/limits/cpu'"),
    ("cpu that is a number", "http", {"resources.limits.cpu": 1}, "at '/resources/limits/cpu': got number"),
    ("memory that is a number", "http", {"resources.limits.memory": 1}, "at '/resources/limits/memory': got number"),
    ("memory in another unit", "http", {"resources.limits.memory": "1Gi"}, "at '/resources/limits/memory'"),
    # Health path and disk.
    ("health path on a worker", "worker", {"healthPath": "/ready"}, "at '/healthPath'"),
    ("health path without a slash", "http", {"healthPath": "ready"}, "at '/healthPath'"),
    ("health path with a question", "http", {"healthPath": "/ready?full=1"}, "at '/healthPath'"),
    ("disk as text", "http", {"disk": "10Gi"}, "at '/disk': got string"),
    ("disk on a job", "job", {"disk": True}, "at '/disk'"),
    ("disk on a cronjob", "cronjob", {"disk": True}, "at '/disk'"),
    ("two copies on one disk", "http", {"disk": True, "replicas": 2}, "at '/replicas': maximum"),
    # Secret.
    ("secret as text", "http", {"secret": "password"}, "at '/secret': got string"),
    ("secret with a disk", "http", {"secret": True, "disk": True, "replicas": 1}, "at '/disk'"),
    ("secret without its locked file", "http", {"secret": True}, "templates/status-api-app.yaml"),
    # Environment variables.
    ("env as a list", "http", {"env": [{"name": "A", "value": "b"}]}, "at '/env': got array"),
    ("env value that is a number", "http", {"env": {"RETRIES": 3}}, "at '/env/RETRIES': got number"),
    ("env value read from a secret", "http", {"env": {"TOKEN": {"valueFrom": {}}}}, "at '/env/TOKEN': got object"),
    ("env name in small letters", "http", {"env": {"retries": "3"}}, "propertyName 'retries'"),
]


class Chart(unittest.TestCase):
    def test_each_type_renders_its_objects_and_nothing_else(self):
        for kind, expected in KINDS.items():
            with self.subTest(type=kind):
                settings = example(kind)
                self.assertEqual(settings["type"], kind)
                objects = render(settings)
                self.assertEqual(sorted(f"{o['apiVersion']} {o['kind']}" for o in objects), expected)
                for obj in objects:
                    self.assertEqual(
                        obj["metadata"], {"name": settings["name"], "namespace": "orders"}
                    )

    def test_every_pod_is_locked_down(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                settings = example(kind)
                spec = pod_spec(render(settings))
                self.assertEqual(spec["serviceAccountName"], settings["name"])
                self.assertIs(spec["automountServiceAccountToken"], False)
                self.assertEqual(
                    spec["securityContext"],
                    {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
                )
                (container,) = spec["containers"]
                self.assertEqual(
                    container["securityContext"],
                    {
                        "allowPrivilegeEscalation": False,
                        "readOnlyRootFilesystem": True,
                        "capabilities": {"drop": ["ALL"]},
                    },
                )
                self.assertEqual(container["resources"], settings["resources"])

    def test_http_keeps_answering_while_it_is_replaced(self):
        spec = pod_spec(render(example("http")))
        self.assertEqual(spec["terminationGracePeriodSeconds"], 90)
        (container,) = spec["containers"]
        self.assertEqual(container["lifecycle"], {"preStop": {"sleep": {"seconds": 60}}})
        for kind in ("worker", "job", "cronjob"):
            with self.subTest(type=kind):
                spec = pod_spec(render(example(kind)))
                self.assertNotIn("terminationGracePeriodSeconds", spec)
                self.assertNotIn("lifecycle", spec["containers"][0])

    def test_http_service_reaches_the_container(self):
        deployment, service = sorted(render(example("http")), key=lambda o: o["kind"])
        labels = {"app.kubernetes.io/name": "status-api"}
        self.assertEqual(deployment["spec"]["selector"], {"matchLabels": labels})
        self.assertEqual(deployment["spec"]["template"]["metadata"], {"labels": labels})
        self.assertEqual(
            service["spec"],
            {
                "type": "ClusterIP",
                "selector": labels,
                "ports": [{"name": "http", "port": 80, "targetPort": "http"}],
            },
        )
        (container,) = pod_spec([deployment])["containers"]
        self.assertEqual(container["ports"], [{"name": "http", "containerPort": 8080}])
        self.assertEqual(
            container["readinessProbe"], {"httpGet": {"path": "/healthz", "port": "http"}}
        )

    def test_health_path(self):
        for path in ("/ready", "/api/health"):
            (container,) = pod_spec(render(changed(example("http"), {"healthPath": path})))["containers"]
            self.assertEqual(container["readinessProbe"]["httpGet"], {"path": path, "port": "http"})

    def test_a_disk_has_one_writer(self):
        for kind in ("http", "worker"):
            with self.subTest(type=kind):
                settings = changed(example(kind), {"disk": True, "replicas": 1})
                (deployment,) = [o for o in render(settings) if o["kind"] == "Deployment"]
                self.assertEqual(deployment["spec"]["strategy"], {"type": "Recreate"})
                spec = pod_spec([deployment])
                # The workload's own disk and no other. It has the workload's name.
                claim = {"persistentVolumeClaim": {"claimName": settings["name"]}}
                self.assertEqual(spec["volumes"], [{"name": "disk", **claim}])
                (container,) = spec["containers"]
                self.assertEqual(container["volumeMounts"], [{"name": "disk", "mountPath": "/data"}])
                self.assertEqual(spec["securityContext"]["fsGroup"], 10001)
                self.assertEqual(spec["terminationGracePeriodSeconds"], 120)
                # Nobody else could answer meanwhile, so waiting would only make the gap longer.
                self.assertNotIn("lifecycle", container)

    def with_secret(self, kind, value="AgB", **changes):
        """The objects other than the Service and the locked secret, which the service's own folder brings."""
        settings = changed(example(kind), {"secret": True} | changes)
        objects = render(settings, {settings["name"] + "-app.yaml": locked(settings["name"], value)})
        self.assertEqual([o["kind"] for o in objects].count("SealedSecret"), 1)
        (obj,) = [o for o in objects if o["kind"] not in ("Service", "SealedSecret")]
        return obj

    def test_a_secret_is_read_only_files(self):
        for kind in KINDS:
            for name in (example(kind)["name"], example(kind)["name"] + "--part"):
                with self.subTest(type=kind, name=name):
                    obj = self.with_secret(kind, name=name)
                    spec = pod_spec([obj])
                    own = name + "-app"
                    # 292 is 0444: everyone in the container may read it, and nobody may change it.
                    self.assertEqual(spec["volumes"], [{"name": own, "secret": {"secretName": own, "defaultMode": 292}}])
                    (container,) = spec["containers"]
                    self.assertEqual(container["volumeMounts"], [{"name": own, "mountPath": "/var/run/pf-app", "readOnly": True}])
                    # Argo CD waits for the secret before it starts what needs it.
                    self.assertEqual(obj["metadata"]["annotations"], {"argocd.argoproj.io/sync-wave": "1"})

    def test_a_changed_secret_starts_new_pods(self):
        for kind in ("http", "worker"):
            with self.subTest(type=kind):
                one, same, other = (self.with_secret(kind, value)["spec"]["template"]["metadata"]["annotations"] for value in ("AgB", "AgB", "AgC"))
                self.assertEqual(one, same)
                self.assertNotEqual(one, other)
        # Kubernetes refuses a changed Job, and each run reads the secret when it starts.
        self.assertNotIn("annotations", self.with_secret("job")["spec"]["template"]["metadata"])

    def test_a_plain_secret_is_refused(self):
        settings = changed(example("http"), {"secret": True})
        plain = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "status-api-app"}, "stringData": {"KEY": "password"}}
        for what, content in (("a plain secret", plain), ("another name", locked("other"))):
            with self.subTest(what):
                result = helm_template(settings, {"status-api-app.yaml": content})
                self.assertNotEqual(result.returncode, 0, "Rendered without an error")
                self.assertIn("must hold one SealedSecret named status-api-app", result.stderr)

    def test_no_secret_is_the_same_as_leaving_it_out(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                self.assertEqual(render(changed(example(kind), {"secret": False})), render(example(kind)))

    def test_no_disk_is_the_same_as_leaving_it_out(self):
        for kind in ("http", "worker"):
            with self.subTest(type=kind):
                settings = changed(example(kind), {"replicas": 2})
                self.assertEqual(render(changed(settings, {"disk": False})), render(settings))

    def test_nothing_is_added_or_renamed(self):
        # Such a change would reach a service that only wanted a newer chart version.
        pod = {"automountServiceAccountToken", "containers", "securityContext", "serviceAccountName"}
        container = {"image", "name", "resources", "securityContext"}
        batch = {"activeDeadlineSeconds", "backoffLimit", "template"}
        http = {"lifecycle", "ports", "readinessProbe"}
        expected = {
            "http": ("api", {"replicas", "selector", "template"}, pod | {"terminationGracePeriodSeconds"}, container | http),
            "worker": ("main", {"replicas", "selector", "template"}, pod, container),
            "job": ("main", batch, pod | {"restartPolicy"}, container),
            "cronjob": ("main", {"concurrencyPolicy", "jobTemplate", "schedule"}, pod | {"restartPolicy"}, container),
        }
        for kind, (name, spec_keys, pod_keys, container_keys) in expected.items():
            with self.subTest(type=kind):
                objects = render(changed(example(kind), {"env": {}}))
                (obj,) = [o for o in objects if o["kind"] != "Service"]
                self.assertEqual(set(obj["spec"]), spec_keys)
                if kind == "cronjob":
                    self.assertEqual(set(obj["spec"]["jobTemplate"]["spec"]), batch)
                spec = pod_spec(objects)
                self.assertEqual(set(spec), pod_keys)
                (only,) = spec["containers"]
                self.assertEqual(only["name"], name)
                self.assertEqual(set(only), container_keys)

    def test_settings_reach_the_cluster_unchanged(self):
        for kind in ("http", "worker"):
            deployment = render(changed(example(kind), {"replicas": 3}))
            (deployment,) = [o for o in deployment if o["kind"] == "Deployment"]
            self.assertEqual(deployment["spec"]["replicas"], 3)

        # Without quotes, YAML reads NO as false and 007 as a number.
        env = {"PF_TELEMETRY": "enabled", "NO": "007"}
        (container,) = pod_spec(render(changed(example("http"), {"env": env})))["containers"]
        self.assertEqual({e["name"]: e["value"] for e in container["env"]}, env)

        # The same goes for a service called "on".
        named = {"name": "on", "image.repository": "example.com/on"}
        (worker,) = render(changed(example("worker"), named))
        self.assertEqual(worker["metadata"]["name"], "on")
        labels = {"app.kubernetes.io/name": "on"}
        self.assertEqual(worker["spec"]["selector"]["matchLabels"], labels)
        self.assertEqual(pod_spec([worker])["serviceAccountName"], "on")

        (cronjob,) = render(example("cronjob"))
        self.assertEqual(cronjob["spec"]["schedule"], "0 2 * * *")
        job = cronjob["spec"]["jobTemplate"]["spec"]
        self.assertEqual((job["backoffLimit"], job["activeDeadlineSeconds"]), (1, 300))

    def test_a_workload_of_a_service_runs_its_image_with_its_own_command(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                settings = example(kind)
                service = settings["name"]
                # Without quotes, YAML reads no as false and 007 as a number.
                command = ["python", "worker.py", "--retry=no", "no", "007"]
                named = {"name": service + "--part", "command": command}
                objects = render(changed(settings, named))
                for obj in objects:
                    self.assertEqual(obj["metadata"]["name"], service + "--part")
                spec = pod_spec(objects)
                self.assertEqual(spec["serviceAccountName"], service + "--part")
                (container,) = spec["containers"]
                self.assertEqual(container["command"], command)
                self.assertTrue(container["image"].startswith(settings["image"]["repository"]))

    def test_tag_and_digest(self):
        for kind in KINDS:
            repository = example(kind)["image"]["repository"]
            # A web service or worker gives both. A job gives one, as it did before version 1.3.0.
            both = kind in ("http", "worker")
            for image, expected in (
                ({"tag": TAG, "digest": DIGEST}, f":{TAG}@{DIGEST}") if both else ({"tag": TAG}, ":" + TAG),
                ({"digest": DIGEST}, "@" + DIGEST),
            ):
                with self.subTest(type=kind, image=image):
                    settings = changed(example(kind), {"image": {"repository": repository, **image}})
                    (container,) = pod_spec(render(settings))["containers"]
                    self.assertEqual(container["image"], repository + expected)

    def test_unpublished_renders_nothing(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                repository = example(kind)["image"]["repository"]
                image = {"repository": repository, "tag": "unpublished"}
                self.assertEqual(render(changed(example(kind), {"image": image})), [])

    def test_the_guide_example_works_with_the_version_it_names(self):
        blocks = re.findall(r"^   ```yaml\n(.*?)^   ```", (ROOT / "README.md").read_text(), re.S | re.M)
        chart, values = (yaml.safe_load(textwrap.dedent(block)) for block in blocks[:2])
        (dependency,) = chart["dependencies"]
        version = yaml.safe_load((CHART / "Chart.yaml").read_text())["version"]
        self.assertEqual(dependency["version"], version)
        self.assertTrue(dependency["repository"].endswith(f"/workload-{version}"))
        self.assertEqual([obj["kind"] for obj in render(values["workload"])], ["Service", "Deployment"])

    def test_bad_settings_are_refused(self):
        for label, kind, changes, reason in REFUSED:
            with self.subTest(label):
                result = helm_template(changed(example(kind), changes))
                self.assertNotEqual(result.returncode, 0, "Rendered without an error")
                self.assertIn(reason, result.stderr)


if __name__ == "__main__":
    unittest.main()
