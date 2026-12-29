"""Check the chart's output against the rules the workload clusters enforce.

The rules live in platform-config. This test renders them from a checkout of that
repository and evaluates them with its own helpers, so there is no second copy here.
Needs Helm, PyYAML and cel-python. Set PLATFORM_CONFIG to the checkout.
"""

import os
import sys
import unittest
from pathlib import Path

from test_chart import KINDS, changed, example, render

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
        from release import permitted

        cls.permitted = staticmethod(permitted)
        # Register the four examples in one domain, as the platform would.
        releases = []
        for number, kind in enumerate(KINDS, start=100):
            settings = example(kind)
            image = settings["image"]["repository"]
            release = check.registration(settings["name"], kind, number)
            if kind in ("http", "worker"):
                release.update(image=image, revision="main")
            else:
                release.update(image=f"{image}@{settings['image']['digest']}")
            releases.append(release)
        rendered = check.render(
            dict(
                check.BASE,
                releases=releases,
                approvedDomains=[check.bound_domain(check.DOMAIN, releases)],
            )
        )
        cls.policies = {
            policy["metadata"]["name"].split(".")[0]: policy["spec"]
            for policy in check.select(rendered, "ValidatingAdmissionPolicy")
        }

    def allowed(self, obj):
        return self.permitted(self.policies[obj["kind"].lower() + "s"], obj)

    def test_clusters_accept_every_object(self):
        for kind in KINDS:
            for obj in render(example(kind)):
                with self.subTest(type=kind, object=obj["kind"]):
                    self.assertTrue(self.allowed(obj))

    def test_clusters_refuse_another_image_repository(self):
        for kind in KINDS:
            with self.subTest(type=kind):
                settings = example(kind)
                other = {"image.repository": "registry.invalid/workloads/" + settings["name"]}
                (obj,) = [o for o in render(changed(settings, other)) if o["kind"] != "Service"]
                self.assertFalse(self.allowed(obj))


if __name__ == "__main__":
    unittest.main()
