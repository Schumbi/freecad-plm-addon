import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from freecad_plm_addon.api_client import PLMClient
from freecad_plm_addon.errors import APIError, AuthenticationError, ConflictError


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def read(self):
        if isinstance(self.payload, bytes):
            return self.payload
        return json.dumps(self.payload).encode("utf-8")

    def close(self):
        pass


class PLMClientTests(unittest.TestCase):
    def test_get_projects_sets_bearer_header(self):
        client = PLMClient("https://plm.example", "token")
        with patch("urllib.request.urlopen", return_value=FakeResponse({"projects": []})) as urlopen:
            self.assertEqual(client.get_projects(), [])
            req = urlopen.call_args.args[0]
            self.assertEqual(req.headers["Authorization"], "Bearer token")

    def test_401_raises_authentication_error(self):
        client = PLMClient("https://plm.example", "token")
        error = HTTPError(
            "https://plm.example/api/projects/",
            401,
            "Unauthorized",
            {},
            FakeResponse({"error": "API-Token erforderlich."}),
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(AuthenticationError):
                client.get_projects()

    def test_409_raises_conflict_error(self):
        client = PLMClient("https://plm.example", "token")
        error = HTTPError(
            "https://plm.example/api/revisions/1/checkout/",
            409,
            "Conflict",
            {},
            FakeResponse({"error": "Dieses Teil ist bereits ausgecheckt."}),
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(ConflictError):
                client.checkout_revision(1)

    def test_html_error_response_is_shortened(self):
        client = PLMClient("https://plm.example", "token")
        error = HTTPError(
            "https://plm.example/api/checkouts/1/checkin/",
            500,
            "Internal Server Error",
            {},
            FakeResponse(b"<html><body><h1>Server Error (500)</h1></body></html>"),
        )

        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(APIError) as raised:
                client.get_projects()

        self.assertIn("HTTP 500: Internal Server Error", str(raised.exception))
        self.assertNotIn("<html>", str(raised.exception))

    def test_download_revision_file_checks_hash(self):
        client = PLMClient("https://plm.example", "token")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "part.FCStd"
            digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            with patch.object(client, "_absolute_urlopen", return_value=FakeResponse(b"abc")):
                client.download_revision_file(
                    "https://plm.example/api/revisions/1/file/",
                    target,
                    digest,
                )
            self.assertEqual(target.read_bytes(), b"abc")

    def test_download_revision_file_reuses_matching_cached_file(self):
        client = PLMClient("https://plm.example", "token")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "part.FCStd"
            target.write_bytes(b"abc")
            digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

            with patch("urllib.request.urlopen") as urlopen:
                client.download_revision_file(
                    "https://plm.example/api/revisions/1/file/",
                    target,
                    digest,
                )

            urlopen.assert_not_called()
            self.assertEqual(target.read_bytes(), b"abc")

    def test_get_revision_manifest_adds_optional_snapshot_id(self):
        client = PLMClient("https://plm.example", "token")
        with patch(
            "urllib.request.urlopen",
            return_value=FakeResponse({"manifest": {"files": []}}),
        ) as urlopen:
            self.assertEqual(
                client.get_revision_manifest(17, snapshot_id=3),
                {"files": []},
            )
            req = urlopen.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/revisions/17/manifest/?snapshot_id=3",
            )

    def test_update_revision_notes_posts_json_payload(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"revision": {"id": 17, "notes": "Prüfen"}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.update_revision_notes(17, "Prüfen"),
                {"id": 17, "notes": "Prüfen"},
            )
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/revisions/17/notes/")
            self.assertEqual(json.loads(req.data.decode("utf-8")), {"notes": "Prüfen"})

    def test_get_and_sync_slicer_project(self):
        client = PLMClient("https://plm.example", "token")
        payload = {
            "slicer_project": {"id": 4, "sha256": "a" * 64},
            "created": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            project_path = Path(tmp) / "part.3mf"
            project_path.write_bytes(b"3mf")
            with patch(
                "urllib.request.urlopen", return_value=FakeResponse(payload)
            ) as urlopen:
                self.assertEqual(
                    client.sync_slicer_project(
                        17,
                        project_path,
                        base_sha256="b" * 64,
                        slicer_name="OrcaSlicer",
                    ),
                    payload,
                )
                req = urlopen.call_args.args[0]
                self.assertEqual(
                    req.full_url,
                    "https://plm.example/api/revisions/17/slicer-project/",
                )
                self.assertIn(b'name="base_sha256"', req.data)
                self.assertIn(("b" * 64).encode(), req.data)
                self.assertIn(b'filename="part.3mf"', req.data)

        with patch(
            "urllib.request.urlopen",
            return_value=FakeResponse({"slicer_project": payload["slicer_project"]}),
        ):
            self.assertEqual(client.get_slicer_project(17), payload["slicer_project"])

    def test_create_part_posts_json_payload(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"part": {"id": 5, "name": "Halter"}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.create_part(3, {"name": "Halter", "category": "part"}),
                {"id": 5, "name": "Halter"},
            )
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/projects/3/parts/")
            self.assertEqual(
                json.loads(req.data.decode("utf-8")),
                {"name": "Halter", "category": "part"},
            )

    def test_create_fcstd_part_posts_generated_file_and_checkout_context(self):
        client = PLMClient("https://plm.example", "token")
        payload = {
            "part": {"id": 5},
            "revision": {"id": 7},
            "checkout": {"id": 11},
            "manifest": {"files": []},
        }
        with tempfile.TemporaryDirectory() as tmp:
            fcstd_path = Path(tmp) / "Halter.FCStd"
            fcstd_path.write_bytes(b"generated-fcstd")
            with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
                self.assertEqual(
                    client.create_fcstd_part(
                        3,
                        {"name": "Halter", "category": "part"},
                        fcstd_path,
                        checkout_id=11,
                        workspace_hint="/workspace",
                    ),
                    payload,
                )

        req = urlopen.call_args.args[0]
        self.assertEqual(
            req.full_url,
            "https://plm.example/api/projects/3/parts/create-fcstd/",
        )
        self.assertIn(b'name="checkout_id"\r\n\r\n11', req.data)
        self.assertIn(b'name="workspace_hint"\r\n\r\n/workspace', req.data)
        self.assertIn(b'filename="Halter.FCStd"', req.data)
        self.assertIn(b"generated-fcstd", req.data)

    def test_add_print_project_revision_source_posts_revision_and_label(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"source_id": 12, "created": True}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.add_print_project_revision_source(8, 42, "A-002 R0001"),
                payload,
            )

        req = urlopen.call_args.args[0]
        self.assertEqual(
            req.full_url,
            "https://plm.example/api/print-projects/8/sources/",
        )
        self.assertEqual(
            json.loads(req.data.decode("utf-8")),
            {"revision_id": 42, "label": "A-002 R0001"},
        )

    def test_update_project_posts_metadata_payload(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"project": {"id": 3, "code": "PRJ", "name": "Demo"}}
        data = {
            "code": "PRJ",
            "name": "Demo",
            "status": "running",
            "project_date": "2026-07-08",
            "description": "Test",
        }
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(client.update_project(3, data), payload["project"])
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/projects/3/")
            self.assertEqual(json.loads(req.data.decode("utf-8")), data)

    def test_import_project_posts_zip_and_metadata(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"project": {"id": 3}, "snapshot": {"id": 5}}
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "project.zip"
            zip_path.write_bytes(b"zip")
            with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
                self.assertEqual(
                    client.import_project(
                        zip_path,
                        {
                            "code": "PRJ",
                            "name": "Demo",
                            "status": "running",
                            "project_date": "2026-07-08",
                            "description": "Test",
                        },
                        "Initial",
                    ),
                    payload,
                )
                req = urlopen.call_args.args[0]
                body = req.data
                self.assertEqual(req.full_url, "https://plm.example/api/projects/import/")
                self.assertIn(b'name="code"', body)
                self.assertIn(b"PRJ", body)
                self.assertIn(b'name="snapshot_name"', body)
                self.assertIn(b"Initial", body)
                self.assertIn(b'name="file"; filename="project.zip"', body)

    def test_import_project_snapshot_posts_zip(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"project": {"id": 3}, "snapshot": {"id": 5}}
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "project.zip"
            zip_path.write_bytes(b"zip")
            with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
                self.assertEqual(
                    client.import_project_snapshot(3, zip_path, "Arbeitsstand"),
                    payload,
                )
                req = urlopen.call_args.args[0]
                body = req.data
                self.assertEqual(
                    req.full_url,
                    "https://plm.example/api/projects/3/snapshots/import/",
                )
                self.assertIn(b'name="name"', body)
                self.assertIn(b"Arbeitsstand", body)
                self.assertIn(b'name="file"; filename="project.zip"', body)

    def test_checkout_revision_posts_workspace_hint_and_snapshot(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"checkout": {"id": 9}, "manifest": {"files": []}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.checkout_revision(17, snapshot_id=3, workspace_hint="/tmp/plm"),
                payload,
            )
            req = urlopen.call_args.args[0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/revisions/17/checkout/",
            )
            self.assertEqual(body, {"workspace_hint": "/tmp/plm", "snapshot_id": 3})

    def test_get_active_checkouts(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"checkouts": [{"id": 9}]}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(client.get_active_checkouts(), [{"id": 9}])
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/checkouts/active/")

    def test_remove_checkout_file_posts_path(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"removed_file": {"path": "Box.FCStd"}, "manifest": {"files": []}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(client.remove_checkout_file(9, "Box.FCStd"), payload)
            req = urlopen.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/checkouts/9/files/remove/",
            )
            self.assertEqual(json.loads(req.data.decode("utf-8")), {"path": "Box.FCStd"})

    def test_add_checkout_file_posts_revision_id(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"added_file": {"path": "bigBottle.FCStd"}, "manifest": {"files": []}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(client.add_checkout_file(9, 114), payload)
            req = urlopen.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/checkouts/9/files/add/",
            )
            self.assertEqual(json.loads(req.data.decode("utf-8")), {"revision_id": 114})

    def test_cancel_checkout_posts_empty_payload(self):
        client = PLMClient("https://plm.example", "token")
        with patch("urllib.request.urlopen", return_value=FakeResponse({"checkout": {}})) as urlopen:
            self.assertEqual(client.cancel_checkout(9), {"checkout": {}})
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/checkouts/9/cancel/")
            self.assertEqual(json.loads(req.data.decode("utf-8")), {})

    def test_create_annotation_posts_revision_and_selection_payload(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"annotation": {"id": 7, "text": "Prüfen"}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.create_annotation(
                    5,
                    {
                        "revision_id": 11,
                        "text": "Prüfen",
                        "object_name": "Body",
                        "subelement": "Face1",
                    },
                ),
                {"id": 7, "text": "Prüfen"},
            )
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/parts/5/annotations/")
            self.assertEqual(
                json.loads(req.data.decode("utf-8")),
                {
                    "revision_id": 11,
                    "text": "Prüfen",
                    "object_name": "Body",
                    "subelement": "Face1",
                },
            )

    def test_update_annotation_posts_text_or_status_payload(self):
        client = PLMClient("https://plm.example", "token")
        payload = {"annotation": {"id": 7, "status": "resolved"}}
        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
            self.assertEqual(
                client.update_annotation(7, {"status": "resolved"}),
                {"id": 7, "status": "resolved"},
            )
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/annotations/7/")
            self.assertEqual(json.loads(req.data.decode("utf-8")), {"status": "resolved"})

    def test_delete_annotation_uses_delete_method(self):
        client = PLMClient("https://plm.example", "token")
        with patch("urllib.request.urlopen", return_value=FakeResponse({})) as urlopen:
            self.assertEqual(client.delete_annotation(7), {})
            req = urlopen.call_args.args[0]
            self.assertEqual(req.full_url, "https://plm.example/api/annotations/7/")
            self.assertEqual(req.get_method(), "DELETE")

    def test_checkin_posts_multipart_file_and_summary(self):
        client = PLMClient("https://plm.example", "token")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "part.FCStd"
            path.write_bytes(b"fcstd")

            with patch(
                "urllib.request.urlopen",
                return_value=FakeResponse({"revision": {"id": 10}}),
            ) as urlopen:
                self.assertEqual(
                    client.checkin(9, path, "changed root"),
                    {"revision": {"id": 10}},
                )

            req = urlopen.call_args.args[0]
            body = req.data
            self.assertEqual(req.full_url, "https://plm.example/api/checkouts/9/checkin/")
            self.assertIn(b'name="change_summary"', body)
            self.assertIn(b"changed root", body)
            self.assertIn(b'name="file"; filename="part.FCStd"', body)
            self.assertIn(b"fcstd", body)

    def test_checkin_files_posts_metadata_and_multiple_files(self):
        client = PLMClient("https://plm.example", "token")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root.FCStd"
            child = Path(tmp) / "child.FCStd"
            root.write_bytes(b"root")
            child.write_bytes(b"child")
            changed_files = [
                {
                    "path": "root.FCStd",
                    "local_path": root,
                    "revision_id": 10,
                    "base_sha256": "old-root",
                    "sha256": "new-root",
                    "is_root": True,
                },
                {
                    "path": "child.FCStd",
                    "local_path": child,
                    "revision_id": 11,
                    "base_sha256": "old-child",
                    "sha256": "new-child",
                    "is_root": False,
                },
            ]

            with patch(
                "urllib.request.urlopen",
                return_value=FakeResponse({"revision": {"id": 12}}),
            ) as urlopen:
                self.assertEqual(
                    client.checkin_files(9, changed_files, "changed assembly"),
                    {"revision": {"id": 12}},
                )

            req = urlopen.call_args.args[0]
            body = req.data
            self.assertEqual(req.full_url, "https://plm.example/api/checkouts/9/checkin/")
            self.assertIn(b'name="change_summary"', body)
            self.assertIn(b"changed assembly", body)
            self.assertIn(b'name="files_metadata"', body)
            self.assertIn(b'"field": "file_0"', body)
            self.assertIn(b'"path": "root.FCStd"', body)
            self.assertIn(b'name="file_0"; filename="root.FCStd"', body)
            self.assertIn(b'name="file_1"; filename="child.FCStd"', body)
            self.assertIn(b"root", body)
            self.assertIn(b"child", body)

    def test_upload_project_document_posts_path_and_file(self):
        client = PLMClient("https://plm.example", "token")
        payload = {
            "document": {"id": 17, "path": "fonts/Logo.ttf"},
            "version": {"id": 33, "number": 2, "sha256": "a" * 64},
            "created": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Logo.ttf"
            path.write_bytes(b"font")
            with patch("urllib.request.urlopen", return_value=FakeResponse(payload)) as urlopen:
                self.assertEqual(
                    client.upload_project_document(5, path, "fonts/Logo.ttf"),
                    payload,
                )
            req = urlopen.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/projects/5/documents/",
            )
            self.assertIn(b'name="path"\r\n\r\nfonts/Logo.ttf', req.data)
            self.assertIn(b'filename="Logo.ttf"', req.data)
            self.assertIn(b"font", req.data)

    def test_download_project_document_uses_version_url_and_checks_hash(self):
        client = PLMClient("https://plm.example", "token")
        digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Logo.ttf"
            with patch.object(
                client, "_absolute_urlopen", return_value=FakeResponse(b"abc")
            ) as urlopen:
                client.download_project_document(33, target, digest)
            self.assertEqual(target.read_bytes(), b"abc")
            req = urlopen.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://plm.example/api/document-versions/33/file/",
            )


if __name__ == "__main__":
    unittest.main()
