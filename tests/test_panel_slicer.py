import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from freecad_plm_addon.panel import PLMPanel
from freecad_plm_addon.slicer import (
    PROJECT_SETTINGS_MEMBER,
    is_slicer_project_3mf,
    read_3mf_sources,
    read_sync_state,
    revision_sources,
    write_3mf_sources,
    write_sync_state,
)
from freecad_plm_addon.workspace import sha256_file


class PanelSlicerTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.directory = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.target = self.directory / "project.3mf"
        self.write_mesh(None, self.target)
        self.manifest = {
            "project": {"id": 15},
            "files": [
                {"path": "Druck.FCStd", "revision_id": 183, "sha256": "a" * 64, "is_root": True},
                {"path": "Deckel.FCStd", "revision_id": 187, "sha256": "b" * 64},
            ],
        }
        self.panel = Mock()
        self.panel.selected_project.return_value = {"id": 15, "code": "RODELN"}
        self.panel.selected_part.return_value = {"id": 48, "number": "A-001"}
        self.panel.selected_revision.return_value = {"id": 183, "file_format": "fcstd"}
        self.panel.workspace_root.text.return_value = str(self.directory)
        self.panel.server_url.text.return_value = "https://plm.example"
        self.panel.slicer_kind = "bambu"
        self.monitor = Mock()
        self.panel.slicer_monitors = {str(self.target): self.monitor}
        self.panel.choose_print_project.side_effect = lambda matches, client: ("existing", matches[0])
        self.client = self.panel.client.return_value
        self.client.base_url = "https://plm.example"
        self.client.get_revision_manifest.return_value = self.manifest
        self.patch("slicer_project_dir", return_value=self.directory)
        self.patch("slicer_project_filename", return_value=self.target.name)
        self.patch("resolve_slicer_command", return_value=["bambu-studio"])
        self.patch("download_manifest_files")
        self.export = self.patch("export_revision_to_3mf", side_effect=self.write_mesh)
        self.launch = self.patch("launch_slicer")
        self.patch("SlicerProjectMonitor")

    def patch(self, name, **kwargs):
        return self.context.enter_context(patch(f"freecad_plm_addon.slicer.{name}", **kwargs))

    def write_mesh(self, source, output):
        with ZipFile(output, "w") as archive:
            archive.writestr("3D/3dmodel.model", "<model><triangle /></model>")
            archive.writestr("Metadata/project_settings.config", b"")

    def strip_project_marker(self):
        with ZipFile(self.target) as source:
            members = [
                (member, source.read(member))
                for member in source.infolist()
                if member.filename != PROJECT_SETTINGS_MEMBER
            ]
        with ZipFile(self.target, "w") as target:
            for member, data in members:
                target.writestr(member, data)

    def set_sources(self, revision_id=None):
        if revision_id is not None:
            sources = revision_sources(self.manifest, 183, self.client.base_url)
            sources["files"][0]["revision_id"] = revision_id
            write_3mf_sources(self.target, sources)
        digest = sha256_file(self.target)
        write_sync_state(self.target, {"server_sha256": digest})
        self.client.get_print_projects.return_value = [{
            "id": 8, "project_id": 15, "primary_revision_id": 183, "code": "DP-183",
            "slicer_project": {
                "sha256": digest,
                "original_filename": self.target.name,
                "download_url": "https://plm.example/api/print-projects/8/slicer-project/file/",
            },
        }]

    def test_print_project_without_manufacturing_file_id_opens_existing_local_file(self):
        self.set_sources(187)
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.launch.assert_called_once()
        state = read_sync_state(self.target)
        self.assertEqual(state["print_project_id"], 8)
        self.assertIsNone(state["manufacturing_file_id"])
        self.assertEqual(state["server_sha256"], sha256_file(self.target))

    def test_print_project_without_manufacturing_file_id_downloads_and_opens(self):
        self.set_sources(187)
        content = self.target.read_bytes()
        self.target.unlink()
        self.client.download_manufacturing_file.side_effect = (
            lambda url, path, digest: Path(path).write_bytes(content)
        )
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.client.download_manufacturing_file.assert_called_once()
        self.launch.assert_called_once()
        self.assertEqual(self.target.read_bytes(), content)
        state = read_sync_state(self.target)
        self.assertEqual(state["print_project_id"], 8)
        self.assertIsNone(state["manufacturing_file_id"])

    def test_legacy_generic_3mf_is_marked_and_synced_before_launch(self):
        self.set_sources(187)
        self.strip_project_marker()
        self.set_sources(187)
        self.assertFalse(is_slicer_project_3mf(self.target))
        previous_server_sha = read_sync_state(self.target)["server_sha256"]

        PLMPanel.open_selected_revision_in_slicer(self.panel)

        self.assertTrue(is_slicer_project_3mf(self.target))
        state = read_sync_state(self.target)
        self.assertEqual(state["local_sha256"], sha256_file(self.target))
        self.assertEqual(state["server_sha256"], previous_server_sha)
        self.assertNotEqual(state["local_sha256"], previous_server_sha)
        self.assertEqual(state["sync_status"], "pending")
        self.panel._sync_slicer_project_path.assert_not_called()
        self.launch.assert_called_once()
        launched_path = self.launch.call_args.args[0]
        self.assertTrue(is_slicer_project_3mf(launched_path))

    def test_multiple_print_projects_require_explicit_selection(self):
        self.set_sources(187)
        first = self.client.get_print_projects.return_value[0]
        second = {
            **first,
            "id": 9,
            "code": "DP-183-B",
            "name": "Alternative Platte",
        }
        self.client.get_print_projects.return_value = [first, second]
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = ("existing", second)

        PLMPanel.open_selected_revision_in_slicer(self.panel)

        self.panel.choose_print_project.assert_called_once_with([first, second], self.client)
        self.assertEqual(read_sync_state(self.target)["print_project_id"], 9)
        self.client.create_print_project.assert_not_called()
        self.launch.assert_called_once()

    def test_canceling_multiple_print_project_selection_stops_opening(self):
        self.set_sources(187)
        first = self.client.get_print_projects.return_value[0]
        self.client.get_print_projects.return_value = [
            first,
            {**first, "id": 9, "code": "DP-183-B"},
        ]
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = None

        PLMPanel.open_selected_revision_in_slicer(self.panel)

        self.panel.set_status.assert_called_with("Öffnen des Druckprojekts abgebrochen.")
        self.client.create_print_project.assert_not_called()
        self.client.get_revision_manifest.assert_not_called()
        self.launch.assert_not_called()

    def test_new_project_can_be_created_despite_existing_project(self):
        self.set_sources(187)
        self.target.unlink()
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = ("new", None)
        self.panel.QtWidgets.QInputDialog.getText.return_value = ("DP-183-2", True)
        self.panel.QtWidgets.QFileDialog.getOpenFileNames.return_value = ([], "")
        self.client.create_print_project.return_value = {"id": 9, "code": "DP-183-2"}
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.client.create_print_project.assert_called_once_with(
            183, "DP-183-2", "Druckprojekt A-001", require_new=True,
        )
        self.assertEqual(read_sync_state(self.target)["print_project_id"], 9)
        self.export.assert_called_once()
        self.launch.assert_called_once()

    def test_new_project_can_skip_external_stl_dialog(self):
        self.set_sources(187)
        self.target.unlink()
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = ("new", None, False)
        self.panel.QtWidgets.QInputDialog.getText.return_value = ("DP-183-2", True)
        self.client.create_print_project.return_value = {"id": 9, "code": "DP-183-2"}
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.client.create_print_project.assert_called_once_with(
            183, "DP-183-2", "Druckprojekt A-001", require_new=True,
        )
        self.panel.QtWidgets.QFileDialog.getOpenFileNames.assert_not_called()
        self.client.add_print_project_source.assert_not_called()
        self.assertEqual(read_sync_state(self.target)["print_project_id"], 9)
        self.launch.assert_called_once()

    def test_new_project_adds_external_stl_sources_when_selected_beforehand(self):
        self.set_sources(187)
        self.target.unlink()
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = ("new", None, True)
        self.panel.QtWidgets.QInputDialog.getText.return_value = ("DP-183-2", True)
        self.panel.QtWidgets.QFileDialog.getOpenFileNames.return_value = (
            ["/tmp/external.stl"], "",
        )
        self.client.create_print_project.return_value = {"id": 9, "code": "DP-183-2"}
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.panel.QtWidgets.QFileDialog.getOpenFileNames.assert_called_once()
        self.client.add_print_project_source.assert_called_once_with(
            9, "/tmp/external.stl",
        )
        self.assertEqual(read_sync_state(self.target)["print_project_id"], 9)
        self.launch.assert_called_once()

    def test_existing_changed_sources_open_without_rebuilding(self):
        self.set_sources(186)
        original = self.target.read_bytes()
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.panel.choose_print_project.assert_called_once()
        self.panel.choose_slicer_geometry_action.assert_not_called()
        self.export.assert_not_called()
        self.assertEqual(self.target.read_bytes(), original)
        self.launch.assert_called_once()

    def test_project_wide_choice_uses_assigned_revision_for_opening(self):
        self.set_sources(187)
        current = self.client.get_print_projects.return_value[0]
        older = {**current, "id": 9, "primary_revision_id": 180, "code": "Old"}
        foreign = {**current, "id": 10, "project_id": 99}
        self.client.get_print_projects.return_value = [current, older, foreign]
        self.panel.choose_print_project.side_effect = None
        self.panel.choose_print_project.return_value = ("existing", older)
        self.client.get_revision.return_value = {"id": 180, "part_id": 45, "file_format": "fcstd"}
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.panel.choose_print_project.assert_called_once_with([current, older], self.client)
        self.client.get_revision.assert_called_once_with(180)
        self.client.get_revision_manifest.assert_called_once_with(180)
        state = read_sync_state(self.target)
        self.assertEqual(state["revision_id"], 180)
        self.assertEqual(state["part_id"], 45)
        self.assertEqual(state["print_project_id"], 9)
        self.export.assert_not_called()
        self.launch.assert_called_once()

    def test_print_project_sync_does_not_require_manufacturing_file_id(self):
        self.set_sources(187)
        digest = sha256_file(self.target)
        self.client.sync_print_project.return_value = {
            "id": 8, "slicer_project": {"sha256": digest},
        }
        synced = PLMPanel._sync_slicer_project_path(
            self.panel, self.target, {"id": 183},
            {"print_project_id": 8, "server_sha256": "old"},
        )
        self.assertTrue(synced)
        self.client.sync_print_project.assert_called_once_with(
            8, self.target, base_sha256="old"
        )
        self.assertIsNone(read_sync_state(self.target)["manufacturing_file_id"])

    def test_changed_dependency_can_be_rebuilt_with_backup(self):
        self.set_sources(186)
        original = self.target.read_bytes()
        self.panel.choose_slicer_geometry_action.return_value = "rebuild"
        PLMPanel.open_selected_revision_in_slicer(self.panel, force_rebuild=True)
        self.panel.choose_slicer_geometry_action.assert_called_once_with("changed", True)
        self.export.assert_called_once()
        self.launch.assert_called_once()
        self.assertEqual(read_3mf_sources(self.target)["files"][0]["revision_id"], 187)
        backups = list(self.directory.glob("backups/*/project.3mf"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original)
        self.monitor.pause.assert_called_once()
        self.monitor.stop.assert_called_once()
        self.monitor.resume.assert_not_called()

    def test_current_sources_open_without_warning_and_manual_rebuild_confirms(self):
        for force in (False, True):
            with self.subTest(force=force):
                self.panel.choose_slicer_geometry_action.reset_mock()
                self.export.reset_mock()
                self.set_sources(187)
                self.panel.choose_slicer_geometry_action.return_value = "rebuild"
                PLMPanel.open_selected_revision_in_slicer(self.panel, force_rebuild=force)
                if force:
                    self.panel.choose_slicer_geometry_action.assert_called_once_with("current", True)
                    self.export.assert_called_once()
                else:
                    self.panel.choose_slicer_geometry_action.assert_not_called()
                    self.export.assert_not_called()

    def test_legacy_project_can_be_kept_without_relabeling_sources(self):
        self.set_sources()
        original = self.target.read_bytes()
        self.panel.choose_slicer_geometry_action.return_value = "keep"
        PLMPanel.open_selected_revision_in_slicer(self.panel)
        self.panel.choose_slicer_geometry_action.assert_not_called()
        self.export.assert_not_called()
        self.launch.assert_called_once()
        self.assertEqual(self.target.read_bytes(), original)
        self.assertIsNone(read_3mf_sources(self.target))

    def test_cancel_preserves_project_and_resumes_monitor(self):
        self.set_sources(186)
        original = self.target.read_bytes()
        self.panel.choose_slicer_geometry_action.return_value = "cancel"
        PLMPanel.open_selected_revision_in_slicer(self.panel, force_rebuild=True)
        self.panel.choose_slicer_geometry_action.assert_called_once_with("changed", True)
        self.export.assert_not_called()
        self.launch.assert_not_called()
        self.assertEqual(self.target.read_bytes(), original)
        self.monitor.resume.assert_called_once()
        self.monitor.stop.assert_not_called()

    def test_export_failure_preserves_project_without_launching_or_uploading(self):
        self.set_sources(186)
        original = self.target.read_bytes()
        self.panel.choose_slicer_geometry_action.return_value = "rebuild"
        self.export.side_effect = RuntimeError("export failed")
        PLMPanel.open_selected_revision_in_slicer(self.panel, force_rebuild=True)
        self.export.assert_called_once()
        self.launch.assert_not_called()
        self.panel._sync_slicer_project_path.assert_not_called()
        self.assertEqual(self.target.read_bytes(), original)
        self.monitor.resume.assert_called_once()

    def test_window_close_and_escape_cancel_instead_of_rebuilding(self):
        box = self.panel.QtWidgets.QMessageBox.return_value
        rebuild, keep, cancel = Mock(), Mock(), Mock()
        box.addButton.side_effect = [rebuild, keep, cancel]
        box.clickedButton.return_value = None
        self.assertEqual(PLMPanel.choose_slicer_geometry_action(self.panel, "unknown"), "cancel")
        box.setDefaultButton.assert_called_once_with(cancel)


if __name__ == "__main__":
    unittest.main()
