import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from freecad_plm_addon.panel import (
    PLMPanel,
    annotation_create_payload,
    annotation_label,
    annotation_matches_filter,
    annotation_update_payload,
    annotations_for_revision,
    checkin_conflict_text,
    checkin_created_revision_count,
    checkin_completed,
    checkin_result_text,
    active_checkout_revision_id,
    checkout_label,
    checkout_guard_action,
    checkout_can_cancel,
    checkout_primary_button_action,
    checkout_visual_state,
    checkout_file_label,
    checkout_display_name,
    checkout_project_code,
    compact_revision_summary,
    connection_label,
    context_primary_action,
    format_bytes,
    import_checkout_candidates,
    import_checkout_followup_text,
    new_part_filename,
    part_label,
    part_edit_payload,
    print_freecad_console,
    project_edit_payload,
    project_import_result_text,
    project_label,
    revision_label,
    revision_primary_action,
    revision_is_checkout_editable,
    revision_workflow_hint,
    revision_notes_payload,
    revision_notes_text,
    revision_overview_text,
    revision_technical_text,
    revisions_from_part_detail,
    save_slicer_settings,
    unchanged_checkout_text,
)
from freecad_plm_addon.errors import ConflictError
from freecad_plm_addon.panel_helpers import (
    checkout_has_changes,
    document_candidate_label,
    document_candidate_status_label,
    document_upload_result_text,
    document_upload_warning_text,
    revision_number_sort_key,
)
from freecad_plm_addon.panel_state import (
    workspace_browse_start,
    workspace_directory_dialog,
)


