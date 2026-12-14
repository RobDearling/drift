import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        shutil.copytree(ROOT / "example", self.work, dirs_exist_ok=True)
        self.repo = self.work / "repo"
        self.catalog = self.repo / "catalog-info.yaml"

    def preview(self):
        report = subprocess.run(
            [sys.executable, str(ROOT / "drift.py"), "preview",
             "--workspace", str(self.work), "--manifest", str(self.work / "track.yaml")],
            capture_output=True, text=True, check=True,
        )
        return json.loads(report.stdout)["repositories"][0]

    def project(self, text):
        (self.repo / "Widgets.csproj").write_text(text)

    def test_direct_and_no_write(self):
        before = self.catalog.read_bytes()
        (self.repo / "global.json").write_text('{"sdk":{"version":"10.0.100"}}')
        (self.repo / "Tests.csproj").write_text("<Project><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>")
        result = self.preview()
        self.assertEqual(result["components"][0]["target_frameworks"], ["net8.0"])
        self.assertIn("+    example.com/dotnet-target-frameworks: net8.0", result["diff"])
        self.assertEqual(self.catalog.read_bytes(), before)

    def test_unsupported_never_proposes(self):
        for xml in [
            "<Project><PropertyGroup Condition='true'><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
            '<!DOCTYPE Project><Project/>',
            "<Project><Import Project='x.props'/><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
        ]:
            with self.subTest(xml=xml):
                self.project(xml)
                result = self.preview()
                self.assertEqual(result["components"][0]["status"], "review")
                self.assertEqual(result["diff"], "")

    def test_legacy_and_multitarget(self):
        for property_xml, expected in [
            ("<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>", ["net48"]),
            ("<TargetFrameworks>netstandard2.0;net8.0</TargetFrameworks>", ["net8.0", "netstandard2.0"]),
        ]:
            with self.subTest(property_xml=property_xml):
                self.project(f"<Project><PropertyGroup>{property_xml}</PropertyGroup></Project>")
                self.assertEqual(self.preview()["components"][0]["target_frameworks"], expected)

    def test_no_catalog_inventory_only(self):
        self.catalog.unlink()
        self.assertEqual(self.preview()["components"][0]["status"], "inventory-only")

    def test_already_annotated(self):
        self.catalog.write_text(self.catalog.read_text().replace("  name: widgets", "  name: widgets\n  annotations:\n    example.com/dotnet-target-frameworks: net8.0"))
        result = self.preview()
        self.assertEqual(result["components"][0]["status"], "unchanged")
        self.assertEqual(result["diff"], "")

    def test_two_components_are_not_combined(self):
        self.catalog.write_text(self.catalog.read_text() + "---\n" + self.catalog.read_text().replace("name: widgets", "name: worker"))
        (self.repo / "Worker.csproj").write_text("<Project><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>")
        manifest = self.work / "track.yaml"
        manifest.write_text(manifest.read_text() + "      - ref: component:default/worker\n        project: Worker.csproj\n")
        result = self.preview()
        self.assertEqual([x["target_frameworks"] for x in result["components"]], [["net8.0"], ["net10.0"]])

    def test_missing_checkout_and_unmapped(self):
        manifest = self.work / "track.yaml"
        manifest.write_text(manifest.read_text().split("    components:")[0])
        self.assertEqual(self.preview()["reason"], "no explicit component mappings")
        shutil.rmtree(self.repo)
        self.assertEqual(self.preview()["reason"], "checkout not found")


if __name__ == "__main__":
    unittest.main()
