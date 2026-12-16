"""Connection settings, contextual actions and checkout state."""

from pathlib import Path

from .api_client import PLMClient
from .errors import PLMError
from .workspace import ensure_checkout_metadata, read_manifest
from .panel_helpers import (
    active_checkout_revision_id,
    checkout_can_cancel,
    checkout_files_signature,
    checkout_has_changes,
    checkout_primary_button_action,
    checkout_visual_state,
    compact_revision_summary,
    connection_label,
    context_primary_action,
    part_label,
    print_freecad_console,
    project_label,
    revision_file_format,
    revision_is_checkout_editable,
    save_slicer_settings,
)


def workspace_browse_start(value):
    """Startordner fuer den Verzeichnisdialog, auch fuer versteckte Dot-Ordner."""
    raw = str(value or "").strip()
    start = Path(raw).expanduser() if raw else Path.home()
    if not start.is_absolute():
        start = Path.home() / start
    while not start.is_dir() and start != start.parent:
        start = start.parent
    return start


def workspace_directory_dialog(QtWidgets, QtCore, parent, start_dir):
    """Verzeichnisdialog, der auch versteckte Ordner wie ``.freecad`` anzeigt."""
    dialog = QtWidgets.QFileDialog(parent, "Arbeitsordner wählen", str(start_dir))
    dialog.setOption(QtWidgets.QFileDialog.DontUseNativeDialog, True)
    dialog.setFileMode(QtWidgets.QFileDialog.Directory)
    dialog.setOption(QtWidgets.QFileDialog.ShowDirsOnly, True)
    dialog.setFilter(
        QtCore.QDir.Hidden | QtCore.QDir.Dirs | QtCore.QDir.AllDirs
    )
    return dialog


