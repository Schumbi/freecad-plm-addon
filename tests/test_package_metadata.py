import re
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from freecad_plm_addon import __version__


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_NAMESPACE = {"package": "https://wiki.freecad.org/Package_Metadata"}


class PackageMetadataTests(unittest.TestCase):
    def test_package_version_matches_module_version(self):
        package = ElementTree.parse(ROOT / "package.xml").getroot()

        package_version = package.findtext("package:version", namespaces=PACKAGE_NAMESPACE)

        self.assertEqual(package_version, __version__)

    def test_changelog_documents_package_version(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

        pattern = rf"^## {re.escape(__version__)} – \d{{4}}-\d{{2}}-\d{{2}}$"

        self.assertIsNotNone(re.search(pattern, changelog, re.MULTILINE))

    def test_readme_reports_package_version(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        self.assertIn(f"Aktuelle Paketversion: **{__version__}**", readme)


if __name__ == "__main__":
    unittest.main()
