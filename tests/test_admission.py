"""Check the chart's output against the rules the workload clusters enforce.

The rules live in platform-config. This test renders them from a checkout of that
repository and evaluates them with its own helpers, so there is no second copy here.
Needs Helm, PyYAML and cel-python. Set PLATFORM_CONFIG to the checkout.
"""

import os
import sys
import unittest
from pathlib import Path

from test_chart import KINDS, changed, example, locked, render

PLATFORM_CONFIG = os.getenv("PLATFORM_CONFIG")


@unittest.skipUnless(
    PLATFORM_CONFIG,
    "The cluster rules were NOT checked. Set PLATFORM_CONFIG to a platform-config checkout.",
)
class Admission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(PLATFORM_CONFIG).resolve() / "fleet" / "tests"))
        import check
        from release import marked, permitted

        cls.permitted = staticmethod(permitted)
        cls.marked = staticmethod(marked)
        # Every example comes from one image registry, as in a real cluster.
        (registry,) = {example(k)["image"]["repository"].rpartition("/")[0] for k in KINDS}

        def with_disk(service):
            values = dict(check.BASE, workloadRegistry=registry, allowances={"orders": {service: {"disk": True}}})
            (rule,) = [p["spec"] for p in check.select(check.render(values), "ValidatingAdmissionPolicy") if p["metadata"]["name"].startswith("deployments.")]
            return rule

        cls.with_disk = staticmethod(with_disk)

        def with_secret(service):
            """The rules of a cluster that runs Sealed Secrets and allows this service a secret."""
            on = {"development": {"api": "172.20.0.0/28", "sealedSecrets": "a" * 40, "secrets": ["orders/" + service]}}
            values = dict(check.BASE, workloadRegistry=registry, security=on)
            return {p["metadata"]["name"].split(".")[0]: p["spec"] for p in check.select(check.render(values), "ValidatingAdmissionPolicy") if ".orders." in p["metadata"]["name"]}

        cls.with_secret = staticmethod(with_secret)
        rendered = check.render(dict(check.BASE, workloadRegistry=registry))
        cls.policies = {
            policy["metadata"]["name"].split(".")[0]: policy["spec"]
            for policy in check.select(rendered, "ValidatingAdmissionPolicy")
        }

    def allowed(self, obj):
        return self.permitted(self.policies[obj["kind"].lower() + "s"], self.marked(obj))

    def test_clusters_accept_every_object(self):
        for kind in KINDS:
            for obj in render(example(kind)):
                with self.subTest(type=kind, object=obj["kind"]):
                    self.assertTrue(self.allowed(obj))

    def test_clusters_accept_several_workloads_of_one_service(self):
        for kind in KINDS:
            named = {"name": example(kind)["name"] + "--part", "command": ["run"]}
            for obj in render(changed(example(kind), named)):
                with self.subTest(type=kind, object=obj["kind"]):
                    self.assertTrue(self.allowed(obj))

    def test_a_disk_needs_an_allowance(self):
        for kind in ("http", "worker"):
            settings = changed(example(kind), {"disk": True, "replicas": 1})
            (deployment,) = [o for o in render(settings) if o["kind"] == "Deployment"]
            with self.subTest(type=kind):
                self.assertFalse(self.allowed(deployment))
                self.assertTrue(self.permitted(self.with_disk(settings["name"]), self.marked(deployment)))
                self.assertFalse(self.permitted(self.with_disk("another"), self.marked(deployment)))

    def test_a_secret_needs_an_allowance(self):
        for kind in KINDS:
            service = example(kind)["name"]
            own, another = self.with_secret(service), self.with_secret("another")
            for name in (service, service + "--part"):
                settings = changed(example(kind), {"name": name, "secret": True})
                objects = render(settings, {name + "-app.yaml": locked(name)})
                self.assertIn("SealedSecret", [o["kind"] for o in objects])
                for obj in objects:
                    rule = obj["kind"].lower() + "s"
                    # Argo CD writes the workload's own Application on everything in its folder.
                    made = self.marked(obj, "orders-" + name)
                    with self.subTest(type=kind, name=name, object=obj["kind"]):
                        self.assertTrue(self.permitted(own[rule], made))
                        if obj["kind"] != "Service":
                            self.assertFalse(self.permitted(another[rule], made))

    def test_clusters_refuse_another_image_repository(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                settings = example(kind)
                other = {"image.repository": "registry.invalid/workloads/" + settings["name"]}
                (obj,) = [o for o in render(changed(settings, other)) if o["kind"] != "Service"]
                self.assertFalse(self.allowed(obj))


if __name__ == "__main__":
    unittest.main()