class PanelStateMixin:
    def connection_summary_height(self):
        return self.widget.fontMetrics().lineSpacing() + 8

    STATUS_ICONS = {
        "info": "•",
        "progress": "…",
        "success": "✓",
        "error": "!",
    }

    def set_status(self, message, level="info", action_label=None, action=None):
        """Zeigt eine Meldung in der Panel-Statuszeile und im Report-View.

        Fehler bleiben stehen, Erfolgsmeldungen verschwinden nach einigen
        Sekunden. ``action`` wird als Schaltflaeche angeboten (z. B. Retry).
        """
        print_freecad_console(message)
        label = getattr(self, "status", None)
        if label is None:
            return
        self._status_generation = getattr(self, "_status_generation", 0) + 1
        generation = self._status_generation
        icon = getattr(self, "status_icon", None)
        if icon is not None:
            icon.setText(self.STATUS_ICONS.get(level, "•"))
            icon.setVisible(True)
        label.setText(message)
        label.setToolTip(message)
        label.setVisible(True)
        label.setStyleSheet("font-weight: 600;" if level == "error" else "")
        button = getattr(self, "status_action", None)
        if button is not None:
            self._status_action_callback = action if action_label and action else None
            button.setText(action_label or "")
            button.setVisible(bool(action_label and action))
        timer = getattr(self, "status_timer", None)
        if timer is not None:
            timer.stop()
            if level in ("info", "success"):
                timer.start(6000)
        if generation != self._status_generation:
            return

    def _clear_status(self):
        label = getattr(self, "status", None)
        icon = getattr(self, "status_icon", None)
        button = getattr(self, "status_action", None)
        if label is not None:
            label.setVisible(False)
            label.setText("")
        if icon is not None:
            icon.setVisible(False)
        if button is not None:
            button.setVisible(False)
        self._status_action_callback = None

    def _run_status_action(self):
        callback = getattr(self, "_status_action_callback", None)
        if callable(callback):
            callback()

    def handle_plm_error(self, exc, context=""):
        """Uebersetzt API-/Netzfehler in eine Meldung mit naechster Aktion."""
        from .errors import (
            APIError,
            AuthenticationError,
            ConflictError,
            NotFoundError,
            PermissionDeniedError,
        )

        status = getattr(exc, "status", None)
        text = str(exc)
        prefix = f"{context}: " if context else ""
        label = None
        action = None
        level = "error"

        if (
            isinstance(exc, AuthenticationError)
            or status == 401
            or "API-Token erforderlich" in text
            or "token" in text.lower() and "erforderlich" in text.lower()
        ):
            message = f"{prefix}Token ungültig oder abgelaufen"
            label, action = "Einstellungen öffnen", self.show_connection_settings_dialog
        elif isinstance(exc, PermissionDeniedError) or status == 403:
            message = f"{prefix}Keine Berechtigung – Token-Scopes prüfen"
            label, action = "Einstellungen öffnen", self.show_connection_settings_dialog
        elif isinstance(exc, NotFoundError) or status == 404:
            message = f"{prefix}Nicht gefunden"
        elif isinstance(exc, ConflictError) or status == 409:
            message = f"{prefix}Konflikt: {text}"
            label, action = "Checkouts aktualisieren", self.refresh_active_checkouts
        elif isinstance(exc, (TimeoutError, OSError)) or "timed out" in text.lower():
            message = f"{prefix}Server nicht erreichbar"
            label, action = "Erneut versuchen", self.refresh_projects_background
        elif isinstance(exc, APIError):
            message = f"{prefix}{text}"
        else:
            message = f"{prefix}{text}" if prefix else text
        summary = getattr(self, "connection_summary", None)
        if level == "error" and summary is not None and summary.text().startswith("Verbunden"):
            self.connection_summary.setText("Verbindung gestört")
            self.connection_summary.setToolTip(message)
        self.set_status(
            message,
            level=level,
            action_label=label,
            action=action,
        )

    def install_shortcuts(self):
        shortcut_class = getattr(self.QtGui, "QShortcut", None) or self.QtWidgets.QShortcut
        bindings = (
            ("F5", self.refresh_projects_background),
            ("Ctrl+F", self.focus_project_search),
            ("Ctrl+Shift+O", self.open_selected_revision_readonly),
            ("Ctrl+Shift+C", self.checkout_selected_revision),
            ("Ctrl+Shift+I", self.checkin_active_checkout),
        )
        self._shortcuts = []
        for sequence, callback in bindings:
            shortcut = shortcut_class(self.QtGui.QKeySequence(sequence), self.widget)
            shortcut.setContext(self.QtCore.Qt.ApplicationShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def focus_project_search(self):
        self.project_search.setFocus()
        self.project_search.selectAll()

    def make_project_date_edit(self, value):
        editor = self.QtWidgets.QDateEdit()
        editor.setCalendarPopup(True)
        editor.setDisplayFormat("dd.MM.yyyy")
        date = self.QtCore.QDate.fromString(str(value or ""), "yyyy-MM-dd")
        if not date.isValid():
            date = self.QtCore.QDate.currentDate()
        editor.setDate(date)
        return editor

    def set_connected(self, server_url):
        import time

        label = connection_label(server_url)
        stamp = time.strftime("%H:%M")
        self._last_refresh_at = stamp
        self.connection_summary.setText(label)
        self.connection_summary.setToolTip(f"{label} · zuletzt aktualisiert {stamp}")
        self.refresh_button.setToolTip(f"Projekte und Teile aktualisieren (zuletzt {stamp})")
        self.refresh_button.setVisible(True)
        self.update_context_actions()

    def run_context_primary_action(self):
        callback = self.context_primary_callback
        if callable(callback):
            callback()

    def invalidate_checkout_change_state(self):
        self.checkout_change_signature = None
        self.checkout_change_state = True
        self._checkout_check_generation = getattr(self, "_checkout_check_generation", 0) + 1

    def active_checkout_has_changes(self):
        from . import fcstd

        if getattr(self, "checkin_busy", False):
            return True
        if self.active_checkout_dir is None:
            return True
        try:
            manifest = read_manifest(self.active_checkout_dir)
            checkout_metadata = ensure_checkout_metadata(
                manifest,
                self.active_checkout_dir,
            )
            document_names = fcstd.document_names_in_directory(
                self.active_checkout_dir / "files"
            )
            if not document_names:
                document_names = list(self.checkout_document_names)
            modified_names = fcstd.modified_document_names(document_names)
            if modified_names:
                return True

            signature = checkout_files_signature(manifest, self.active_checkout_dir)
            if signature == self.checkout_change_signature:
                return self.checkout_change_state
            state = checkout_has_changes(
                manifest,
                checkout_metadata,
                self.active_checkout_dir,
            )
            self.checkout_change_signature = signature
            self.checkout_change_state = state
            return state
        except Exception:
            # Bei unklarem Zustand niemals einen möglicherweise geänderten
            # Checkout über den primären Button abbrechen.
            return True

    def run_active_checkout_primary_action(self):
        # "Einchecken" ist die Primaeraktion. Ein unveraenderter Checkout wird
        # im Check-in-Ablauf erkannt und dort zum Verwerfen angeboten.
        self.checkin_active_checkout()

    def refresh_active_checkout_primary_button(self):
        item = self.browser_tree.currentItem()
        checkout = self.selected_tree_checkout()
        state = checkout_visual_state(checkout, self.active_checkout_id())
        if self.tree_item_kind(item) not in ("revision", "part") or state != "local":
            return
        label = "Einchecken"
        if self.context_primary_label == label:
            return
        self.context_primary_button.setText(label)
        self.context_primary_label = label
        self.context_primary_callback = self.run_active_checkout_primary_action

    def poll_checkout_change_state(self):
        """Keep the periodic technical file comparison off the GUI thread."""
        from . import fcstd
        from .background_work import run_gui_work

        if getattr(self, "checkin_busy", False) or self.active_checkout_dir is None:
            return True
        directory = self.active_checkout_dir
        try:
            manifest = read_manifest(directory)
            metadata = ensure_checkout_metadata(manifest, directory)
            names = fcstd.document_names_in_directory(directory / "files")
            if fcstd.modified_document_names(names or self.checkout_document_names):
                return True
            signature = checkout_files_signature(manifest, directory)
        except Exception:
            return True
        if signature == self.checkout_change_signature:
            return self.checkout_change_state
        if getattr(self, "_checkout_check_pending", False):
            return True
        self._checkout_check_pending = True
        generation = getattr(self, "_checkout_check_generation", 0)

        def finished(result, error):
            self._checkout_check_pending = False
            if (self.active_checkout_dir != directory
                    or getattr(self, "_checkout_check_generation", 0) != generation):
                return
            try:
                if checkout_files_signature(manifest, directory) != signature:
                    return
            except Exception:
                return
            self.checkout_change_signature = signature
            self.checkout_change_state = True if error is not None else bool(result)
            self.refresh_active_checkout_primary_button()

        run_gui_work(self.QtCore, self.widget,
                     lambda: checkout_has_changes(manifest, metadata, directory), finished,
                     track_network=False)
        return True

    def set_context_actions(self, summary, primary_label, primary_callback, more_actions):
        self.context_summary.setText(summary)
        self.context_summary.setToolTip(summary)
        self.context_primary_button.setText(primary_label or "Keine Aktion")
        self.context_primary_callback = primary_callback
        self.context_primary_label = primary_label or ""
        self.context_more_actions = list(more_actions)
        self.context_primary_button.setEnabled(callable(primary_callback))
        old_menu = self.context_more_button.menu()
        menu = self.QtWidgets.QMenu(self.context_more_button) if more_actions else None
        if menu is not None:
            for label, callback in more_actions:
                if label is None:
                    menu.addSeparator()
                    continue
                action = menu.addAction(label)
                action.triggered.connect(
                    lambda _checked=False, selected_callback=callback: selected_callback()
                )
        self.context_more_button.setMenu(menu)
        if old_menu is not None:
            old_menu.deleteLater()
        self.context_more_button.setEnabled(bool(more_actions))

    def update_context_actions(self):
        item = self.browser_tree.currentItem()
        kind = self.tree_item_kind(item)
        project = self.selected_project()
        part = self.selected_part()
        revision = self.selected_revision()
        checkout = self.selected_tree_checkout()
        action_kind = "revision" if kind == "part" and revision else kind
        primary = context_primary_action(
            action_kind,
            revision,
            checkout,
            self.active_checkout_id(),
        )
        summary = "Projekt auswählen."
        label = "Projekt importieren"
        callback = (
            self.import_project_dialog
            if self.server_url.text().strip() and self.api_token.text().strip()
            else None
        )
        more = []

        if kind == "project":
            summary = project_label(project or {})
            label = "Neues Teil"
            callback = self.create_part_dialog
            more = [
                ("FCStd-Hauptdatei festlegen", self.choose_project_main_file),
                ("Lokale FCStd hinzufügen", self.add_local_fcstd_part_dialog),
                ("Projekt importieren", self.import_project_dialog),
                ("Projektdateien", self.open_project_documents_dialog),
                ("Projekt bearbeiten", self.show_project_dialog),
            ]
        elif kind == "part" and not revision:
            summary = part_label(part or {})
            label = "Teil bearbeiten"
            callback = self.show_part_dialog
            more = [
                ("Revisionen", self.show_revisions_dialog),
                ("Revisionen aktualisieren", self.refresh_revisions),
            ]
            if (part or {}).get("family"):
                more.append(("Varianten anzeigen", self.show_variants_dialog))
        elif kind == "checkout_error":
            summary = item.text(0) if item is not None else "Checkout-Fehler"
            label = "Aktualisieren"
            callback = self.refresh_projects
            if checkout_can_cancel(checkout):
                more = [("Checkout verwerfen", self.cancel_selected_checkout)]
        elif action_kind == "revision":
            summary = compact_revision_summary(revision)
            state = checkout_visual_state(
                checkout,
                self.active_checkout_id(),
                bool(self.tree_item_checkout_error(item)),
            )
            if state == "local":
                summary = f"Checkout lokal · {summary}"
            elif state == "server":
                summary = f"Checkout auf Server · {summary}"
            elif state == "error":
                summary = f"Checkout fehlerhaft · {summary}"

            action_map = {
                "checkout": ("Auschecken", self.checkout_selected_revision),
                "open_readonly": (
                    "Öffnen (schreibgeschützt)",
                    self.open_selected_revision_readonly,
                ),
                "reopen_checkout": ("Checkout öffnen", self.reopen_selected_checkout),
                "refresh": ("Aktualisieren", self.refresh_projects),
            }
            if primary == "checkin":
                label = "Einchecken"
                callback = self.run_active_checkout_primary_action
            else:
                label, callback = action_map.get(primary, ("Keine Aktion", None))
            if state == "local":
                more = [
                    ("Checkout öffnen", self.open_active_checkout_root),
                    ("Lokale FCStd hinzufügen", self.add_local_fcstd_part_dialog),
                    ("Teil hinzufügen", self.choose_revision_for_active_checkout),
                    ("Teil entfernen", self.remove_file_from_active_checkout),
                    (None, None),
                    ("Checkout verwerfen", self.cancel_active_checkout),
                ]
            else:
                if state in ("server", "error") and checkout_can_cancel(checkout):
                    more.append(("Checkout verwerfen", self.cancel_selected_checkout))
                if revision_is_checkout_editable(revision or {}):
                    more.append(
                        ("Schreibgeschützt öffnen", self.open_selected_revision_readonly)
                    )
                    if (
                        self.active_checkout_id() is not None
                        and revision.get("id") != active_checkout_revision_id(self.active_checkout)
                    ):
                        more.append(
                            ("Zum aktiven Checkout hinzufügen", self.add_selected_file_to_active_checkout)
                        )
            if revision_file_format(revision or {}) in ("fcstd", "step", "stl"):
                more.append(("Druckprojekt öffnen/erstellen", self.open_selected_revision_in_slicer))
                more.append(("3MF neu erzeugen", self.rebuild_selected_revision_in_slicer))
                more.append(("Zum Druckprojekt hinzufügen", self.add_selected_revision_to_print_project))
            more.append(("Revisionen", self.show_revisions_dialog))
            if kind == "part":
                more.extend((
                    ("Teil bearbeiten", self.show_part_dialog),
                    ("Revisionen aktualisieren", self.refresh_revisions),
                ))
            more.extend(
                [
                    (None, None),
                    ("Details", self.show_revision_details_dialog),
                    ("Notizen", self.show_revision_notes_dialog),
                    ("Anmerkungen", self.show_annotations_dialog),
                ]
            )
            if revision_file_format(revision or {}) == "fcstd" and (part or {}).get("can_create_variant", False):
                more.append(("Als neue Variante speichern", self.create_variant_dialog))
            if (part or {}).get("family"):
                more.append(("Varianten anzeigen", self.show_variants_dialog))
        self.set_context_actions(summary, label, callback, more)

    def client(self):
        client = PLMClient(self.server_url.text().strip(), self.api_token.text().strip())
        if getattr(self.widget, "_plm_panel", None) is self:
            from .background_work import GuiNetworkClient
            return GuiNetworkClient(client, self.QtCore, self.widget)
        return client

    def show_connection_settings_dialog(self):
        from .background_work import run_gui_work

        dialog = self.QtWidgets.QDialog(self.widget)
        dialog.setWindowTitle("Verbindungseinstellungen")
        dialog.setMinimumWidth(460)
        layout = self.QtWidgets.QVBoxLayout(dialog)
        tabs = self.QtWidgets.QTabWidget()
        layout.addWidget(tabs)

        connection_page = self.QtWidgets.QWidget()
        connection_form = self.QtWidgets.QFormLayout(connection_page)
        server_url = self.QtWidgets.QLineEdit(self.server_url.text())
        server_url.setPlaceholderText("https://plm.example")
        token_row = self.QtWidgets.QWidget()
        token_layout = self.QtWidgets.QHBoxLayout(token_row)
        token_layout.setContentsMargins(0, 0, 0, 0)
        api_token = self.QtWidgets.QLineEdit(self.api_token.text())
        api_token.setEchoMode(self.QtWidgets.QLineEdit.Password)
        reveal = self.QtWidgets.QToolButton()
        reveal.setText("Anzeigen")
        reveal.setCheckable(True)
        token_layout.addWidget(api_token, 1)
        token_layout.addWidget(reveal)
        connection_form.addRow("Server", server_url)
        connection_form.addRow("API-Token", token_row)
        connection_form.addRow(
            "",
            self.QtWidgets.QLabel(
                "Scopes: read, write, checkout · admin für Projektmetadaten\n"
                "Der Token wird in den FreeCAD-Benutzereinstellungen gespeichert."
            ),
        )
        test_button = self.QtWidgets.QPushButton("Verbindung testen")
        test_status = self.QtWidgets.QLabel("")
        test_row = self.QtWidgets.QHBoxLayout()
        test_row.addWidget(test_button)
        test_row.addWidget(test_status, 1)
        connection_form.addRow("", test_row)
        tabs.addTab(connection_page, "Verbindung")

        workspace_page = self.QtWidgets.QWidget()
        workspace_form = self.QtWidgets.QFormLayout(workspace_page)
        workspace_row = self.QtWidgets.QWidget()
        workspace_layout = self.QtWidgets.QHBoxLayout(workspace_row)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_root = self.QtWidgets.QLineEdit(self.workspace_root.text())
        browse_workspace = self.QtWidgets.QPushButton("Wählen …")
        workspace_layout.addWidget(workspace_root, 1)
        workspace_layout.addWidget(browse_workspace)
        workspace_form.addRow("Arbeitsordner", workspace_row)
        cache_max_fcstd_files = self.QtWidgets.QSpinBox()
        cache_max_fcstd_files.setMinimum(self.cache_max_fcstd_files.minimum())
        cache_max_fcstd_files.setMaximum(self.cache_max_fcstd_files.maximum())
        cache_max_fcstd_files.setValue(self.cache_max_fcstd_files.value())
        cache_max_projects = self.QtWidgets.QSpinBox()
        cache_max_projects.setMinimum(self.cache_max_projects.minimum())
        cache_max_projects.setMaximum(self.cache_max_projects.maximum())
        cache_max_projects.setValue(self.cache_max_projects.value())
        cache_max_revisions_per_project = self.QtWidgets.QSpinBox()
        cache_max_revisions_per_project.setMinimum(
            self.cache_max_revisions_per_project.minimum()
        )
        cache_max_revisions_per_project.setMaximum(
            self.cache_max_revisions_per_project.maximum()
        )
        cache_max_revisions_per_project.setValue(
            self.cache_max_revisions_per_project.value()
        )
        workspace_form.addRow("Max. CAD-Dateien im Cache", cache_max_fcstd_files)
        workspace_form.addRow("Max. Projekte im Cache", cache_max_projects)
        workspace_form.addRow("Max. Revisionen je Projekt", cache_max_revisions_per_project)
        tabs.addTab(workspace_page, "Arbeitsbereich")

        slicer_page = self.QtWidgets.QWidget()
        slicer_form = self.QtWidgets.QFormLayout(slicer_page)
        slicer_kind = self.QtWidgets.QComboBox()
        slicer_kind.addItem("Automatisch erkennen", "auto")
        slicer_kind.addItem("Bambu Studio", "bambu")
        slicer_kind.addItem("OrcaSlicer", "orca")
        slicer_kind.addItem("Benutzerdefiniert", "custom")
        slicer_kind_index = slicer_kind.findData(self.slicer_kind)
        slicer_kind.setCurrentIndex(slicer_kind_index if slicer_kind_index >= 0 else 0)
        slicer_executable = self.QtWidgets.QLineEdit(self.slicer_executable)
        slicer_executable.setPlaceholderText("Leer lassen für automatische Erkennung")
        slicer_extra_args = self.QtWidgets.QLineEdit(self.slicer_extra_args)
        slicer_extra_args.setPlaceholderText('["--option"]')
        slicer_form.addRow("Slicer", slicer_kind)
        slicer_form.addRow("Slicer-Programm", slicer_executable)
        slicer_form.addRow("Zusätzliche Argumente", slicer_extra_args)
        tabs.addTab(slicer_page, "Slicer")

        buttons = self.QtWidgets.QDialogButtonBox(
            self.QtWidgets.QDialogButtonBox.Ok | self.QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(self.QtWidgets.QDialogButtonBox.Ok).setText("Speichern")
        layout.addWidget(buttons)

        def toggle_token(checked):
            api_token.setEchoMode(
                self.QtWidgets.QLineEdit.Normal
                if checked
                else self.QtWidgets.QLineEdit.Password
            )
            reveal.setText("Verbergen" if checked else "Anzeigen")

        def choose_workspace():
            chooser = workspace_directory_dialog(
                self.QtWidgets,
                self.QtCore,
                dialog,
                workspace_browse_start(workspace_root.text()),
            )
            if chooser.exec_() != self.QtWidgets.QDialog.Accepted:
                return
            chosen = chooser.selectedFiles()
            if chosen:
                workspace_root.setText(chosen[0])

        def test_connection():
            url = server_url.text().strip()
            token = api_token.text().strip()
            if not url or not token:
                test_status.setText("Server und Token sind erforderlich.")
                return
            test_status.setText("Teste Verbindung …")
            test_button.setEnabled(False)

            def finished(result, error):
                test_button.setEnabled(True)
                if error is not None:
                    test_status.setText(f"Fehlgeschlagen: {error}")
                    return
                count = len(result) if isinstance(result, list) else 0
                test_status.setText(f"Verbunden · {count} Projekte")

            run_gui_work(
                self.QtCore,
                self.widget,
                lambda: PLMClient(url, token).get_projects(),
                finished,
            )

        def accept():
            if not server_url.text().strip():
                tabs.setCurrentIndex(0)
                test_status.setText("Server ist erforderlich.")
                return
            if not api_token.text().strip():
                tabs.setCurrentIndex(0)
                test_status.setText("API-Token ist erforderlich.")
                return
            dialog.accept()

        reveal.toggled.connect(toggle_token)
        browse_workspace.clicked.connect(choose_workspace)
        test_button.clicked.connect(test_connection)
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)

        if dialog.exec_() != self.QtWidgets.QDialog.Accepted:
            return
            return

        self.server_url.setText(server_url.text().strip())
        self.api_token.setText(api_token.text().strip())
        self.workspace_root.setText(workspace_root.text().strip())
        self.cache_max_fcstd_files.setValue(cache_max_fcstd_files.value())
        self.cache_max_projects.setValue(cache_max_projects.value())
        self.cache_max_revisions_per_project.setValue(
            cache_max_revisions_per_project.value()
        )
        self.slicer_kind = slicer_kind.itemData(slicer_kind.currentIndex()) or "auto"
        self.slicer_executable = slicer_executable.text().strip()
        self.slicer_extra_args = slicer_extra_args.text().strip() or "[]"
        save_slicer_settings(
            self.slicer_kind,
            self.slicer_executable,
            self.slicer_extra_args,
        )
        self.refresh_projects_background()

    def update_annotation_controls(self):
        annotation = self.selected_annotation()
        has_annotation = annotation is not None and annotation.get("id") is not None
        self.edit_annotation_button.setEnabled(has_annotation)
        self.delete_annotation_button.setEnabled(has_annotation)
        self.resolve_annotation_button.setEnabled(
            has_annotation and annotation.get("status") != "resolved"
        )
        self.reopen_annotation_button.setEnabled(
            has_annotation and annotation.get("status") == "resolved"
        )

    def update_checkout_controls(self):
        if self.server_checkouts:
            self.reveal_active_checkouts()
        self.update_context_actions()

    def mark_checkout_error(self, checkout_id, message):
        if checkout_id is None:
            return
        self.checkout_errors[checkout_id] = str(message)
        self.update_checkout_controls()

    def clear_checkout_error(self, checkout_id):
        if checkout_id is None:
            return
        self.checkout_errors.pop(checkout_id, None)

    def active_checkout_id(self):
        if not isinstance(self.active_checkout, dict):
            return None
        return self.active_checkout.get("id")

    def reset_active_checkout(self):
        self.active_checkout = None
        self.active_checkout_dir = None
        self.active_checkout_root_path = None
        self.checkout_document_names = []
        self.invalidate_checkout_change_state()
        self.update_checkout_controls()

    def clear_revision_context(self):
        self.revision_overview.setPlainText("Keine Revision ausgewählt.")
        self.revision_notes.setPlainText("Keine Revision ausgewählt.")
        self.save_revision_notes_button.setEnabled(False)
        self.revert_revision_notes_button.setEnabled(False)
        self.technical_details.setPlainText("Keine Revision ausgewählt.")
        self.current_annotations = []
        self.annotations.clear()
        self.new_annotation_button.setEnabled(False)
        self.update_annotation_controls()

    def refresh_active_checkouts(self, client=None, *, checkouts=None):
        try:
            if checkouts is None:
                checkouts = (client or self.client()).get_active_checkouts()
        except PLMError as exc:
            self.server_checkouts = []
            self.checkout_tree_items = {}
            self.reset_checkout_tree_markers()
            self.update_context_actions()
            self.set_status(f"PLM-Fehler beim Laden aktiver Checkouts: {exc}")
            return None
        except Exception as exc:
            self.server_checkouts = []
            self.checkout_tree_items = {}
            self.reset_checkout_tree_markers()
            self.update_context_actions()
            self.handle_plm_error(exc, "Aktive Checkouts konnten nicht geladen werden")
            return None

        self.server_checkouts = list(checkouts or [])
        active_ids = {
            checkout.get("id")
            for checkout in self.server_checkouts
            if isinstance(checkout, dict) and checkout.get("id") is not None
        }
        self.checkout_errors = {
            checkout_id: message
            for checkout_id, message in self.checkout_errors.items()
            if checkout_id in active_ids
        }
        self.checkout_tree_items = self.reveal_active_checkouts()
        self.update_context_actions()
        return len(checkouts)
