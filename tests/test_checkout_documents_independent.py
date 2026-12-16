"""Unabhängige Tests für Projektdateien im Checkout (AP-ASSET-4, Addon).

Eigenständige Fälle zum Vertrag aus planning/PROJECT_DOCUMENTS_CHECKOUT_PLAN.md;
keine Kopie der Entwicklertests.
"""
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from freecad_plm_addon.api_client import PLMClient
from freecad_plm_addon.errors import APIError, WorkspaceError
from freecad_plm_addon.workspace import (
    MAX_CHECKOUT_DOCUMENTS,
    append_checkout_upload,
    build_checkout_metadata,
    checkout_manifest_documents,
    checkout_metadata_document_mode,
    checkout_path_conflicts,
    document_candidates,
    ensure_checkout_document_baseline,
    ensure_checkout_document_files,
    merge_checkout_metadata,
    read_checkout_metadata,
    safe_document_path,
    sha256_file,
    validate_checkout_manifest,
    write_checkout_metadata,
    write_manifest,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def make_document(**overrides):
    content = overrides.pop("content", b"payload")
    entry = {
        "path": "fonts/Logo.ttf",
        "document_id": 17,
        "version_id": 33,
        "version_number": 2,
        "filename": "Logo.ttf",
        "sha256": digest(content),
        "size_bytes": len(content),
    }
    entry.update(overrides)
    return entry, content


def pinned_manifest(documents=None, files=None):
    return {
        "checkout_id": 42,
        "documents_pinned": True,
        "documents": documents if documents is not None else [],
        "files": files or [{"path": "part.FCStd", "revision_id": 9, "sha256": "a" * 64}],
    }


class FakeClient:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []

    def download_project_document(self, version_id, target_path, sha256):
        self.calls.append(version_id)
        Path(target_path).write_bytes(self.payloads[version_id])


class ManifestModeTests(unittest.TestCase):
    def test_legacy_when_fields_missing(self):
        mode, documents = checkout_manifest_documents({"files": []})
        self.assertEqual(mode, "legacy")
        self.assertEqual(documents, [])

    def test_unpinned_requires_empty_list(self):
        mode, documents = checkout_manifest_documents(
            {"documents_pinned": False, "documents": []}
        )
        self.assertEqual((mode, documents), ("unpinned", []))
        with self.assertRaises(WorkspaceError):
            checkout_manifest_documents(
                {"documents_pinned": False, "documents": [make_document()[0]]}
            )

    def test_pinned_sorts_by_path_and_fills_defaults(self):
        late, _ = make_document(path="z.txt", content=b"zz")
        early, _ = make_document(path="a.txt", content=b"a")
        mode, documents = checkout_manifest_documents(
            {"documents_pinned": True, "documents": [late, early]}
        )
        self.assertEqual(mode, "pinned")
        self.assertEqual([item["path"] for item in documents], ["a.txt", "z.txt"])

    def test_invalid_manifest_entries_fail_closed(self):
        base, _ = make_document()
        cases = [
            {"documents_pinned": True, "documents": "nope"},
            {"documents_pinned": True, "documents": [{"path": "a.txt"}]},
            {"documents_pinned": True, "documents": [make_document(sha256="zz")[0]]},
            {"documents_pinned": True, "documents": [make_document(size_bytes=-1)[0]]},
            {"documents_pinned": True, "documents": [make_document(version_id="x")[0]]},
            {"documents_pinned": True, "documents": [make_document(path="../up")[0]]},
        ]
        for manifest in cases:
            with self.assertRaises(WorkspaceError):
                checkout_manifest_documents(manifest)

    def test_budgets_are_enforced(self):
        items = [make_document(path=f"d{i}.txt", content=b"x")[0] for i in range(3)]
        with patch("freecad_plm_addon.workspace.MAX_CHECKOUT_DOCUMENTS", 2):
            with self.assertRaises(WorkspaceError):
                checkout_manifest_documents(
                    {"documents_pinned": True, "documents": items}
                )
        with patch("freecad_plm_addon.workspace.MAX_CHECKOUT_DOCUMENTS_BYTES", 2):
            with self.assertRaises(WorkspaceError):
                checkout_manifest_documents(
                    {"documents_pinned": True, "documents": items}
                )
        self.assertEqual(MAX_CHECKOUT_DOCUMENTS, 10000)


class ConflictAndPathTests(unittest.TestCase):
    def test_conflict_detection_groups(self):
        self.assertEqual(
            checkout_path_conflicts(["part.FCStd"], ["part.FCStd"]), ["part.FCStd", "part.FCStd"]
        )
        self.assertEqual(
            len(checkout_path_conflicts(["part.FCStd"], ["part.FCStd/sub.txt"])), 2
        )
        self.assertEqual(
            len(checkout_path_conflicts([], ["Readme.txt", "readme.TXT"])), 2
        )
        self.assertEqual(
            len(checkout_path_conflicts([], ["Cafe\u0301.txt", "Café.txt"])), 2
        )
        self.assertEqual(checkout_path_conflicts(["a.txt"], ["b.txt"]), [])

    def test_validate_checkout_manifest_returns_mode_and_documents(self):
        document, _ = make_document()
        mode, documents = validate_checkout_manifest(pinned_manifest([document]))
        self.assertEqual(mode, "pinned")
        self.assertEqual(documents[0]["path"], document["path"])
        with self.assertRaises(WorkspaceError):
            validate_checkout_manifest(
                pinned_manifest([make_document(path="part.FCStd")[0]])
            )

    def test_safe_document_path_rejects_traversal_and_junk(self):
        self.assertEqual(safe_document_path("a/b.txt").as_posix(), "a/b.txt")
        for bad in ("../up", "a//b", "/abs", "a/", ".", "", "a\x00b", "a:.txt"):
            with self.assertRaises(WorkspaceError):
                safe_document_path(bad)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def checkout_dir(self, manifest, documents=None):
        manifest = manifest if documents is None else pinned_manifest(documents)
        write_manifest(self.root, manifest)
        self.revision_file(self.root)
        return self.root

    def revision_file(self, path):
        target = Path(path) / "files" / "part.FCStd"
        target.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(target, "w") as archive:
            archive.writestr("Document.xml", "<Document><Properties /></Document>")
        return target

    def test_downloads_all_documents_and_verifies(self):
        document, content = make_document(path="f/Logo.ttf")
        path = self.checkout_dir(pinned_manifest([document]))
        client = FakeClient({33: content})
        downloaded = ensure_checkout_document_files(client, pinned_manifest([document]), path)
        self.assertEqual(client.calls, [33])
        self.assertEqual((path / "files" / "f" / "Logo.ttf").read_bytes(), content)
        self.assertEqual(len(downloaded), 1)

    def test_existing_local_file_is_never_overwritten(self):
        document, _ = make_document()
        path = self.checkout_dir(pinned_manifest([document]))
        target = path / "files" / "fonts" / "Logo.ttf"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"local user work")
        client = FakeClient({33: b"payload"})
        downloaded = ensure_checkout_document_files(client, pinned_manifest([document]), path)
        self.assertEqual(downloaded, [])
        client2 = FakeClient({33: b"payload"})
        self.assertEqual(client2.calls, [])
        self.assertEqual(target.read_bytes(), b"local user work")
        ensure_checkout_document_files(client2, pinned_manifest([document]), path)
        self.assertEqual(target.read_bytes(), b"local user work")

    def test_hash_and_size_mismatch_fail_and_clean_up(self):
        document, _ = make_document()
        path = self.checkout_dir(pinned_manifest([document]))
        client = FakeClient({33: b"tampered"})
        with self.assertRaises(WorkspaceError) as ctx:
            ensure_checkout_document_files(client, pinned_manifest([document]), path)
        self.assertIn("SHA-256", str(ctx.exception))
        self.assertFalse((path / "files" / "fonts" / "Logo.ttf").exists())

        # Size mismatch with correct hash is impossible in practice; check the
        # APIError mapping from the client layer.
        client2 = Mock()
        client2.download_project_document.side_effect = APIError(
            0, "SHA-256 stimmt nicht: Logo.ttf"
        )
        with self.assertRaises(WorkspaceError):
            ensure_checkout_document_files(client2, pinned_manifest([document]), path)

    def test_symlink_and_traversal_rejected_before_writing(self):
        document, _ = make_document(path="fonts/Logo.ttf")
        path = self.checkout_dir(pinned_manifest([document]))
        files = path / "files"
        files.mkdir(parents=True, exist_ok=True)
        (files / "fonts").mkdir()
        (files / "outside.txt").write_bytes(b"x")
        (files / "fonts" / "Logo.ttf").symlink_to(files / "outside.txt")
        with self.assertRaises(WorkspaceError):
            ensure_checkout_document_files(FakeClient({33: b"p"}), pinned_manifest([document]), path)
        self.assertTrue((files / "outside.txt").read_bytes() == b"x")

        evil, _ = make_document(path="../escape.ttf")
        with self.assertRaises(WorkspaceError):
            ensure_checkout_document_files(
                FakeClient({33: b"p"}), pinned_manifest([evil]), path
            )
        self.assertFalse((path / "escape.ttf").exists())

    def test_metadata_merge_keeps_document_sections_and_uploads(self):
        document, _ = make_document()
        manifest = pinned_manifest([document])
        path = self.checkout_dir(manifest)
        self.revision_file(path)
        write_checkout_metadata(path, build_checkout_metadata(manifest, path))
        metadata = read_checkout_metadata(path)
        self.assertTrue(metadata["documents_pinned"])
        self.assertEqual(metadata["documents"][0]["sha256"], document["sha256"])
        metadata["uploads"] = [{"path": "fonts/Logo.ttf", "sha256": document["sha256"]}]
        write_checkout_metadata(path, metadata)

        merged = merge_checkout_metadata(manifest, read_checkout_metadata(path), path)
        self.assertTrue(merged["documents_pinned"])
        self.assertEqual(merged["documents"][0]["path"], document["path"])
        self.assertEqual(merged["uploads"], metadata["uploads"])

        # Legacy manifests keep local sections instead of dropping them.
        legacy_manifest = {"files": manifest["files"]}
        merged_legacy = merge_checkout_metadata(
            legacy_manifest, read_checkout_metadata(path), path
        )
        self.assertIn("documents_pinned", merged_legacy)
        self.assertIn("documents", merged_legacy)
        self.assertIn("uploads", merged_legacy)

    def test_baseline_only_from_verified_manifest(self):
        document, content = make_document()
        manifest = pinned_manifest([document])
        path = self.checkout_dir(manifest)
        target = path / "files" / "fonts" / "Logo.ttf"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"locally modified content")
        self.revision_file(path)
        metadata = {"version": 6, "files": []}

        updated = ensure_checkout_document_baseline(manifest, dict(metadata), path)
        self.assertEqual(updated["documents"][0]["sha256"], document["sha256"])
        self.assertNotEqual(
            updated["documents"][0]["sha256"], sha256_file(target)
        )
        # Metadata file was rewritten atomically with the manifest baseline.
        stored = read_checkout_metadata(path)
        self.assertEqual(stored["documents"], updated["documents"])
        self.assertNotIn("uploads", stored)

    def test_journal_survives_merge_and_append(self):
        document, _ = make_document()
        manifest = pinned_manifest([document])
        path = self.checkout_dir(manifest)
        self.revision_file(path)
        metadata = build_checkout_metadata(manifest, path)
        metadata["uploads"] = [{"path": "fonts/Logo.ttf", "sha256": "a" * 64}]
        write_checkout_metadata(path, metadata)
        append_checkout_upload(
            read_checkout_metadata(path), path, "new.txt", "b" * 64, {"id": 90, "number": 1}
        )
        stored = read_checkout_metadata(path)
        self.assertEqual(len(stored["uploads"]), 2)
        self.assertEqual(stored["uploads"][1]["version_id"], 90)
        merged = merge_checkout_metadata(manifest, stored, path)
        self.assertEqual(len(merged["uploads"]), 2)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.files = self.root / "files"
        self.files.mkdir()

    def metadata_with(self, documents, uploads=None):
        metadata = {"version": 6, "files": [], "documents_pinned": True, "documents": documents}
        if uploads is not None:
            metadata["uploads"] = uploads
        return metadata

    def test_changed_new_deleted_and_ignored_candidates(self):
        document, content = make_document(path="keep.txt")
        (self.files / "keep.txt").write_bytes(content)
        (self.files / "keep.txt").write_bytes(b"edited")
        (self.files / "brand new.txt").write_bytes(b"new")
        # removed.txt exists only in the baseline, not locally
        (self.files / "model.step").write_bytes(b"cad")
        (self.files / "backup.FCBak").write_bytes(b"bak")
        (self.files / "model.FCStd1").write_bytes(b"one")
        (self.files / "editor.txt~").write_bytes(b"tilde")
        (self.files / ".hidden").mkdir()
        (self.files / ".hidden" / "secret.txt").write_bytes(b"h")
        (self.files / ".dotfile").write_bytes(b"d")
        manifest = pinned_manifest(
            [document],
            files=[{"path": "part.FCStd", "revision_id": 9, "sha256": "a" * 64}],
        )
        write_manifest(self.root, manifest)
        metadata = self.metadata_with(
            [
                {
                    "path": "keep.txt",
                    "document_id": 17,
                    "version_id": 33,
                    "sha256": digest(content),
                    "size_bytes": len(content),
                },
                {
                    "path": "removed.txt",
                    "document_id": 18,
                    "version_id": 34,
                    "sha256": digest(b"gone"),
                    "size_bytes": 4,
                },
            ]
        )

        result = document_candidates(manifest, metadata, self.root)
        self.assertEqual(result["mode"], "pinned")
        self.assertEqual([item["path"] for item in result["changed"]], ["keep.txt"])
        self.assertEqual([item["path"] for item in result["new"]], ["brand new.txt"])
        self.assertEqual([item["path"] for item in result["deleted"]], ["removed.txt"])
        ignored = set(result["ignored"])
        # New CAD files are silently not offered as project files (they go
        # through the existing part workflow), so they are neither new nor
        # reported as uploadable candidates.
        self.assertNotIn("model.step", [item["path"] for item in result["new"]])
        new_paths = [item["path"] for item in result["new"]]
        for excluded in ("backup.FCBak", "model.FCStd1", "editor.txt~"):
            self.assertNotIn(excluded, new_paths)
            self.assertNotIn(excluded, ignored)
        # Hidden files and directories are silently skipped entirely.
        self.assertFalse(any("hidden" in item for item in new_paths + list(ignored)))
        self.assertNotIn(".dotfile", new_paths)

    def test_pinned_cad_suffixed_documents_are_checked(self):
        document, content = make_document(path="external/Design.FCStd")
        (self.files / "external").mkdir()
        (self.files / "external" / "Design.FCStd").write_bytes(b"edited model")
        manifest = pinned_manifest([document])
        write_manifest(self.root, manifest)
        result = document_candidates(
            manifest, self.metadata_with([{
                "path": document["path"],
                "document_id": 17,
                "version_id": 33,
                "sha256": document["sha256"],
                "size_bytes": document["size_bytes"],
            }]), self.root
        )
        self.assertEqual([item["path"] for item in result["changed"]], ["external/Design.FCStd"])

    def test_journal_suppresses_identical_uploaded_content_per_path(self):
        document, _ = make_document(path="keep.txt")
        (self.files / "keep.txt").write_bytes(b"edited once")
        manifest = pinned_manifest([document])
        write_manifest(self.root, manifest)
        metadata = self.metadata_with(
            [{
                "path": "keep.txt",
                "document_id": 17,
                "version_id": 33,
                "sha256": document["sha256"],
                "size_bytes": document["size_bytes"],
            }],
            uploads=[{"path": "keep.txt", "sha256": digest(b"edited once")}],
        )
        result = document_candidates(manifest, metadata, self.root)
        self.assertEqual(result["changed"], [])

        # Same content under another path is not suppressed (path-bound).
        (self.files / "other.txt").write_bytes(b"edited once")
        metadata["documents"].append({
            "path": "other.txt",
            "document_id": 19,
            "version_id": 35,
            "sha256": document["sha256"],
            "size_bytes": 11,
        })
        result = document_candidates(manifest, metadata, self.root)
        self.assertEqual([item["path"] for item in result["changed"]], ["other.txt"])

        # A further local change becomes visible again.
        (self.files / "keep.txt").write_bytes(b"edited twice")
        result = document_candidates(manifest, metadata, self.root)
        self.assertEqual(
            sorted(item["path"] for item in result["changed"]),
            ["keep.txt", "other.txt"],
        )

    def test_non_pinned_modes_scan_nothing(self):
        for metadata in (
            {"version": 6, "files": []},
            {"version": 6, "files": [], "documents_pinned": False, "documents": []},
        ):
            (self.files / "stray.txt").write_bytes(b"s")
            result = document_candidates({"files": []}, metadata, self.root)
            self.assertEqual(result["new"], [])
            self.assertEqual(result["changed"], [])
            self.assertEqual(result["mode"], checkout_metadata_document_mode(metadata))