class PanelTests(unittest.TestCase):
    def test_revision_number_sort_key_uses_number_before_id(self):
        revisions = [
            {"id": 3, "revision_code": "R0001"},
            {"id": 1, "revision_code": "R0003"},
            {"id": 2, "revision_code": "R0002"},
        ]
        self.assertEqual(
            [item["revision_code"] for item in sorted(revisions, key=revision_number_sort_key, reverse=True)],
            ["R0003", "R0002", "R0001"],
        )

    def test_part_tree_shows_revision_rows(self):
        panel = object.__new__(PLMPanel)
        part_item = Mock()
        part_item.data.return_value = False
        panel.tree_role = Mock(return_value=32)
        panel.tree_item_payload = Mock(return_value={"id": 9})
        panel.set_part_form = Mock()
        panel.set_status = Mock()
        panel.client = Mock()
        panel.client.return_value.get_part.return_value = {
            "part": {"id": 9},
            "revisions": [
                {"id": 1, "revision_code": "R0001", "file_format": "fcstd"},
                {"id": 2, "revision_code": "R0002", "file_format": "fcstd"},
            ],
        }
        panel.QtCore = Mock()
        panel.QtCore.Qt.UserRole = 32
        panel.QtWidgets = Mock()
        panel.browser_tree = Mock()
        panel.tree_ancestor = Mock(return_value=None)
        panel.clear_tree_children = Mock()
        current = Mock()
        older = Mock()
        panel.add_tree_item = Mock(side_effect=[current, older])

        panel.load_part_revisions(part_item)

        self.assertEqual(panel.add_tree_item.call_args_list[0].args[2]["revision_code"], "R0002")
        current.setHidden.assert_not_called()
        older.setHidden.assert_not_called()
        part_item.setChildIndicatorPolicy.assert_called_once_with(
            panel.QtWidgets.QTreeWidgetItem.ShowIndicator
        )
        part_item.setData.assert_any_call(0, 32, {"id": 2, "revision_code": "R0002", "file_format": "fcstd"})

    def test_older_active_checkout_marks_visible_revision_row(self):
        panel = object.__new__(PLMPanel)
        panel.server_checkouts = [{
            "id": 220, "project": {"id": 14}, "part": {"id": 43},
            "base_revision_id": 164,
        }]
        panel.checkout_errors = {}
        panel.reset_checkout_tree_markers = Mock()
        project_item, part_item, revision_item = (Mock() for _ in range(3))
        part_item.data.return_value = {}
        panel.find_tree_item = Mock(side_effect=[project_item, part_item, revision_item])
        panel.load_project_parts = Mock()
        panel.load_part_revisions = Mock()
        panel.expand_tree_ancestors = Mock()
        panel.tree_item_payload = Mock(return_value={"id": 164, "revision_code": "R0006"})
        panel.add_tree_item = Mock()
        panel.tree_role = Mock(return_value=32)
        panel.mark_checkout_item = Mock()
        panel.QtWidgets = Mock()

        result = panel.reveal_active_checkouts()

        self.assertIs(result[220], revision_item)
        panel.mark_checkout_item.assert_called_with(revision_item, panel.server_checkouts[0], "")
        panel.add_tree_item.assert_not_called()
        part_item.setExpanded.assert_called_once_with(True)

    def test_part_row_does_not_imply_a_revision(self):
        panel = object.__new__(PLMPanel)
        part_item = Mock()
        revision = {"id": 164, "revision_code": "R0006"}
        part_item.data.return_value = revision
        panel.browser_tree = Mock()
        panel.browser_tree.currentItem.return_value = part_item
        panel.tree_item_kind = Mock(return_value="part")
        panel.tree_role = Mock(return_value=39)

        self.assertIsNone(panel.selected_revision())

    def _reset_markers_panel(self, part_item):
        panel = object.__new__(PLMPanel)
        panel.QtCore = Mock()
        panel.QtCore.Qt.UserRole = 32
        panel.QtGui = Mock()
        panel.QtWidgets = Mock()
        panel.tree_role = Mock(side_effect=lambda offset: 32 + offset)
        panel.iter_tree_items = Mock(side_effect=lambda: iter([part_item]))
        panel.tree_item_kind = Mock(return_value="part")
        panel.tree_item_payload = Mock(return_value={"id": 9})
        panel.entity_icon = Mock(return_value=object())
        panel.remove_checkout_error_items = Mock()
        return panel

    def test_reset_checkout_tree_markers_preserves_part_expansion_and_indicator(self):
        revision = {"id": 164, "revision_code": "R0006", "file_format": "fcstd"}
        part_item = Mock()
        values = {37: "P-1 · Box", 39: revision}
        part_item.data.side_effect = lambda _column, role: values.get(role)
        part_item.text.return_value = "P-1 · Box"
        panel = self._reset_markers_panel(part_item)

        panel.reset_checkout_tree_markers()

        part_item.setExpanded.assert_not_called()
        part_item.setChildIndicatorPolicy.assert_not_called()
        part_item.setToolTip.assert_called_once_with(
            0, revision_workflow_hint(revision)
        )

    def test_reset_checkout_tree_markers_keeps_tooltip_of_unloaded_part(self):
        part_item = Mock()
        values = {37: "P-1 · Box"}
        part_item.data.side_effect = lambda _column, role: values.get(role)
        part_item.text.return_value = "P-1 · Box"
        panel = self._reset_markers_panel(part_item)

        panel.reset_checkout_tree_markers()

        part_item.setToolTip.assert_not_called()

    def test_refresh_after_checkin_reloads_affected_project_and_part(self):
        panel = object.__new__(PLMPanel)
        project_item, part_item = Mock(), Mock()
        calls = []
        panel.select_project_by_id = Mock(
            side_effect=lambda *_args, **_kwargs: calls.append("select_project_by_id")
        )
        panel.find_tree_item = Mock(
            side_effect=lambda kind, entity_id, parent=None: {
                ("project", 14): project_item,
                ("part", 43): part_item,
            }.get((kind, entity_id))
        )
        panel.load_project_parts = Mock(
            side_effect=lambda *_args, **_kwargs: calls.append("load_project_parts")
        )
        panel.load_part_revisions = Mock()
        panel.refresh_active_checkouts = Mock()
        panel.select_revision_by_id = Mock(return_value=True)

        panel.refresh_after_checkin(14, 43, 165)

        self.assertEqual(calls, ["load_project_parts", "select_project_by_id"])
        panel.select_project_by_id.assert_called_once_with(14)
        panel.load_project_parts.assert_called_once_with(project_item, force=True)
        panel.load_part_revisions.assert_called_once_with(part_item, force=True)
        panel.refresh_active_checkouts.assert_called_once_with()
        panel.select_revision_by_id.assert_called_once_with(165)
        part_item.setExpanded.assert_called_once_with(True)

    def test_refresh_after_checkin_without_revision_expands_and_selects_part(self):
        panel = object.__new__(PLMPanel)
        project_item, part_item = Mock(), Mock()
        panel.find_tree_item = Mock(
            side_effect=lambda kind, entity_id, parent=None: {
                ("project", 14): project_item,
                ("part", 43): part_item,
            }.get((kind, entity_id))
        )
        panel.select_project_by_id = Mock()
        panel.load_project_parts = Mock()
        panel.load_part_revisions = Mock()
        panel.refresh_active_checkouts = Mock()
        panel.select_revision_by_id = Mock()
        panel.select_part_by_id = Mock()

        panel.refresh_after_checkin(14, 43)

        panel.load_part_revisions.assert_called_once_with(part_item, force=True)
        panel.refresh_active_checkouts.assert_called_once_with()
        panel.select_revision_by_id.assert_not_called()
        part_item.setExpanded.assert_called_once_with(True)
        panel.select_part_by_id.assert_called_once_with(43)

    def test_refresh_after_checkin_without_project_item_only_refreshes_checkouts(self):
        panel = object.__new__(PLMPanel)
        panel.find_tree_item = Mock(return_value=None)
        panel.select_project_by_id = Mock()
        panel.load_project_parts = Mock()
        panel.load_part_revisions = Mock()
        panel.refresh_active_checkouts = Mock()
        panel.select_revision_by_id = Mock(return_value=True)

        panel.refresh_after_checkin(14, 43, 165)

        panel.select_project_by_id.assert_not_called()
        panel.load_project_parts.assert_not_called()
        panel.load_part_revisions.assert_not_called()
        panel.refresh_active_checkouts.assert_called_once_with()
        panel.select_revision_by_id.assert_called_once_with(165)

    def test_current_checkout_is_marked_on_part_and_revision_row(self):
        panel = object.__new__(PLMPanel)
        panel.server_checkouts = [{
            "id": 220, "project": {"id": 14}, "part": {"id": 43},
            "base_revision_id": 164,
        }]
        panel.checkout_errors = {}
        panel.reset_checkout_tree_markers = Mock()
        project_item, part_item, revision_item = (Mock() for _ in range(3))
        part_item.data.return_value = {"id": 164}
        panel.find_tree_item = Mock(side_effect=[project_item, part_item, revision_item])
        panel.load_project_parts = Mock()
        panel.load_part_revisions = Mock()
        panel.expand_tree_ancestors = Mock()
        panel.tree_item_payload = Mock(return_value={"id": 164, "revision_code": "R0006"})
        panel.tree_role = Mock(return_value=39)
        panel.mark_checkout_item = Mock()

        result = panel.reveal_active_checkouts()

        self.assertIs(result[220], revision_item)
        panel.mark_checkout_item.assert_any_call(part_item, panel.server_checkouts[0], "")
        part_item.setExpanded.assert_called_once_with(True)

    def test_revision_lookup_prefers_visible_checkout_row(self):
        panel = object.__new__(PLMPanel)
        hidden_revision, visible_checkout = Mock(), Mock()
        hidden_revision.isHidden.return_value = True
        visible_checkout.isHidden.return_value = False
        panel.iter_tree_items = Mock(return_value=iter([hidden_revision, visible_checkout]))
        panel.tree_item_kind = Mock(return_value="revision")
        panel.tree_item_payload = Mock(return_value={"id": 164})

        self.assertIs(panel.find_tree_item("revision", 164), visible_checkout)

    def test_revision_dialog_runs_action_for_hidden_revision(self):
        panel = object.__new__(PLMPanel)
        part_item, latest_item, older_item = (Mock() for _ in range(3))
        part_item.childCount.return_value = 2
        part_item.child.side_effect = lambda index: [latest_item, older_item][index]
        latest_item.isHidden.return_value = False
        older_item.isHidden.return_value = True
        panel.browser_tree = Mock()
        panel.browser_tree.currentItem.return_value = part_item
        panel.tree_ancestor = Mock(return_value=part_item)
        panel.tree_item_kind = Mock(side_effect=lambda item: "part" if item is part_item else "revision")
        panel.tree_item_payload = Mock(side_effect=lambda item: (
            {"id": 9} if item is part_item else
            {"id": 1, "revision_code": "R0001", "file_format": "fcstd"}
        ))
        panel.load_part_revisions = Mock()
        panel.QtCore = Mock()
        panel.QtCore.Qt.UserRole = 32
        panel.active_checkout_id = Mock(return_value=None)
        panel.active_checkout = None
        panel.server_checkouts = []
        panel.checkout_selected_revision = Mock(side_effect=lambda: self.assertEqual(
            panel.selected_revision()["revision_code"], "R0001"
        ))
        panel.update_context_actions = Mock()
        panel.widget = object()
        panel.QtWidgets = Mock()
        panel.QtWidgets.QDialog.Accepted = 1
        panel.QtWidgets.QDialog.return_value.exec_.return_value = 1
        panel.QtWidgets.QDialogButtonBox.Ok = 1
        panel.QtWidgets.QDialogButtonBox.Cancel = 2
        revision_input, action_input = Mock(), Mock()
        revision_input.currentIndex.return_value = 0
        action_input.currentIndex.return_value = 0
        panel.QtWidgets.QComboBox.side_effect = [revision_input, action_input]

        panel.show_revisions_dialog()

        panel.checkout_selected_revision.assert_called_once_with()
        panel.browser_tree.setCurrentItem.assert_not_called()
        panel.update_context_actions.assert_called_once_with()

    def test_add_checkout_file_shows_server_error(self):
        panel = object.__new__(PLMPanel)
        panel.active_checkout_dir = object()
        panel.active_checkout_id = Mock(return_value=220)
        panel.selected_revision = Mock(return_value={"id": 165})
        panel.set_status = Mock()
        panel.widget = object()
        panel.QtWidgets = Mock()
        panel.QtWidgets.QMessageBox.Yes = 1
        panel.QtWidgets.QMessageBox.No = 2
        panel.QtWidgets.QMessageBox.question.return_value = 1
        client = Mock()
        client.add_checkout_file.side_effect = ConflictError(409, "Teil konnte nicht hinzugefügt werden.")
        panel.client = Mock(return_value=client)

        panel.add_selected_file_to_active_checkout()

        client.add_checkout_file.assert_called_once_with(220, 165)
        panel.QtWidgets.QMessageBox.warning.assert_called_once_with(
            panel.widget,
            "Teil hinzufügen fehlgeschlagen",
            "Teil konnte nicht hinzugefügt werden.",
        )

    def test_save_slicer_settings_imports_and_updates_config(self):
        with (
            patch("freecad_plm_addon.config.set_slicer_kind") as set_kind,
            patch("freecad_plm_addon.config.set_slicer_executable") as set_executable,
            patch("freecad_plm_addon.config.set_slicer_extra_args") as set_extra_args,
        ):
            save_slicer_settings("bambu", "", "[]")

        set_kind.assert_called_once_with("bambu")
        set_executable.assert_called_once_with("")
        set_extra_args.assert_called_once_with("[]")

    def test_new_part_filename_is_safe_and_keeps_fcstd_suffix(self):
        self.assertEqual(new_part_filename("Klebeschale"), "Klebeschale.FCStd")
        self.assertEqual(new_part_filename("Große Schale / links"), "Große_Schale_links.FCStd")
        self.assertEqual(new_part_filename("Deckel.FCStd"), "Deckel.FCStd")
        self.assertEqual(new_part_filename(""), "Neues_Teil.FCStd")

    def test_checkout_file_label_includes_part_and_revision(self):
        self.assertEqual(
            checkout_file_label(
                {
                    "path": "Box.FCStd",
                    "part_number": "P-002",
                    "revision_code": "R0003",
                }
            ),
            "Box.FCStd (P-002 · R0003)",
        )

    def test_checkin_completed_uses_checkout_status(self):
        self.assertTrue(checkin_completed({"checkout": {"status": "completed"}}))
        self.assertFalse(checkin_completed({"checkout": {"status": "active"}}))

    def test_project_label_prefers_code_and_name(self):
        self.assertEqual(
            project_label({"code": "PRJ", "name": "Demo Project"}),
            "PRJ · Demo Project",
        )

    def test_project_label_falls_back_to_id(self):
        self.assertEqual(project_label({"id": 7}), "Projekt 7")

    def test_project_edit_payload_trims_and_uppercases_code(self):
        self.assertEqual(
            project_edit_payload(
                {
                    "code": " prj ",
                    "name": " Demo ",
                    "status": " order ",
                    "project_date": " 2026-07-08 ",
                    "description": " Test ",
                }
            ),
            {
                "code": "PRJ",
                "name": "Demo",
                "status": "order",
                "project_date": "2026-07-08",
                "description": "Test",
            },
        )

    def test_project_import_result_text_summarizes_import(self):
        self.assertEqual(
            project_import_result_text(
                {
                    "snapshot": {"name": "Initial"},
                    "import_summary": {
                        "created_parts": 2,
                        "created_revisions": 3,
                        "reused_revisions": 1,
                        "files": [{"path": "A.FCStd"}, {"path": "B.FCStd"}],
                    },
                }
            ),
            "Import abgeschlossen: Initial (2 Datei(en), 2 neue Teile, "
            "3 neue Revisionen, 1 wiederverwendet).",
        )

    def test_import_checkout_candidates_uses_snapshot_entries(self):
        self.assertEqual(
            import_checkout_candidates(
                {
                    "snapshot": {
                        "id": 9,
                        "entries": [
                            {
                                "path": "Assembly.FCStd",
                                "revision_id": 17,
                                "part_id": 5,
                                "part_number": "A-001",
                                "part_name": "Assembly",
                                "part_category": "assembly",
                            }
                        ],
                    }
                }
            ),
            [
                {
                    "label": "Assembly.FCStd (A-001 - Assembly) [assembly]",
                    "path": "Assembly.FCStd",
                    "revision_id": 17,
                    "snapshot_id": 9,
                    "part_id": 5,
                    "part_number": "A-001",
                    "part_name": "Assembly",
                    "part_category": "assembly",
                }
            ],
        )

    def test_import_checkout_candidates_excludes_external_cad_roots(self):
        result = {
            "snapshot": {
                "id": 9,
                "entries": [
                    {
                        "path": "Vendor.step",
                        "file_format": "step",
                        "revision_id": 18,
                    },
                    {
                        "path": "Mesh.stl",
                        "file_format": "stl",
                        "revision_id": 19,
                    },
                ],
            }
        }

        self.assertEqual(import_checkout_candidates(result), [])

    def test_import_followup_explains_external_cad_revisions(self):
        result = {
            "snapshot": {
                "entries": [
                    {"path": "Vendor.step", "file_format": "step"},
                    {"path": "Mesh.stl", "file_format": "stl"},
                ]
            }
        }

        self.assertEqual(
            import_checkout_followup_text(result),
            "2 STEP-/STL-Revisionen importiert. Diese Austauschmodelle können "
            "in der Revisionsliste schreibgeschützt geöffnet werden.",
        )

    def test_connection_label(self):
        self.assertEqual(connection_label("https://plm.lan.schumbi.de"), "Verbunden mit plm.lan.schumbi.de")
        self.assertEqual(connection_label(""), "Nicht verbunden.")

    def test_checkout_project_code_uses_nested_project(self):
        self.assertEqual(
            checkout_project_code({"project": {"id": 3, "code": "PRJ"}}),
            "PRJ",
        )

    def test_checkout_project_code_falls_back_to_project_id(self):
        self.assertEqual(
            checkout_project_code({"project_id": 3}),
            "project-3",
        )

    def test_checkout_label_includes_project_part_and_revision(self):
        self.assertEqual(
            checkout_label(
                {
                    "id": 42,
                    "project": {"code": "PRJ"},
                    "part": {"number": "A-001"},
                    "revision": {"revision_code": "R0001"},
                }
            ),
            "Checkout 42 - PRJ, A-001, Revision R0001",
        )

    def test_active_checkout_revision_id_uses_nested_revision(self):
        self.assertEqual(
            active_checkout_revision_id({"revision": {"id": 17}}),
            17,
        )

    def test_active_checkout_revision_id_uses_revision_id_or_base_revision_id(self):
        self.assertEqual(active_checkout_revision_id({"revision_id": 18}), 18)
        self.assertEqual(active_checkout_revision_id({"base_revision_id": 19}), 19)

    def test_checkout_guard_allows_checkout_without_active_checkout(self):
        self.assertEqual(checkout_guard_action(None, {"id": 7}), "checkout")

    def test_checkout_guard_detects_same_checkout(self):
        self.assertEqual(
            checkout_guard_action({"revision": {"id": 7}}, {"id": 7}),
            "same_checkout",
        )

    def test_checkout_guard_blocks_other_checkout(self):
        self.assertEqual(
            checkout_guard_action({"revision_id": 8}, {"id": 7}),
            "blocked_by_other_checkout",
        )

    def test_checkout_guard_requires_revision_id(self):
        self.assertEqual(checkout_guard_action({"revision_id": 8}, {}), "missing_revision")

    def test_checkout_visual_state_distinguishes_local_server_and_error(self):
        checkout = {"id": 7}

        self.assertEqual(checkout_visual_state(None, 7), "none")
        self.assertEqual(checkout_visual_state(checkout, 7), "local")
        self.assertEqual(checkout_visual_state(checkout, 8), "server")
        self.assertEqual(checkout_visual_state(checkout, 7, error=True), "error")

    def test_checkout_can_cancel_requires_server_checkout_id(self):
        self.assertTrue(checkout_can_cancel({"id": 7}))
        self.assertFalse(checkout_can_cancel({}))
        self.assertFalse(checkout_can_cancel(None))

    def test_checkout_primary_button_is_always_checkin(self):
        self.assertEqual(checkout_primary_button_action(True), "checkin")
        self.assertEqual(checkout_primary_button_action(False), "checkin")

    def test_active_checkout_primary_action_always_checks_in(self):
        panel = object.__new__(PLMPanel)
        panel.active_checkout_has_changes = Mock(return_value=False)
        panel.checkin_active_checkout = Mock()
        panel.cancel_active_checkout = Mock()

        panel.run_active_checkout_primary_action()

        panel.checkin_active_checkout.assert_called_once_with()
        panel.cancel_active_checkout.assert_not_called()

    def test_cancel_server_checkout_does_not_require_local_metadata(self):
        panel = object.__new__(PLMPanel)
        panel.active_checkout = None
        panel.active_checkout_dir = None
        panel.active_checkout_root_path = None
        panel.checkout_document_names = []
        panel.checkout_errors = {92: "Checkout-Metadaten sind veraltet."}
        panel.set_status = Mock()
        panel.refresh_active_checkouts = Mock()
        client = Mock()
        panel.client = Mock(return_value=client)

        panel.cancel_checkout({"id": 92}, confirm=False)

        client.cancel_checkout.assert_called_once_with(92)
        panel.refresh_active_checkouts.assert_called_once_with()
        self.assertNotIn(92, panel.checkout_errors)
        panel.set_status.assert_called_with("Checkout verworfen.")

    def test_context_primary_action_matches_tree_context(self):
        fcstd_revision = {"id": 10, "file_format": "fcstd"}
        stl_revision = {"id": 11, "file_format": "stl"}
        checkout = {"id": 7}

        self.assertEqual(context_primary_action(None), "import_project")
        self.assertEqual(context_primary_action("project"), "new_part")
        self.assertEqual(context_primary_action("part"), "edit_part")
        self.assertEqual(context_primary_action("checkout_error"), "refresh")
        self.assertEqual(
            context_primary_action("revision", fcstd_revision),
            "checkout",
        )
        self.assertEqual(
            context_primary_action("revision", stl_revision),
            "open_readonly",
        )
        self.assertEqual(
            context_primary_action("revision", fcstd_revision, checkout, 8),
            "reopen_checkout",
        )
        self.assertEqual(
            context_primary_action("revision", fcstd_revision, checkout, 7),
            "checkin",
        )

    def test_project_context_actions_offer_project_documents(self):
        panel = object.__new__(PLMPanel)
        panel.browser_tree = Mock()
        panel.browser_tree.currentItem.return_value = Mock()
        panel.tree_item_kind = Mock(return_value="project")
        panel.selected_project = Mock(return_value={"id": 7, "code": "PRJ"})
        panel.selected_part = Mock(return_value=None)
        panel.selected_revision = Mock(return_value=None)
        panel.selected_tree_checkout = Mock(return_value=None)
        panel.active_checkout_id = Mock(return_value=None)
        panel.server_url = Mock()
        panel.server_url.text.return_value = ""
        panel.api_token = Mock()
        panel.api_token.text.return_value = ""
        panel.set_context_actions = Mock()

        panel.update_context_actions()

        more = panel.set_context_actions.call_args.args[3]
        callbacks = dict(more)
        self.assertIn("Projektdateien", callbacks)
        self.assertIs(
            callbacks["Projektdateien"].__func__,
            panel.open_project_documents_dialog.__func__,
        )
        labels = [label for label, _callback in more]
        self.assertLess(labels.index("Projektdateien"), labels.index("Projekt bearbeiten"))

    def test_project_files_is_in_browser_context_menu_priority(self):
        panel = object.__new__(PLMPanel)
        item = Mock()
        position = Mock()
        panel.QtWidgets = Mock()
        menu = panel.QtWidgets.QMenu.return_value
        panel.browser_tree = Mock()
        panel.browser_tree.itemAt.return_value = item
        panel.tree_item_kind = Mock(return_value="project")
        panel.selected_revision = Mock(return_value=None)
        panel.update_context_actions = Mock()
        panel.context_primary_label = "Neues Teil"
        panel.context_primary_callback = Mock()
        panel.context_more_actions = [
            ("Projektdateien", Mock()),
            ("Projekt bearbeiten", Mock()),
            ("Projekt importieren", Mock()),
            ("FCStd-Hauptdatei festlegen", Mock()),
            ("Lokale FCStd hinzufügen", Mock()),
        ]

        panel.show_browser_context_menu(position)

        labels = [call.args[0] for call in menu.addAction.call_args_list]
        self.assertIn("Projektdateien", labels)
        self.assertLess(labels.index("Projektdateien"), labels.index("Projekt bearbeiten"))

    def test_checkout_display_name_uses_path_name(self):
        self.assertEqual(
            checkout_display_name("/home/ralf/FreeCAD-PLM/checkout/Box.FCStd"),
            "Box.FCStd",
        )

    def test_print_freecad_console_without_freecad_is_noop(self):
        print_freecad_console("Test")

    def test_print_freecad_console_prefixes_messages(self):
        messages = []
        fake_freecad = types.SimpleNamespace(
            Console=types.SimpleNamespace(PrintMessage=messages.append)
        )
        previous = sys.modules.get("FreeCAD")
        sys.modules["FreeCAD"] = fake_freecad
        try:
            print_freecad_console("Test")
        finally:
            if previous is None:
                sys.modules.pop("FreeCAD", None)
            else:
                sys.modules["FreeCAD"] = previous

        self.assertEqual(messages, ["[FreeCAD-PLM] Test\n"])

    def test_compact_revision_summary_shows_primary_fields(self):
        self.assertEqual(
            compact_revision_summary(
                {
                    "revision_code": "R0001",
                    "status": "Entwurf",
                    "filename": "Box.FCStd",
                    "created_at": "2026-07-10T12:00:00Z",
                    "id": 7,
                }
            ),
            "R0001 · Entwurf · FCStd · Box.FCStd · 2026-07-10",
        )

    def test_checkin_result_text_reports_root_and_revision_count(self):
        self.assertEqual(
            checkin_result_text(
                {
                    "revision": {"id": 20},
                    "revisions": [
                        {"path": "Root.FCStd", "revision": {"id": 20}},
                        {"path": "Box.FCStd", "revision": {"id": 21}},
                    ],
                }
            ),
            "Neue Root-Revision: 20. Neue Revisionen: 2.",
        )

    def test_checkin_result_text_handles_referenced_only_checkin(self):
        self.assertEqual(
            checkin_result_text(
                {
                    "revision": None,
                    "revisions": [
                        {"path": "Box.FCStd", "revision": {"id": 21}},
                    ],
                }
            ),
            "Neue Revision: 1.",
        )

    def test_checkin_result_text_reports_ignored_files(self):
        self.assertEqual(
            checkin_result_text(
                {
                    "revision": None,
                    "revisions": [],
                    "ignored_files": [
                        {"path": "Druck.FCStd", "reason": "no_model_change"},
                    ],
                }
            ),
            "Ignoriert: 1.",
        )

    def test_checkin_result_text_reports_revisions_and_ignored_files(self):
        self.assertEqual(
            checkin_result_text(
                {
                    "revision": None,
                    "revisions": [
                        {"path": "Box.FCStd", "revision": {"id": 21}},
                    ],
                    "ignored_files": [
                        {"path": "Deckel.FCStd", "reason": "no_model_change"},
                    ],
                }
            ),
            "Neue Revision: 1. Ignoriert: 1.",
        )

    def test_checkin_created_revision_count_uses_revisions_list(self):
        self.assertEqual(
            checkin_created_revision_count(
                {
                    "revision": None,
                    "revisions": [
                        {"path": "Box.FCStd", "revision": {"id": 21}},
                    ],
                    "ignored_files": [],
                }
            ),
            1,
        )

    def test_checkin_created_revision_count_handles_ignored_only_response(self):
        self.assertEqual(
            checkin_created_revision_count(
                {
                    "revision": None,
                    "revisions": [],
                    "ignored_files": [
                        {"path": "Druck.FCStd", "reason": "no_model_change"},
                    ],
                }
            ),
            0,
        )

    def test_checkin_conflict_text_explains_stale_checkout(self):
        text = checkin_conflict_text(
            ConflictError(
                409,
                "PLMRevision in der FCStd-Datei ist R0002, erwartet wird R0003.",
            )
        )

        self.assertIn("Check-in-Konflikt", text)
        self.assertIn("Checkout neu laden oder abbrechen", text)
        self.assertIn("erwartet wird R0003", text)

    def test_workspace_browse_start_accepts_hidden_dot_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            hidden = Path(tmp) / ".freecad"
            hidden.mkdir()
            child = hidden / "projects"
            child.mkdir()

            self.assertEqual(workspace_browse_start(str(hidden)), hidden)
            self.assertEqual(
                workspace_browse_start(str(child / "missing")),
                child,
            )

    def test_workspace_directory_dialog_shows_hidden_folders(self):
        dialog = Mock()
        QFileDialog = Mock(return_value=dialog)
        QFileDialog.Directory = 1
        QFileDialog.ShowDirsOnly = 2
        QFileDialog.DontUseNativeDialog = 4
        QtWidgets = types.SimpleNamespace(QFileDialog=QFileDialog)
        QtCore = types.SimpleNamespace(
            QDir=types.SimpleNamespace(Hidden=8, Dirs=16, AllDirs=32)
        )

        result = workspace_directory_dialog(
            QtWidgets, QtCore, "parent", Path("/tmp/.freecad")
        )

        self.assertIs(result, dialog)
        QFileDialog.assert_called_once_with(
            "parent", "Arbeitsordner wählen", "/tmp/.freecad"
        )
        dialog.setOption.assert_any_call(2, True)
        dialog.setOption.assert_any_call(4, True)
        dialog.setFilter.assert_called_once_with(8 | 16 | 32)

    def test_unchanged_checkout_text_includes_saved_count(self):
        self.assertEqual(
            unchanged_checkout_text(saved_count=2),
            "Keine modellrelevanten Änderungen; Checkout bleibt aktiv. Gespeichert: 2.",
        )

    def test_part_label_uses_number_name_and_status(self):
        self.assertEqual(
            part_label({"number": "P-100", "name": "Bracket", "status": "draft"}),
            "P-100 · Bracket [Entwurf]",
        )

    def test_part_label_accepts_alternate_api_fields(self):
        self.assertEqual(
            part_label({"part_number": "P-200", "title": "Housing", "release_status": "released"}),
            "P-200 · Housing [Freigegeben]",
        )

    def test_part_label_falls_back_to_id(self):
        self.assertEqual(part_label({"id": 9}), "Teil 9")

    def test_part_edit_payload_trims_supported_fields(self):
        self.assertEqual(
            part_edit_payload(
                {
                    "name": " Halter ",
                    "description": " Test ",
                    "material": " PLA ",
                    "supplier": " intern ",
                    "tags": " demo, addon ",
                    "category": " assembly ",
                    "is_archived": True,
                }
            ),
            {
                "name": "Halter",
                "description": "Test",
                "material": "PLA",
                "supplier": "intern",
                "tags": "demo, addon",
                "category": "assembly",
                "is_archived": True,
            },
        )

    def test_part_edit_payload_can_include_number_for_create(self):
        self.assertEqual(
            part_edit_payload(
                {"number": " A-001 ", "name": " Baugruppe ", "category": "assembly"},
                include_number=True,
            )["number"],
            "A-001",
        )

    def test_revision_label_uses_revision_status_filename_and_date(self):
        self.assertEqual(
            revision_label(
                {
                    "revision": "A",
                    "status": "released",
                    "original_filename": "part.FCStd",
                    "created_at": "2026-07-06T09:30:00Z",
                }
            ),
            "A · Freigegeben · FCStd · part.FCStd · 2026-07-06",
        )

    def test_revision_label_falls_back_to_id(self):
        self.assertEqual(revision_label({"id": 11}), "Revision 11")

    def test_only_fcstd_revision_is_checkout_editable(self):
        self.assertTrue(revision_is_checkout_editable({"file_format": "fcstd"}))
        self.assertTrue(revision_is_checkout_editable({"filename": "Part.FCStd"}))
        self.assertFalse(revision_is_checkout_editable({"file_format": "step"}))
        self.assertFalse(revision_is_checkout_editable({"file_format": "stl"}))

    def test_revision_primary_action_checks_out_editable_fcstd(self):
        self.assertEqual(
            revision_primary_action({"id": 1, "file_format": "fcstd"}),
            "checkout",
        )
        self.assertEqual(
            revision_primary_action({"id": 2, "file_format": "step"}),
            "open_readonly",
        )
        self.assertEqual(
            revision_primary_action({"id": 3, "file_format": "stl"}),
            "open_readonly",
        )
        self.assertEqual(revision_primary_action({"file_format": "stl"}), "missing_revision")

    def test_revision_workflow_hint_explains_double_click(self):
        self.assertEqual(
            revision_workflow_hint({"id": 1, "file_format": "fcstd"}),
            "FCStd: bearbeitbar · Doppelklick startet den Checkout",
        )
        self.assertEqual(
            revision_workflow_hint({"id": 2, "file_format": "stl"}),
            "STL: Austauschmodell · Doppelklick öffnet schreibgeschützt",
        )

    def test_open_selected_revision_checks_out_fcstd(self):
        panel = object.__new__(PLMPanel)
        panel.selected_revision = Mock(return_value={"id": 1, "file_format": "fcstd"})
        panel.checkout_selected_revision = Mock()
        panel.open_selected_revision_readonly = Mock()

        panel.open_selected_revision()

        panel.checkout_selected_revision.assert_called_once_with()
        panel.open_selected_revision_readonly.assert_not_called()

    def test_open_selected_revision_opens_step_read_only(self):
        panel = object.__new__(PLMPanel)
        panel.selected_revision = Mock(return_value={"id": 2, "file_format": "step"})
        panel.checkout_selected_revision = Mock()
        panel.open_selected_revision_readonly = Mock()

        panel.open_selected_revision()

        panel.open_selected_revision_readonly.assert_called_once_with()
        panel.checkout_selected_revision.assert_not_called()

    def test_browser_double_click_uses_format_primary_action(self):
        panel = object.__new__(PLMPanel)
        item = Mock()
        panel.tree_item_kind = Mock(return_value="revision")
        panel.selected_tree_checkout = Mock(return_value=None)
        panel.active_checkout_id = Mock(return_value=None)
        panel.tree_item_checkout_error = Mock(return_value="")
        panel.open_selected_revision = Mock()
        panel.open_selected_revision_readonly = Mock()

        panel.browser_item_double_clicked(item)

        panel.open_selected_revision.assert_called_once_with()
        panel.open_selected_revision_readonly.assert_not_called()

    def test_revisions_from_part_detail_accepts_wrapped_part(self):
        revisions = [{"id": 1}, {"id": 2}]

        self.assertEqual(revisions_from_part_detail({"part": {"revisions": revisions}}), revisions)

    def test_revisions_from_part_detail_accepts_api_part_response(self):
        revisions = [{"id": 4}]

        self.assertEqual(
            revisions_from_part_detail({"part": {"id": 8}, "revisions": revisions}),
            revisions,
        )

    def test_revisions_from_part_detail_accepts_plain_part(self):
        revisions = [{"id": 3}]

        self.assertEqual(revisions_from_part_detail({"revision_set": revisions}), revisions)

    def test_format_bytes(self):
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(2 * 1024 * 1024), "2.0 MB")

    def test_revision_overview_text_includes_api_fields_without_metadata(self):
        details = revision_overview_text(
            {
                "id": 11,
                "revision_code": "R0001",
                "status": "draft",
                "original_filename": "part.FCStd",
                "size_bytes": 1536,
                "sha256": "abc123",
                "created_at": "2026-07-06T09:30:00Z",
                "download_url": "https://plm.example/api/revisions/11/file/",
                "extracted_metadata": {"Label": "Part"},
            }
        )

        self.assertIn("Revision: R0001", details)
        self.assertIn("Datei: part.FCStd", details)
        self.assertIn("Groesse: 1.5 KB", details)
        self.assertIn("SHA-256: abc123", details)
        self.assertIn("Download-URL: https://plm.example/api/revisions/11/file/", details)
        self.assertNotIn('"Label": "Part"', details)

    def test_revision_notes_text(self):
        self.assertEqual(revision_notes_text({"notes": "Initial import"}), "Initial import")
        self.assertEqual(revision_notes_text({}), "Keine Notizen vorhanden.")

    def test_revision_notes_payload_trims_notes(self):
        self.assertEqual(
            revision_notes_payload("  Vor Montage prüfen.  "),
            {"notes": "Vor Montage prüfen."},
        )

    def test_revision_technical_text_contains_metadata(self):
        self.assertIn('"Label": "Part"', revision_technical_text({"extracted_metadata": {"Label": "Part"}}))

    def test_annotation_label(self):
        self.assertEqual(
            annotation_label(
                {
                    "object_name": "Body",
                    "subelement": "Face1",
                    "status": "open",
                    "created_by": "ralf",
                    "created_at": "2026-07-06T10:00:00Z",
                    "text": "Kante prüfen",
                }
            ),
            "Body.Face1 · [Offen] · ralf 06.07.2026 · Kante prüfen",
        )

    def test_annotation_update_payload_trims_text_and_sets_status(self):
        self.assertEqual(
            annotation_update_payload(text=" erledigt ", status="resolved"),
            {"text": "erledigt", "status": "resolved"},
        )

    def test_annotation_update_payload_allows_status_only(self):
        self.assertEqual(
            annotation_update_payload(status="open"),
            {"status": "open"},
        )

    def test_annotation_create_payload_ignores_qt_clicked_bool(self):
        self.assertEqual(
            annotation_create_payload(7, " Prüfen ", False, ""),
            {
                "revision_id": 7,
                "text": "Prüfen",
                "object_name": "",
                "subelement": "",
            },
        )

    def test_annotation_matches_filter(self):
        open_revision_annotation = {"status": "open", "revision_id": 7}
        resolved_part_annotation = {"status": "resolved", "revision_id": None}

        self.assertTrue(annotation_matches_filter(open_revision_annotation, "all", 7))
        self.assertTrue(annotation_matches_filter(open_revision_annotation, "open", 7))
        self.assertFalse(annotation_matches_filter(open_revision_annotation, "resolved", 7))
        self.assertTrue(annotation_matches_filter(open_revision_annotation, "revision", 7))
        self.assertFalse(annotation_matches_filter(open_revision_annotation, "part", 7))
        self.assertTrue(annotation_matches_filter(resolved_part_annotation, "part", 7))
        self.assertFalse(annotation_matches_filter(resolved_part_annotation, "open", 7))

    def test_annotations_for_revision_includes_general_and_matching_annotations(self):
        annotations = [
            {"id": 1, "revision_id": None},
            {"id": 2, "revision_id": 7},
            {"id": 3, "revision_id": 8},
        ]

        self.assertEqual(
            annotations_for_revision(annotations, 7),
            [{"id": 1, "revision_id": None}, {"id": 2, "revision_id": 7}],
        )


    def test_document_candidate_labels_and_upload_warning(self):
        self.assertEqual(
            document_candidate_status_label({"status": "new"}), "Neu"
        )
        self.assertEqual(
            document_candidate_status_label({"status": "changed"}), "Geändert"
        )
        self.assertEqual(
            document_candidate_status_label({"status": "deleted"}), "lokal entfernt"
        )
        self.assertEqual(
            document_candidate_label(
                {"path": "fonts/Logo.ttf", "status": "changed"}, "2.0 KB"
            ),
            "fonts/Logo.ttf · Geändert · 2.0 KB",
        )
        warning = document_upload_warning_text()
        self.assertIn("sofort projektweit sichtbar", warning)
        self.assertIn("nicht rückgängig", warning)
        self.assertIn("abgelöst", warning)
        result = document_upload_result_text([{"path": "a.pdf"}], [{"path": "b.pdf"}])
        self.assertIn("1 übertragen, 1 ausstehend", result)
        self.assertIn("Wiederholung ist sicher", result)
        self.assertIn("nicht doppelt versioniert", result)

    def test_checkout_has_changes_detects_new_project_file(self):
        from freecad_plm_addon.workspace import (
            build_checkout_metadata,
            sha256_file,
            write_checkout_metadata,
            write_manifest,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            part = root / "files" / "part.step"
            part.parent.mkdir()
            part.write_bytes(b"part")
            manifest = {
                "files": [
                    {
                        "path": "part.step",
                        "revision_id": 10,
                        "file_format": "step",
                        "sha256": sha256_file(part),
                        "is_root": True,
                    }
                ],
                "documents_pinned": True,
                "documents": [],
            }
            write_manifest(root, manifest)
            metadata = build_checkout_metadata(manifest, root)
            write_checkout_metadata(root, metadata)
            self.assertFalse(checkout_has_changes(manifest, metadata, root))
            (root / "files" / "notes.pdf").write_bytes(b"%PDF")
            self.assertTrue(checkout_has_changes(manifest, metadata, root))


if __name__ == "__main__":
    unittest.main()


class ErrorMessageTests(unittest.TestCase):
    def _panel(self):
        from freecad_plm_addon.errors import AuthenticationError, ConflictError

        panel = object.__new__(PLMPanel)
        panel.set_status = Mock()
        panel.show_connection_settings_dialog = Mock()
        panel.refresh_active_checkouts = Mock()
        panel.refresh_projects_background = Mock()
        return panel, AuthenticationError, ConflictError

    def test_authentication_error_offers_settings_action(self):
        panel, AuthenticationError, _ = self._panel()
        panel.handle_plm_error(AuthenticationError(401, "API-Token erforderlich"), "Projekte")

        args, kwargs = panel.set_status.call_args
        self.assertIn("Token", args[0])
        self.assertEqual(kwargs["level"], "error")
        self.assertEqual(kwargs["action_label"], "Einstellungen öffnen")
        kwargs["action"]()
        panel.show_connection_settings_dialog.assert_called_once_with()

    def test_conflict_error_offers_checkout_refresh(self):
        panel, _, ConflictError = self._panel()
        panel.handle_plm_error(ConflictError(409, "Checkout aktiv"))

        _args, kwargs = panel.set_status.call_args
        self.assertEqual(kwargs["action_label"], "Checkouts aktualisieren")

    def test_timeout_offers_retry(self):
        panel, _, _ = self._panel()
        panel.handle_plm_error(TimeoutError("timed out"), "Projekte")

        args, kwargs = panel.set_status.call_args
        self.assertIn("nicht erreichbar", args[0])
        self.assertEqual(kwargs["action_label"], "Erneut versuchen")
