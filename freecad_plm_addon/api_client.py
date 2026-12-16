import json
import re
import tempfile
from pathlib import Path
from urllib import error, parse, request

from .errors import (
    APIError,
    AuthenticationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from .workspace import sha256_file


def url_origin(url):
    parsed = parse.urlsplit(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("Ungültige HTTP(S)-URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Zugangsdaten sind in Download-URLs nicht erlaubt.")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    return parsed.scheme.lower(), parsed.hostname.lower(), port


class SameOriginRedirectHandler(request.HTTPRedirectHandler):
    def __init__(self, allowed_origin):
        super().__init__()
        self.allowed_origin = allowed_origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            destination = url_origin(newurl)
        except ValueError as exc:
            raise error.HTTPError(newurl, 403, str(exc), headers, fp) from exc
        if destination != self.allowed_origin:
            raise error.HTTPError(
                newurl, 403, "Weiterleitung zu einer fremden Origin abgewiesen.", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PLMClient:
    def __init__(self, base_url, api_token, timeout=30):
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token.strip()
        self.timeout = timeout

    def get_projects(self):
        return self._json("GET", "/api/projects/")["projects"]

    def get_folders(self):
        return self._json("GET", "/api/folders/")["folders"]

    def get_project_documents(self, project_id):
        return self._json("GET", f"/api/projects/{project_id}/documents/")["documents"]

    def get_project_document(self, document_id):
        return self._json("GET", f"/api/documents/{document_id}/")["document"]

    def upload_project_document(self, project_id, file_path, relative_path, note=""):
        fields = {"path": relative_path}
        if note:
            fields["note"] = note
        return self._multipart(
            f"/api/projects/{project_id}/documents/",
            fields,
            "file",
            Path(file_path),
            "application/octet-stream",
        )

    def download_project_document(self, version_id, target_path, sha256):
        return self.download_revision_file(
            self._url(f"/api/document-versions/{version_id}/file/"), target_path, sha256)

    def get_project(self, project_id):
        return self._json("GET", f"/api/projects/{project_id}/")["project"]

    def update_project(self, project_id, data):
        return self._json("POST", f"/api/projects/{project_id}/", data)["project"]

    def import_project(self, zip_path, project_data, snapshot_name, dependency_root_path=""):
        fields = dict(project_data)
        fields["snapshot_name"] = snapshot_name
        if dependency_root_path:
            fields["dependency_root_path"] = dependency_root_path
        return self._multipart(
            "/api/projects/import/",
            fields,
            "file",
            Path(zip_path),
            "application/zip",
        )

    def import_project_snapshot(self, project_id, zip_path, snapshot_name, dependency_root_path="", dependency_revision_id=None):
        return self._multipart(
            f"/api/projects/{project_id}/snapshots/import/",
            {"name": snapshot_name, **({"dependency_root_path": dependency_root_path} if dependency_root_path else {}), **({"dependency_revision_id": str(dependency_revision_id)} if dependency_revision_id else {})},
            "file",
            Path(zip_path),
            "application/zip",
        )

    def get_parts(self, project_id, *, include_view=False):
        response = self._json("GET", f"/api/projects/{project_id}/parts/")
        return response if include_view else response["parts"]

    def create_part(self, project_id, data):
        return self._json("POST", f"/api/projects/{project_id}/parts/", data)["part"]

    def create_fcstd_part(
        self,
        project_id,
        data,
        fcstd_path,
        *,
        checkout_id=None,
        workspace_hint="",
    ):
        fields = dict(data)
        fields["workspace_hint"] = workspace_hint
        if checkout_id is not None:
            fields["checkout_id"] = checkout_id
        return self._multipart(
            f"/api/projects/{project_id}/parts/create-fcstd/",
            fields,
            "file",
            Path(fcstd_path),
            "application/octet-stream",
        )

    def get_part(self, part_id):
        return self._json("GET", f"/api/parts/{part_id}/")

    def create_variant(self, project_id, source_revision_id, data, fcstd_path, *, workspace_hint="", source_snapshot_id=None):
        fields = dict(data)
        fields["source_revision_id"] = source_revision_id
        if source_snapshot_id is not None:
            fields["source_snapshot_id"] = source_snapshot_id
        return self.create_fcstd_part(
            project_id, fields, fcstd_path, workspace_hint=workspace_hint,
        )

    def update_part(self, part_id, data):
        return self._json("POST", f"/api/parts/{part_id}/", data)["part"]

    def get_revision(self, revision_id):
        return self._json("GET", f"/api/revisions/{revision_id}/")["revision"]

    def update_revision_notes(self, revision_id, notes):
        return self._json(
            "POST",
            f"/api/revisions/{revision_id}/notes/",
            {"notes": notes},
        )["revision"]

    def get_revision_manifest(self, revision_id, snapshot_id=None):
        path = f"/api/revisions/{revision_id}/manifest/"
        if snapshot_id is not None:
            path = f"{path}?{parse.urlencode({'snapshot_id': snapshot_id})}"
        return self._json("GET", path)["manifest"]

    def get_slicer_project(self, revision_id):
        return self._json(
            "GET", f"/api/revisions/{revision_id}/slicer-project/"
        )["slicer_project"]

    def create_print_project(self, revision_id, code, name, description="", *, require_new=False):
        result = self._json(
            "POST",
            "/api/print-projects/",
            {
                "revision_id": revision_id,
                "require_new": require_new,
                "code": code,
                "name": name,
                "description": description,
            },
        )
        if require_new and result.get("created") is False:
            raise ConflictError(409, "Dieser Druckprojekt-Code ist bereits vergeben.")
        return result["print_project"]

    def get_print_projects(self):
        return self._json("GET", "/api/print-projects/")["print_projects"]

    def get_print_project_preview(self, url):
        url = parse.urljoin(self.base_url + "/", url)
        response = self._open("GET", url, absolute=True)
        try:
            data = response.read(2 * 1024 * 1024 + 1)
            if len(data) > 2 * 1024 * 1024:
                raise APIError(0, "Vorschaubild ist zu groß.")
            return data
        finally:
            response.close()

    def get_print_project(self, print_project_id):
        return self._json(
            "GET", f"/api/print-projects/{print_project_id}/slicer-project/"
        )["print_project"]

    def sync_print_project(self, print_project_id, project_path, *, base_sha256=""):
        return self._multipart(
            f"/api/print-projects/{print_project_id}/slicer-project/",
            {"base_sha256": base_sha256},
            "file",
            Path(project_path),
            "model/3mf",
        )["print_project"]

    def add_print_project_source(self, print_project_id, source_path, label=""):
        return self._multipart(
            f"/api/print-projects/{print_project_id}/sources/",
            {"label": label},
            "file",
            Path(source_path),
            "model/stl",
        )

    def add_print_project_revision_source(
        self, print_project_id, revision_id, label=""
    ):
        return self._json(
            "POST",
            f"/api/print-projects/{print_project_id}/sources/",
            {"revision_id": revision_id, "label": label},
        )

    def sync_slicer_project(
        self,
        revision_id,
        project_path,
        *,
        base_sha256="",
        label="",
        slicer_name="",
    ):
        return self._multipart(
            f"/api/revisions/{revision_id}/slicer-project/",
            {
                "base_sha256": base_sha256,
                "label": label,
                "slicer_name": slicer_name,
            },
            "file",
            Path(project_path),
            "model/3mf",
        )

    def download_manufacturing_file(self, download_url, target_path, expected_sha256):
        return self.download_revision_file(download_url, target_path, expected_sha256)

    def download_revision_file(self, download_url, target_path, expected_sha256):
        target_path = Path(target_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.exists() and sha256_file(target_path) == expected_sha256:
            return
        response = self._open("GET", download_url, absolute=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=target_path.parent, prefix=f".{target_path.name}.",
                suffix=".tmp", delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(response.read())
            if sha256_file(temporary_path) != expected_sha256:
                raise APIError(0, f"SHA-256 stimmt nicht: {target_path}")
            temporary_path.replace(target_path)
        finally:
            response.close()
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def checkout_revision(self, revision_id, snapshot_id=None, workspace_hint=""):
        payload = {"workspace_hint": workspace_hint}
        if snapshot_id is not None:
            payload["snapshot_id"] = snapshot_id
        return self._json("POST", f"/api/revisions/{revision_id}/checkout/", payload)

    def get_active_checkouts(self):
        return self._json("GET", "/api/checkouts/active/")["checkouts"]

    def get_checkout_manifest(self, checkout_id):
        return self._json("GET", f"/api/checkouts/{checkout_id}/manifest/")

    def add_checkout_file(self, checkout_id, revision_id):
        return self._json(
            "POST",
            f"/api/checkouts/{checkout_id}/files/add/",
            {"revision_id": revision_id},
        )

    def remove_checkout_file(self, checkout_id, path):
        return self._json(
            "POST",
            f"/api/checkouts/{checkout_id}/files/remove/",
            {"path": path},
        )

    def checkin(self, checkout_id, fcstd_path, change_summary):
        return self._multipart(
            f"/api/checkouts/{checkout_id}/checkin/",
            {"change_summary": change_summary},
            "file",
            Path(fcstd_path),
            "application/octet-stream",
        )

    def checkin_files(self, checkout_id, changed_files, change_summary):
        metadata = []
        files = []
        for index, changed_file in enumerate(changed_files):
            field_name = f"file_{index}"
            local_path = Path(changed_file["local_path"])
            metadata.append(
                {
                    "field": field_name,
                    "path": changed_file["path"],
                    "revision_id": changed_file.get("revision_id"),
                    "base_sha256": changed_file.get("base_sha256"),
                    "sha256": changed_file.get("sha256"),
                    "is_root": bool(changed_file.get("is_root")),
                }
            )
            files.append((field_name, local_path, "application/octet-stream"))
        return self._multipart_files(
            f"/api/checkouts/{checkout_id}/checkin/",
            {
                "change_summary": change_summary,
                "files_metadata": json.dumps(metadata, sort_keys=True),
            },
            files,
        )

    def cancel_checkout(self, checkout_id):
        return self._json("POST", f"/api/checkouts/{checkout_id}/cancel/", {})

    def get_annotations(self, part_id):
        return self._json("GET", f"/api/parts/{part_id}/annotations/")["annotations"]

    def create_annotation(self, part_id, data):
        return self._json("POST", f"/api/parts/{part_id}/annotations/", data)["annotation"]

    def update_annotation(self, annotation_id, data):
        return self._json("POST", f"/api/annotations/{annotation_id}/", data)["annotation"]

    def delete_annotation(self, annotation_id):
        return self._json("DELETE", f"/api/annotations/{annotation_id}/")

    def _url(self, path, absolute=False):
        if absolute:
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _headers(self, content_type=None):
        headers = {"Authorization": f"Bearer {self.api_token}"}
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _json(self, method, path, data=None):
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
        response = self._open(method, path, body=body, content_type="application/json")
        try:
            if response.status == 204:
                return {}
            return json.loads(response.read().decode("utf-8"))
        finally:
            response.close()

    def _open(self, method, path, body=None, content_type=None, absolute=False):
        url = self._url(path, absolute=absolute)
        if absolute and url_origin(url) != url_origin(self.base_url):
            raise APIError(400, "Download-URL gehört nicht zum konfigurierten PLM-Server.")
        req = request.Request(
            url,
            data=body,
            headers=self._headers(content_type=content_type),
            method=method,
        )
        try:
            if absolute:
                return self._absolute_urlopen(req)
            return request.urlopen(req, timeout=self.timeout)
        except error.HTTPError as exc:
            self._raise_api_error(exc)

    def _absolute_urlopen(self, req):
        opener = request.build_opener(SameOriginRedirectHandler(url_origin(self.base_url)))
        return opener.open(req, timeout=self.timeout)

    def _raise_api_error(self, exc):
        try:
            raw = exc.read()
        finally:
            exc.close()
        payload = {}
        message = exc.reason or f"HTTP {exc.code}"
        if raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
                message = payload.get("error") or message
            except (UnicodeDecodeError, json.JSONDecodeError):
                text = raw.decode("utf-8", errors="replace")
                if "<html" in text.lower() or "<!doctype html" in text.lower():
                    text = re.sub(r"<[^>]+>", " ", text)
                    text = " ".join(text.split())
                if len(text) > 300:
                    text = f"{text[:300]}..."
                message = f"HTTP {exc.code}: {message}"
                if text:
                    message = f"{message} - {text}"
        error_class = {
            401: AuthenticationError,
            403: PermissionDeniedError,
            404: NotFoundError,
            409: ConflictError,
        }.get(exc.code, APIError)
        raise error_class(exc.code, message, payload)

    def _multipart(self, path, fields, file_field, file_path, content_type):
        return self._multipart_files(
            path,
            fields,
            [(file_field, file_path, content_type)],
        )

    def _multipart_files(self, path, fields, files):
        boundary = "----FreeCADPLMAddonBoundary"
        chunks = []
        for name, value in fields.items():
            chunks.extend(
                [
                    f"--{boundary}\r\n".encode("utf-8"),
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"),
                    str(value).encode("utf-8"),
                    b"\r\n",
                ]
            )
        for file_field, file_path, content_type in files:
            file_path = Path(file_path)
            filename = file_path.name
            chunks.extend(
                [
                    f"--{boundary}\r\n".encode("utf-8"),
                    (
                        f'Content-Disposition: form-data; name="{file_field}"; '
                        f'filename="{filename}"\r\n'
                    ).encode("utf-8"),
                    f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
                    file_path.read_bytes(),
                    b"\r\n",
                ]
            )
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(chunks)
        response = self._open(
            "POST",
            path,
            body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        try:
            return json.loads(response.read().decode("utf-8"))
        finally:
            response.close()
