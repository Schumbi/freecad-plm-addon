import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from freecad_plm_addon.errors import PLMError
from freecad_plm_addon.panel_checkout import PanelCheckoutMixin
from freecad_plm_addon.workspace import (
    build_checkout_metadata,
    read_checkout_metadata,
    sha256_file,
    technically_changed_manifest_files,
    write_manifest,
    write_checkout_metadata,
)


class CheckinFlowTests(unittest.TestCase):
    def run_checkin(self, accepted=True, upload_error=None, document_state=None,
                    review_documents=None, upload_result=None, order=None,
                    cad_changed=True):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'files' / 'part.FCStd'
            path.parent.mkdir()
            def save(color):
                with ZipFile(path, 'w') as archive:
                    archive.writestr('Document.xml', '<Document><Properties><Property name="PLMRevision"><String value="R0001"/></Property></Properties></Document>')
                    archive.writestr('GuiDocument.xml', f'<GuiDocument><ViewProvider name="Body"><Properties><Property name="ShapeColor"><PropertyColor value="{color}"/></Property></Properties></ViewProvider></GuiDocument>')
            save(0xff0000ff)
            manifest = {'files': [{'path': 'part.FCStd', 'revision_id': 10, 'revision_code': 'R0001', 'sha256': sha256_file(path), 'is_root': True}]}
            if document_state is not None:
                manifest.update({'documents_pinned': True, 'documents': []})
            write_manifest(root, manifest)
            write_checkout_metadata(root, build_checkout_metadata(manifest, root))
            if cad_changed:
                save(0x0000ffff)
            before = path.read_bytes()
            client = Mock()
            def upload(checkout_id, files, summary):
                if order is not None:
                    order.append('cad')
                self.assertEqual(checkout_id, 7)
                self.assertEqual(summary, 'Neue Farbe')
                self.assertNotEqual(files[0]['local_path'], path)
                self.assertEqual(sha256_file(files[0]['local_path']), files[0]['sha256'])
                self.assertEqual(path.read_bytes(), before)
                if upload_error:
                    raise upload_error
                return {'checkout': {'status': 'completed'}, 'revision': {'id': 11}, 'revisions': [{'path': 'part.FCStd', 'revision': {'id': 11}}]}
            client.checkin_files.side_effect = upload
            panel = SimpleNamespace(
                active_checkout_id=lambda: 7, active_checkout_dir=root, active_checkout_root_path=path,
                active_checkout={
                    "id": 7,
                    "project": {"id": 14},
                    "part": {"id": 43},
                },
                checkout_document_names=['Part'], widget=None, QtCore=None,
                QtWidgets=SimpleNamespace(),
                ask_checkin_review=Mock(return_value=(
                    {"summary": 'Neue Farbe', "documents": review_documents or []}
                    if accepted else None
                )),
                checkout_state_timer=Mock(), client=lambda: client, set_status=Mock(),
                reset_active_checkout=Mock(), refresh_after_checkin=Mock(),
                refresh_revisions=Mock(), refresh_active_checkouts=Mock(),
                select_revision_by_id=Mock(), offer_cancel_unchanged_checkout=Mock(),
            )
            def upload_documents(candidates, metadata, checkout_id):
                if order is not None:
                    order.append('documents')
                panel.uploaded_documents = list(candidates)
                if upload_result is not None:
                    return upload_result
                return {"complete": True, "uploaded": list(candidates), "pending": [], "message": ""}
            panel.upload_project_documents = Mock(side_effect=upload_documents)
            def reset_active_checkout():
                panel.active_checkout = None
            panel.reset_active_checkout = Mock(side_effect=reset_active_checkout)
            def background(*args, **_kwargs):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    return executor.submit(args[4]).result()
            with patch('freecad_plm_addon.panel_checkout.run_background_work', side_effect=background), patch('freecad_plm_addon.panel_checkout.technically_changed_manifest_files', wraps=technically_changed_manifest_files) as compare, patch('freecad_plm_addon.panel_checkout.document_candidates', return_value=document_state or {'mode': 'legacy', 'changed': [], 'deleted': [], 'new': [], 'ignored': []}), patch('freecad_plm_addon.fcstd.document_names_in_directory', return_value=['Part']), patch('freecad_plm_addon.fcstd.save_documents', return_value=(['Part'], [])), patch('freecad_plm_addon.fcstd.close_documents', return_value=(['Part'], [])) as close:
                PanelCheckoutMixin.checkin_active_checkout(panel)
            compare.assert_called_once()
            self.assertFalse(panel.checkin_busy)
            self.assertEqual(path.read_bytes(), before)
            panel.checkout_state_timer.start.assert_called_once()
            return panel, client, close

    def test_success_uploads_copy_and_completes_on_gui_side(self):
        panel, client, close = self.run_checkin()
        client.checkin_files.assert_called_once()
        panel.reset_active_checkout.assert_called_once()
        close.assert_called_once()

    def test_success_refreshes_affected_project_after_reset(self):
        panel, _client, _close = self.run_checkin()
        panel.refresh_after_checkin.assert_called_once_with(14, 43, 11)
        panel.refresh_revisions.assert_not_called()
        panel.select_revision_by_id.assert_not_called()

    def test_cancelled_comment_does_not_upload_or_change_working_file(self):
        panel, client, close = self.run_checkin(accepted=False)
        client.checkin_files.assert_not_called()
        panel.reset_active_checkout.assert_not_called()
        close.assert_not_called()

    def test_failed_upload_keeps_checkout_and_documents_open(self):
        panel, client, close = self.run_checkin(upload_error=RuntimeError('Network unavailable'))
        client.checkin_files.assert_called_once()
        panel.reset_active_checkout.assert_not_called()
        close.assert_not_called()

    def test_document_only_upload_does_not_send_cad_checkin(self):
        candidate = {
            'path': 'spec.pdf', 'status': 'new', 'local_path': Path('/tmp/spec.pdf'),
            'sha256': 'a' * 64, 'size_bytes': 10,
        }
        document_state = {
            'mode': 'pinned', 'changed': [], 'deleted': [], 'new': [candidate],
            'ignored': [],
        }
        panel, client, close = self.run_checkin(
            document_state=document_state,
            review_documents=[candidate],
            cad_changed=False,
        )
        client.checkin_files.assert_not_called()
        panel.upload_project_documents.assert_called_once()
        panel.reset_active_checkout.assert_not_called()
        close.assert_not_called()
        panel.set_status.assert_called_with(
            "Projektdateien übertragen; Checkout bleibt aktiv. Übertragen: 1."
        )

    def test_partial_document_upload_stops_before_cad_checkin(self):
        candidate = {
            'path': 'spec.pdf', 'status': 'new', 'local_path': Path('/tmp/spec.pdf'),
            'sha256': 'a' * 64, 'size_bytes': 10,
        }
        document_state = {
            'mode': 'pinned', 'changed': [], 'deleted': [], 'new': [candidate],
            'ignored': [],
        }
        panel, client, close = self.run_checkin(
            document_state=document_state,
            review_documents=[candidate],
            upload_result={
                'complete': False, 'uploaded': [], 'pending': [candidate],
                'message': "Projektdateien: 0 übertragen, 1 ausstehend. Check-in nicht gesendet.",
            },
        )
        client.checkin_files.assert_not_called()
        panel.reset_active_checkout.assert_not_called()
        close.assert_not_called()
        panel.set_status.assert_called_with(
            "Projektdateien: 0 übertragen, 1 ausstehend. Check-in nicht gesendet.",
            level="error",
        )

    def test_documents_are_uploaded_before_cad_checkin(self):
        order = []
        candidate = {
            'path': 'spec.pdf', 'status': 'new', 'local_path': Path('/tmp/spec.pdf'),
            'sha256': 'a' * 64, 'size_bytes': 10,
        }
        document_state = {
            'mode': 'pinned', 'changed': [], 'deleted': [], 'new': [candidate],
            'ignored': [],
        }
        panel, client, _close = self.run_checkin(
            document_state=document_state,
            review_documents=[candidate],
            order=order,
        )
        self.assertEqual(order, ["documents", "cad"])
        client.checkin_files.assert_called_once()

    def test_cancelled_document_selection_sends_nothing(self):
        candidate = {
            'path': 'spec.pdf', 'status': 'new', 'local_path': Path('/tmp/spec.pdf'),
            'sha256': 'a' * 64, 'size_bytes': 10,
        }
        document_state = {
            'mode': 'pinned', 'changed': [], 'deleted': [], 'new': [candidate],
            'ignored': [],
        }
        panel, client, _close = self.run_checkin(
            accepted=False,
            document_state=document_state,
        )
        client.checkin_files.assert_not_called()
        panel.upload_project_documents.assert_not_called()
        panel.reset_active_checkout.assert_not_called()

    def test_upload_project_documents_stops_on_error_and_keeps_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = root / 'files'
            files.mkdir()
            first = files / 'a.pdf'
            second = files / 'b.pdf'
            first.write_bytes(b'first')
            second.write_bytes(b'second')
            manifest = {
                'files': [],
                'documents_pinned': True,
                'documents': [],
            }
            write_manifest(root, manifest)
            metadata = build_checkout_metadata(manifest, root)
            write_checkout_metadata(root, metadata)
            candidates = [
                {'path': 'a.pdf', 'local_path': first, 'sha256': sha256_file(first), 'size_bytes': 5},
                {'path': 'b.pdf', 'local_path': second, 'sha256': sha256_file(second), 'size_bytes': 6},
            ]
            client = Mock()
            client.upload_project_document.side_effect = [
                {'version': {'id': 71, 'number': 2}},
                PLMError('Netzwerk abgebrochen'),
            ]
            panel = SimpleNamespace(
                active_checkout={'id': 7, 'project': {'id': 14}},
                active_checkout_dir=root,
                widget=None,
                QtWidgets=SimpleNamespace(),
                client=lambda: client,
            )

            result = PanelCheckoutMixin.upload_project_documents(
                panel, candidates, metadata, 7
            )

            self.assertFalse(result['complete'])
            self.assertEqual([item['path'] for item in result['uploaded']], ['a.pdf'])
            self.assertEqual([item['path'] for item in result['pending']], ['b.pdf'])
            self.assertIn('1 übertragen, 1 ausstehend', result['message'])
            stored = read_checkout_metadata(root)
            self.assertEqual(stored['uploads'][0]['version_id'], 71)
            self.assertEqual(stored['documents'], [])
            self.assertEqual(client.upload_project_document.call_count, 2)
            self.assertNotEqual(
                client.upload_project_document.call_args_list[0].args[1],
                first,
            )