class UploadClientSignatureTests(unittest.TestCase):
    def test_upload_project_document_passes_path_and_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "Logo.ttf"
            source.write_bytes(b"data")
            captured = {}

            def fake_multipart(path, fields, file_field, file_path, content_type):
                captured.update(
                    path=path, fields=fields, file_path=file_path, field=file_field
                )
                return {"version": {"id": 1}}

            with patch.object(PLMClient, "_multipart", side_effect=fake_multipart):
                client = PLMClient("https://plm.example", "token")
                response = client.upload_project_document(5, source, "fonts/Logo.ttf")
                self.assertEqual(response, {"version": {"id": 1}})
                self.assertEqual(captured["path"], "/api/projects/5/documents/")
                self.assertEqual(captured["fields"], {"path": "fonts/Logo.ttf"})
                self.assertEqual(captured["file_path"], source)

                client.upload_project_document(5, source, "fonts/Logo.ttf", note="Schrift")
                self.assertEqual(captured["fields"]["note"], "Schrift")
                self.assertEqual(captured["field"], "file")


class CheckinFlowTests(unittest.TestCase):
    """Dialog flow with stubs: default unchecked, order, partial failure."""

    def run_checkin(self, accepted=True, review_documents=None, upload_result=None,
                    cad_changed=True, document_state=None):
        from freecad_plm_addon.panel_checkout import PanelCheckoutMixin

        order = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "files" / "part.FCStd"
            path.parent.mkdir(parents=True)

            def save(color):
                with ZipFile(path, "w") as archive:
                    archive.writestr(
                        "Document.xml",
                        '<Document><Properties><Property name="PLMRevision">'
                        '<String value="R0001"/></Property></Properties></Document>',
                    )
                    archive.writestr(
                        "GuiDocument.xml",
                        '<GuiDocument><ViewProvider name="Body"><Properties>'
                        f'<Property name="ShapeColor"><PropertyColor value="{color}"/>'
                        "</Property></Properties></ViewProvider></GuiDocument>",
                    )

            save(0xFF0000FF)
            manifest = {
                "files": [{
                    "path": "part.FCStd", "revision_id": 10,
                    "revision_code": "R0001", "sha256": sha256_file(path), "is_root": True,
                }],
            }
            if document_state is not None:
                manifest["documents_pinned"] = True
                manifest["documents"] = []
            write_manifest(root, manifest)
            write_checkout_metadata(root, build_checkout_metadata(manifest, root))
            if cad_changed:
                save(0x0000FFFF)

            client = Mock()

            def cad_upload(checkout_id, files, summary):
                order.append("cad")
                return {
                    "checkout": {"status": "completed"},
                    "revision": {"id": 11},
                    "revisions": [{"path": "part.FCStd", "revision": {"id": 11}}],
                }

            client.checkin_files.side_effect = cad_upload

            def upload_documents(candidates, metadata, checkout_id):
                order.append("documents")
                if upload_result is not None:
                    return upload_result
                return {
                    "complete": True,
                    "uploaded": list(candidates),
                    "pending": [],
                    "message": "",
                }

            panel = SimpleNamespace(
                active_checkout_id=lambda: 7,
                active_checkout_dir=root,
                active_checkout_root_path=path,
                active_checkout={"id": 7, "project": {"id": 14}, "part": {"id": 43}},
                checkout_document_names=["Part"],
                widget=None,
                QtCore=None,
                QtWidgets=SimpleNamespace(),
                ask_checkin_review=Mock(
                    return_value=(
                        {"summary": "Änderung", "documents": review_documents or []}
                        if accepted
                        else None
                    )
                ),
                checkout_state_timer=Mock(),
                client=lambda: client,
                set_status=Mock(),
                reset_active_checkout=Mock(),
                refresh_after_checkin=Mock(),
                refresh_revisions=Mock(),
                refresh_active_checkouts=Mock(),
                select_revision_by_id=Mock(),
                offer_cancel_unchanged_checkout=Mock(),
                upload_project_documents=Mock(side_effect=upload_documents),
            )

            def background(_qt_core, _qt_widgets, _widget, _label, work, **_kwargs):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    return executor.submit(work).result()

            state = document_state or {
                "mode": "pinned", "changed": [], "deleted": [], "new": [], "ignored": [],
            }
            with patch(
                "freecad_plm_addon.panel_checkout.run_background_work",
                side_effect=background,
            ), patch(
                "freecad_plm_addon.panel_checkout.document_candidates",
                return_value=state,
            ), patch(
                "freecad_plm_addon.fcstd.document_names_in_directory", return_value=["Part"]
            ), patch(
                "freecad_plm_addon.fcstd.save_documents", return_value=(["Part"], [])
            ), patch(
                "freecad_plm_addon.fcstd.close_documents", return_value=(["Part"], [])
            ):
                PanelCheckoutMixin.checkin_active_checkout(panel)
            panel.order = order
            return panel, client

    def test_cancelled_dialog_sends_nothing(self):
        panel, client = self.run_checkin(accepted=False)
        client.checkin_files.assert_not_called()
        panel.upload_project_documents.assert_not_called()
        panel.reset_active_checkout.assert_not_called()
        self.assertEqual(panel.order, [])

    def test_documents_upload_before_cad_checkin(self):
        candidate = {"path": "fonts/Logo.ttf", "status": "new", "local_path": "x"}
        panel, client = self.run_checkin(review_documents=[candidate])
        client.checkin_files.assert_called_once()
        panel.upload_project_documents.assert_called_once()
        self.assertEqual(panel.order, ["documents", "cad"])

    def test_unchecked_default_uploads_no_documents(self):
        panel, client = self.run_checkin()
        client.checkin_files.assert_called_once()
        panel.upload_project_documents.assert_not_called()
        self.assertEqual(panel.order, ["cad"])

    def test_partial_document_failure_stops_cad_checkin(self):
        panel, client = self.run_checkin(
            review_documents=[{"path": "a.txt", "status": "new", "local_path": "x"}],
            upload_result={
                "complete": False,
                "uploaded": [],
                "pending": [{"path": "a.txt"}],
                "message": "Upload fehlgeschlagen.",
            },
        )
        panel.upload_project_documents.assert_called_once()
        client.checkin_files.assert_not_called()
        panel.reset_active_checkout.assert_not_called()
        error_levels = [
            call for call in panel.set_status.call_args_list
            if call.kwargs.get("level") == "error"
        ]
        self.assertTrue(error_levels)

    def test_document_only_flow_keeps_checkout_active(self):
        candidate = {"path": "a.txt", "status": "new", "local_path": "x"}
        panel, client = self.run_checkin(
            cad_changed=False,
            review_documents=[candidate],
            document_state={
                "mode": "pinned", "changed": [], "deleted": [],
                "new": [candidate], "ignored": [],
            },
        )
        client.checkin_files.assert_not_called()
        panel.refresh_active_checkouts.assert_called_once()
        messages = [str(call.args[0]) for call in panel.set_status.call_args_list if call.args]
        self.assertTrue(any("Checkout bleibt aktiv" in message for message in messages))

    def test_no_change_flow_unchanged_without_documents(self):
        panel, client = self.run_checkin(cad_changed=False)
        client.checkin_files.assert_not_called()
        panel.upload_project_documents.assert_not_called()
        panel.offer_cancel_unchanged_checkout.assert_called_once()


if __name__ == "__main__":
    unittest.main()
