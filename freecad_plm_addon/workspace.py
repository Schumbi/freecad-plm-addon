import hashlib
import json
import os
import re
import shutil
import tempfile
import unicodedata
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from datetime import datetime
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlparse
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from .errors import APIError, HashMismatchError, WorkspaceError
from .fcstd_appearance import fcstd_appearance_signature

CHECKOUT_METADATA_VERSION = 6
PROJECT_FILE_SUFFIXES = {".fcstd", ".step", ".stp", ".stl"}
MAX_CHECKOUT_DOCUMENTS = 10000
MAX_CHECKOUT_DOCUMENTS_BYTES = 2 * 1024 * 1024 * 1024
NEW_DOCUMENT_IGNORED_SUFFIXES = (
    ".lck",
    ".lock",
    ".tmp",
    ".swp",
    ".swo",
    ".fcstd1",
    ".fcstd2",
    ".fcbak",
)
CHECKOUT_DOCUMENT_BASELINE_FIELDS = (
    "path",
    "document_id",
    "version_id",
    "sha256",
    "size_bytes",
)
IGNORED_DOCUMENT_PROPERTIES = {
    "LastModifiedBy",
    "LastModifiedDate",
    "PLMRevision",
}
IGNORED_DOCUMENT_ATTRIBUTES = {
    "Touched",
    "stamp",
    "status",
}
IGNORED_DOCUMENT_ROOT_ATTRIBUTES = {
    "ProgramVersion",
}
CHECKOUT_FILE_REFERENCE_RE = re.compile(
    r"(?P<prefix>'?)(?:[A-Za-z]:)?[/\\][^'\"<>]*[/\\]checkout-\d+[/\\]files[/\\]"
    r"(?P<filename>[^'\"<>]+?\.FCStd)",
    re.IGNORECASE,
)
FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def safe_relative_path(relative_path, label="Manifest"):
    raw = str(relative_path)
    windows_path = PureWindowsPath(raw)
    path = PurePosixPath(raw.replace("\\", "/"))
    if (
        not raw.strip()
        or "\0" in raw
        or windows_path.drive
        or windows_path.root
        or path.is_absolute()
        or ".." in path.parts
    ):
        raise WorkspaceError(f"Unsicherer {label}-Pfad: {relative_path}")
    return path


def safe_join(root, relative_path):
    root = Path(root)
    path = safe_relative_path(relative_path)
    resolved_root = root.resolve()
    candidate = root.joinpath(*path.parts)
    try:
        candidate.resolve().relative_to(resolved_root)
    except ValueError:
        raise WorkspaceError(f"Unsicherer Manifest-Pfad: {relative_path}")
    return candidate


def safe_zip_path(path):
    return str(safe_relative_path(path, label="ZIP"))


def safe_document_path(path):
    """Validate a project document path used directly inside the files root."""
    raw = str(path)
    normalized = safe_relative_path(raw, label="Projektdatei")
    text = normalized.as_posix()
    invalid_characters = set('<>:"|?*')
    if (
        raw.endswith(("/", "\\"))
        or "//" in raw.replace("\\", "/")
        or text in ("", ".")
        or text.endswith("/")
        or len(text) > 500
        or len(normalized.name) > 255
        or any(len(part) > 255 for part in normalized.parts)
        or any(
            part == "."
            for part in raw.replace("\\", "/").split("/")
        )
    ):
        raise WorkspaceError(f"Ungültiger Projektdatei-Pfad: {path}")
    for part in normalized.parts:
        if (
            any(character in invalid_characters or ord(character) < 32 for character in part)
            or part.rstrip(" .") != part
        ):
            raise WorkspaceError(f"Ungültiger Projektdatei-Pfad: {path}")
    return normalized


def document_path_key(path):
    """Portable comparison key: normalized Unicode and casefolded POSIX path."""
    text = unicodedata.normalize("NFC", str(path).replace("\\", "/")).casefold()
    return text


def checkout_path_conflicts(revision_paths, document_paths):
    """Return file/file or file/directory conflicts, or an empty list."""
    groups = (
        ("revision", [str(path) for path in revision_paths]),
        ("project file", [str(path) for path in document_paths]),
    )
    owners = {}
    for kind, paths in groups:
        for path in paths:
            key = document_path_key(path)
            if key in owners:
                return [path, owners[key][1]]
            owners[key] = (kind, path)
    parts_by_key = {}
    for key, (_kind, path) in owners.items():
        parts_by_key.setdefault(key, key.split("/"))
    for key, (kind, path) in owners.items():
        parts = parts_by_key[key]
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            if parent in owners:
                return [path, owners[parent][1]]
    return []


def _ensure_safe_document_target(root, relative_path):
    root = Path(root)
    path = safe_document_path(relative_path)
    current = root
    for part in path.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise WorkspaceError(f"Projektdatei-Pfad enthält einen Symlink: {relative_path}")
        if current.exists() and not current.is_dir():
            raise WorkspaceError(
                f"Projektdatei kollidiert mit Checkout-Pfad: {relative_path}"
            )
    target = root.joinpath(*path.parts)
    if target.exists() and target.is_symlink():
        raise WorkspaceError(f"Projektdatei ist ein Symlink: {relative_path}")
    if target.exists() and not target.is_file():
        raise WorkspaceError(f"Projektdatei ist keine reguläre Datei: {relative_path}")
    return target


def _manifest_document(item):
    if not isinstance(item, dict):
        raise WorkspaceError("Ungültiges Checkout-Manifest: Projektdatei ist kein Objekt.")
    path = str(item.get("path") or "")
    safe_document_path(path)
    sha256 = str(item.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise WorkspaceError(f"Ungültiger SHA-256 im Checkout-Manifest: {path}")
    try:
        size_bytes = int(item.get("size_bytes"))
        document_id = int(item.get("document_id"))
        version_id = int(item.get("version_id"))
    except (TypeError, ValueError) as exc:
        raise WorkspaceError(f"Ungültige Projektdatei im Checkout-Manifest: {path}") from exc
    if size_bytes < 0:
        raise WorkspaceError(f"Ungültige Dateigröße im Checkout-Manifest: {path}")
    return {
        "path": path,
        "document_id": document_id,
        "version_id": version_id,
        "version_number": item.get("version_number"),
        "filename": item.get("filename"),
        "sha256": sha256,
        "size_bytes": size_bytes,
        "download_url": item.get("download_url"),
    }


def checkout_manifest_documents(manifest):
    """Return (mode, documents) for a checkout manifest.

    ``mode`` is ``legacy`` when the server does not send the new fields,
    ``unpinned`` for old checkouts without a baseline, and ``pinned`` for
    checkouts whose active project documents were fixed at creation time.
    """
    if (
        not isinstance(manifest, dict)
        or "documents_pinned" not in manifest
        or "documents" not in manifest
    ):
        return "legacy", []
    pinned = manifest.get("documents_pinned")
    if not isinstance(pinned, bool):
        raise WorkspaceError(
            "Ungültiges Checkout-Manifest: documents_pinned muss true oder false sein."
        )
    raw_documents = manifest.get("documents")
    if raw_documents is None:
        raw_documents = []
    if not isinstance(raw_documents, list):
        raise WorkspaceError("Ungültiges Checkout-Manifest: documents ist keine Liste.")
    documents = [_manifest_document(item) for item in raw_documents]
    documents.sort(key=lambda item: item["path"])
    if not pinned:
        if documents:
            raise WorkspaceError(
                "Ungültiges Checkout-Manifest: Alt-Checkout enthält Projektdateien."
            )
        return "unpinned", []
    if len(documents) > MAX_CHECKOUT_DOCUMENTS:
        raise WorkspaceError(
            f"Checkout enthält mehr als {MAX_CHECKOUT_DOCUMENTS} Projektdateien."
        )
    total_bytes = sum(item["size_bytes"] for item in documents)
    if total_bytes > MAX_CHECKOUT_DOCUMENTS_BYTES:
        raise WorkspaceError("Checkout enthält mehr als 2 GiB gepinnte Projektdateien.")
    return "pinned", documents


def checkout_document_baseline(documents):
    return [
        {field: item[field] for field in CHECKOUT_DOCUMENT_BASELINE_FIELDS}
        for item in documents
        if item.get("path")
    ]


def validate_checkout_manifest(manifest):
    """Validate all paths before any file or metadata is written."""
    if not isinstance(manifest, dict):
        raise WorkspaceError("Ungültiges Checkout-Manifest.")
    mode, documents = checkout_manifest_documents(manifest)
    revision_paths = []
    for item in manifest.get("files") or []:
        if not isinstance(item, dict) or not item.get("path"):
            raise WorkspaceError("Ungültiges Checkout-Manifest: Datei ohne Pfad.")
        safe_relative_path(item["path"])
        revision_paths.append(item["path"])
    conflicts = checkout_path_conflicts(
        revision_paths, [item["path"] for item in documents]
    )
    if conflicts:
        raise WorkspaceError(
            "Projektdatei kollidiert mit Checkout-Pfad: "
            f"{' / '.join(conflicts)}. Checkout nicht angelegt."
        )
    return mode, documents


def checkout_metadata_document_mode(metadata):
    if not isinstance(metadata, dict) or "documents_pinned" not in metadata:
        return "legacy"
    if not metadata.get("documents_pinned"):
        return "unpinned"
    if not isinstance(metadata.get("documents"), list):
        return "legacy"
    return "pinned"


def collect_project_fcstd_files(source_dir):
    source_dir = Path(source_dir).expanduser()
    if not source_dir.exists() or not source_dir.is_dir():
        raise WorkspaceError(f"Projektordner existiert nicht: {source_dir}")

    files = []
    for path in source_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in PROJECT_FILE_SUFFIXES:
            continue
        relative_path = safe_zip_path(path.relative_to(source_dir).as_posix())
        files.append((relative_path, path))

    files.sort(key=lambda item: item[0])

    if not files:
        raise WorkspaceError("Projektordner enthält keine unterstützten CAD-Dateien.")
    return files


def build_project_import_zip(source_dir, target_path):
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    source_dir = Path(source_dir).expanduser().resolve()
    if not source_dir.is_dir():
        raise WorkspaceError(f"Projektordner existiert nicht: {source_dir}")
    files = []
    for local_path in source_dir.rglob("*"):
        if local_path.is_symlink() or not local_path.is_file():
            continue
        relative_path = safe_zip_path(local_path.relative_to(source_dir).as_posix())
        files.append((relative_path, local_path))
    files.sort(key=lambda item: item[0])
    if not files:
        raise WorkspaceError("Projektordner enthält keine Dateien.")
    with ZipFile(target_path, "w") as archive:
        for relative_path, local_path in files:
            archive.write(local_path, relative_path)
    return [relative_path for relative_path, _local_path in files]


def import_archive_root(base_root, server_url, project_code):
    return (
        Path(base_root).expanduser()
        / "imported"
        / server_slug(server_url)
        / project_code
    )


def archived_import_dir(base_root, server_url, project_code, source_dir, now=None):
    source_dir = Path(source_dir).expanduser()
    if not source_dir.name:
        raise WorkspaceError("Importordner hat keinen gueltigen Namen.")

    timestamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    root = import_archive_root(base_root, server_url, project_code)
    target = root / f"{timestamp}-{source_dir.name}"
    candidate = target
    index = 2
    while candidate.exists():
        candidate = root / f"{target.name}-{index}"
        index += 1
    return candidate


def archive_import_source_dir(source_dir, base_root, server_url, project_code, now=None):
    source_dir = Path(source_dir).expanduser().resolve()
    if not source_dir.exists() or not source_dir.is_dir():
        raise WorkspaceError(f"Importordner existiert nicht: {source_dir}")

    target = archived_import_dir(
        base_root,
        server_url,
        project_code,
        source_dir,
        now=now,
    ).resolve()
    if target == source_dir:
        raise WorkspaceError("Importordner kann nicht in sich selbst archiviert werden.")
    try:
        target.relative_to(source_dir)
    except ValueError:
        pass
    else:
        raise WorkspaceError("Archivziel liegt innerhalb des Importordners.")

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source_dir), str(target))
    return target


def server_slug(server_url):
    parsed = urlparse(server_url)
    host = parsed.netloc or parsed.path
    slug = re.sub(r"[^A-Za-z0-9]+", "-", host).strip("-").lower()
    return slug or "server"


def checkout_dir(base_root, server_url, project_code, checkout_id):
    return (
        Path(base_root).expanduser()
        / server_slug(server_url)
        / project_code
        / f"checkout-{checkout_id}"
    )


def readonly_revision_dir(base_root, server_url, project_code, revision_id):
    return (
        Path(base_root).expanduser()
        / server_slug(server_url)
        / project_code
        / "readonly"
        / f"revision-{revision_id}"
    )


def readonly_root(base_root, server_url):
    return Path(base_root).expanduser() / server_slug(server_url)


def safe_download_filename(filename, default="revision.FCStd"):
    name = Path(str(filename or "")).name.strip()
    if not name or name in (".", ".."):
        return default
    return name


def touch_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)


def _mtime(path):
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0


def _readonly_project_dirs(server_root):
    server_root = Path(server_root)
    if not server_root.exists():
        return []
    projects = []
    for project_dir in server_root.iterdir():
        readonly = project_dir / "readonly"
        if project_dir.is_dir() and readonly.is_dir():
            projects.append(project_dir)
    return projects


def _readonly_revision_dirs(project_dir):
    readonly = Path(project_dir) / "readonly"
    if not readonly.is_dir():
        return []
    return [
        revision_dir
        for revision_dir in readonly.iterdir()
        if revision_dir.is_dir() and revision_dir.name.startswith("revision-")
    ]


def _project_cache_mtime(project_dir):
    revisions = _readonly_revision_dirs(project_dir)
    if revisions:
        return max(_mtime(revision) for revision in revisions)
    return _mtime(Path(project_dir) / "readonly")


def _fcstd_count(project_dirs):
    count = 0
    for project_dir in project_dirs:
        readonly = Path(project_dir) / "readonly"
        if not readonly.is_dir():
            continue
        count += sum(
            1
            for path in readonly.rglob("*")
            if path.is_file() and path.suffix.lower() in PROJECT_FILE_SUFFIXES
        )
    return count


def _remove_readonly_project(project_dir):
    shutil.rmtree(Path(project_dir) / "readonly", ignore_errors=True)


def prune_readonly_cache(
    base_root,
    server_url,
    current_project_code=None,
    current_revision_id=None,
    max_fcstd_files=20,
    max_projects=5,
    max_revisions_per_project=5,
):
    server_root = readonly_root(base_root, server_url)
    projects = _readonly_project_dirs(server_root)
    current_project_dir = server_root / str(current_project_code) if current_project_code else None
    current_revision_dir = (
        current_project_dir / "readonly" / f"revision-{current_revision_id}"
        if current_project_dir is not None and current_revision_id is not None
        else None
    )

    removed = []

    for project_dir in list(projects):
        revisions = sorted(_readonly_revision_dirs(project_dir), key=_mtime)
        while len(revisions) > max_revisions_per_project:
            candidate = next((path for path in revisions if path != current_revision_dir), None)
            if candidate is None:
                break
            shutil.rmtree(candidate, ignore_errors=True)
            removed.append(candidate)
            revisions.remove(candidate)

    projects = _readonly_project_dirs(server_root)
    while len(projects) > max_projects:
        candidates = [path for path in projects if path != current_project_dir]
        if not candidates:
            break
        candidate = min(candidates, key=_project_cache_mtime)
        _remove_readonly_project(candidate)
        removed.append(candidate / "readonly")
        projects.remove(candidate)

    projects = _readonly_project_dirs(server_root)
    while _fcstd_count(projects) > max_fcstd_files:
        candidates = [path for path in projects if path != current_project_dir]
        if not candidates:
            break
        candidate = min(candidates, key=_project_cache_mtime)
        _remove_readonly_project(candidate)
        removed.append(candidate / "readonly")
        projects.remove(candidate)

    return removed


def write_manifest(path, manifest):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    (path / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def read_manifest(path):
    return json.loads((Path(path) / "manifest.json").read_text(encoding="utf-8"))


def document_source_revision(path, workspace_root, server_url, *, with_context=False):
    """Resolve the actual open document, rather than trusting the browser selection."""
    path = Path(path).resolve()
    server_root = (Path(workspace_root).expanduser() / server_slug(server_url)).resolve()
    if not path.is_relative_to(server_root):
        raise WorkspaceError("Bitte die Ausgangsrevision aus diesem PLM in FreeCAD öffnen.")
    for directory in path.parents:
        if directory == server_root:
            break
        if not (directory / "manifest.json").is_file():
            continue
        manifest = read_manifest(directory)
        for entry in manifest.get("files", []):
            if safe_join(directory / "files", entry["path"]).resolve() == path:
                return (entry["revision_id"], directory, manifest) if with_context else entry["revision_id"]
        break
    raise WorkspaceError("Das aktive Dokument gehört zu keiner bekannten PLM-Revision.")


def _atomic_write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_checkout_metadata(path, metadata):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        path / "checkout.json",
        json.dumps(metadata, indent=2, sort_keys=True),
    )


def read_checkout_metadata(path):
    return json.loads((Path(path) / "checkout.json").read_text(encoding="utf-8"))


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def next_revision_code(revision_code):
    match = re.fullmatch(r"R(\d{4})", str(revision_code or ""))
    if match is None:
        raise WorkspaceError(f"Ungueltiger Revisionscode: {revision_code}")
    return f"R{int(match.group(1)) + 1:04d}"


def files_root(path):
    return Path(path) / "files"


def removable_manifest_files(manifest):
    return [item for item in manifest.get("files", []) if not item.get("is_root")]


def delete_checkout_manifest_file(path, relative_path):
    root = files_root(path)
    target = safe_join(root, relative_path)
    if target.exists():
        target.chmod(0o644)
        target.unlink()
    parent = target.parent
    while parent != root and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
    return target


def download_manifest_files(client, manifest, path):
    target_root = files_root(path)
    downloaded = []
    for item in manifest["files"]:
        target = safe_join(target_root, item["path"])
        if target.exists():
            target.chmod(0o644)
        client.download_revision_file(item["download_url"], target, item["sha256"])
        if sha256_file(target) != item["sha256"]:
            raise HashMismatchError(f"SHA-256 stimmt nicht: {target}")
        downloaded.append(target)
    return downloaded


def ensure_checkout_manifest_files(client, manifest, path):
    target_root = files_root(path)
    downloaded = []
    for item in manifest["files"]:
        target = safe_join(target_root, item["path"])
        if target.exists():
            target.chmod(0o644)
            continue
        client.download_revision_file(item["download_url"], target, item["sha256"])
        if sha256_file(target) != item["sha256"]:
            raise HashMismatchError(f"SHA-256 stimmt nicht: {target}")
        downloaded.append(target)
    return downloaded


def _ensure_safe_document_root(target_root):
    target_root = Path(target_root)
    if target_root.is_symlink():
        raise WorkspaceError(f"Projektdatei-Ordner ist ein Symlink: {target_root}")
    return target_root


def ensure_checkout_document_files(client, manifest, path):
    """Download pinned project documents without overwriting local files."""
    _mode, documents = validate_checkout_manifest(manifest)
    target_root = _ensure_safe_document_root(files_root(path))
    downloaded = []
    for item in documents:
        target = _ensure_safe_document_target(target_root, item["path"])
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        _ensure_safe_document_target(target_root, item["path"])
        try:
            client.download_project_document(
                item["version_id"], target, item["sha256"]
            )
        except APIError as exc:
            if "SHA-256" in str(exc):
                raise WorkspaceError(
                    f"SHA-256 oder Dateigröße stimmt nicht: {target}"
                ) from exc
            raise
        if not target.is_file() or target.is_symlink():
            raise WorkspaceError(f"Projektdatei ist keine reguläre Datei: {item['path']}")
        if target.stat().st_size != item["size_bytes"] or sha256_file(target) != item["sha256"]:
            target.unlink(missing_ok=True)
            raise WorkspaceError(f"SHA-256 oder Dateigröße stimmt nicht: {target}")
        downloaded.append(target)
    return downloaded


def _ignored_new_document_name(name):
    lower = str(name).lower()
    if lower.startswith(".") or lower.endswith("~"):
        return True
    return any(lower.endswith(suffix) for suffix in NEW_DOCUMENT_IGNORED_SUFFIXES)


def _path_has_hidden_segment(relative_path):
    return any(part.startswith(".") for part in PurePosixPath(relative_path).parts)


def _upload_journal_hashes(metadata):
    """Read path-bound upload hashes from the optional journal, tolerantly."""
    journal = {}
    uploads = metadata.get("uploads") if isinstance(metadata, dict) else None
    if not isinstance(uploads, list):
        return journal
    for entry in uploads:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        sha256 = entry.get("sha256")
        if not isinstance(path, str) or not isinstance(sha256, str):
            continue
        if not path or not sha256:
            continue
        journal.setdefault(document_path_key(path), set()).add(sha256.lower())
    return journal


def document_candidates(manifest, metadata, path):
    """Collect changed, missing and new project files for a checkout."""
    mode = checkout_metadata_document_mode(metadata)
    result = {
        "mode": mode,
        "changed": [],
        "deleted": [],
        "new": [],
        "ignored": [],
    }
    if mode != "pinned":
        return result

    upload_hashes = _upload_journal_hashes(metadata)
    target_root = _ensure_safe_document_root(files_root(path))
    baseline = metadata.get("documents") or []
    baseline_by_key = {}
    for item in baseline:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        safe_document_path(item["path"])
        baseline_by_key[document_path_key(item["path"])] = item

    revision_keys = {
        document_path_key(item["path"])
        for item in (manifest or {}).get("files") or []
        if isinstance(item, dict) and item.get("path")
    }

    for key, item in sorted(baseline_by_key.items()):
        target = _ensure_safe_document_target(target_root, item["path"])
        if not target.exists():
            result["deleted"].append(
                {
                    "path": item["path"],
                    "status": "deleted",
                    "document_id": item.get("document_id"),
                    "version_id": item.get("version_id"),
                }
            )
            continue
        digest = sha256_file(target)
        size_bytes = target.stat().st_size
        if digest != item.get("sha256") or size_bytes != item.get("size_bytes"):
            if digest.lower() in upload_hashes.get(key, ()):
                # Same content was already uploaded; journal suppresses it
                # until the file changes again.
                continue
            result["changed"].append(
                {
                    "path": item["path"],
                    "status": "changed",
                    "local_path": target,
                    "sha256": digest,
                    "base_sha256": item.get("sha256"),
                    "size_bytes": size_bytes,
                    "document_id": item.get("document_id"),
                    "version_id": item.get("version_id"),
                }
            )

    new_files = []
    if target_root.exists():
        for directory, dirnames, filenames in os.walk(target_root, followlinks=False):
            base = Path(directory)
            kept_dirs = []
            for name in dirnames:
                candidate = base / name
                relative = candidate.relative_to(target_root).as_posix()
                if name.startswith("."):
                    continue
                if candidate.is_symlink():
                    result["ignored"].append(relative + "/")
                    continue
                kept_dirs.append(name)
            dirnames[:] = kept_dirs
            for name in filenames:
                if _ignored_new_document_name(name):
                    continue
                candidate = base / name
                relative = candidate.relative_to(target_root).as_posix()
                if _path_has_hidden_segment(relative):
                    continue
                if candidate.is_symlink() or not candidate.is_file():
                    result["ignored"].append(relative)
                    continue
                key = document_path_key(relative)
                if key in revision_keys or key in baseline_by_key:
                    continue
                if candidate.suffix.lower() in PROJECT_FILE_SUFFIXES:
                    continue
                try:
                    safe_document_path(relative)
                except WorkspaceError:
                    result["ignored"].append(relative)
                    continue
                digest = sha256_file(candidate)
                if digest.lower() in upload_hashes.get(key, ()):
                    continue
                new_files.append(
                    {
                        "path": relative,
                        "status": "new",
                        "local_path": candidate,
                        "sha256": digest,
                        "size_bytes": candidate.stat().st_size,
                    }
                )

    all_paths = [item["path"] for item in new_files]
    occupied_paths = [
        item["path"]
        for item in (manifest or {}).get("files") or []
        if isinstance(item, dict) and item.get("path")
    ]
    occupied_paths.extend(item["path"] for item in baseline_by_key.values())
    conflict = checkout_path_conflicts(occupied_paths, all_paths)
    if conflict:
        raise WorkspaceError(
            "Projektdatei kollidiert mit Checkout-Pfad: "
            f"{' / '.join(conflict)}. Upload nicht gestartet."
        )
    if len(new_files) > MAX_CHECKOUT_DOCUMENTS:
        raise WorkspaceError(
            f"Zu viele neue Projektdateien: {len(new_files)}. "
            f"Maximal {MAX_CHECKOUT_DOCUMENTS} werden unterstützt."
        )
    new_files.sort(key=lambda item: item["path"])
    result["new"] = new_files
    return result


def append_checkout_upload(metadata, checkout_path, path, sha256, version):
    version = version if isinstance(version, dict) else {}
    entry = {
        "path": path,
        "sha256": sha256,
        "version_id": version.get("id"),
        "version_number": version.get("number"),
        "document_id": version.get("document_id"),
    }
    uploads = metadata.get("uploads")
    if not isinstance(uploads, list):
        uploads = []
    uploads.append(entry)
    metadata["uploads"] = uploads
    write_checkout_metadata(checkout_path, metadata)
    return entry


@contextmanager
def document_upload_copies(candidates):
    """Copy project files to private temporary paths and verify them again."""
    with TemporaryDirectory(prefix="plm-document-upload-") as directory:
        copies = []
        for index, item in enumerate(candidates):
            source = Path(item["local_path"])
            if source.is_symlink() or not source.is_file():
                raise WorkspaceError(
                    f"Projektdatei ist keine reguläre Datei: {item.get('path')}"
                )
            target = Path(directory) / str(index) / source.name
            target.parent.mkdir()
            shutil.copyfile(source, target)
            if (
                sha256_file(target) != item["sha256"]
                or target.stat().st_size != item["size_bytes"]
                or sha256_file(source) != item["sha256"]
            ):
                raise WorkspaceError(
                    f"Datei wurde während des Check-ins geändert: {item.get('path')}. "
                    "Bitte erneut einchecken."
                )
            copies.append({**item, "local_path": target})
        yield copies


def _hash_zip_members(path, include_member):
    digest = hashlib.sha256()
    matched = False
    try:
        with ZipFile(path) as archive:
            names = sorted(name for name in archive.namelist() if include_member(name))
            for name in names:
                matched = True
                encoded_name = name.encode("utf-8")
                digest.update(len(encoded_name).to_bytes(8, "big"))
                digest.update(encoded_name)
                content = archive.read(name)
                digest.update(len(content).to_bytes(8, "big"))
                digest.update(content)
    except BadZipFile as exc:
        raise WorkspaceError(f"Ungueltige FCStd-Datei: {path}") from exc

    return digest.hexdigest() if matched else None


def _is_brep_member(name):
    lower = str(name).lower()
    return lower.endswith(".brp") or lower.endswith(".brep")


def _normalize_checkout_file_references(value):
    return CHECKOUT_FILE_REFERENCE_RE.sub(
        lambda match: f"{match.group('prefix')}{match.group('filename')}",
        value,
    )


def _normalize_document_attribute_value(value):
    value = _normalize_checkout_file_references(value)
    if not FLOAT_RE.match(value):
        return value

    try:
        number = float(value)
    except ValueError:
        return value
    if abs(number) < 1e-9:
        return "0"
    return format(number, ".12g")


def _is_default_fuzzy_tolerance(property_node):
    if property_node.attrib.get("name") != "FuzzyTolerance":
        return False
    value_node = property_node.find("./Float")
    if value_node is None:
        return False
    try:
        return float(value_node.attrib.get("value", "")) == -1.0
    except ValueError:
        return False


def _remove_redundant_object_properties(root):
    for properties_node in root.findall("./ObjectData/Object/Properties"):
        properties = list(properties_node.findall("./Property"))
        properties_by_name = {
            property_node.attrib.get("name"): property_node
            for property_node in properties
        }

        # FreeCAD 1.1.3 adds the disabled default to older PartDesign features.
        # A non-default value remains model-relevant and is kept.
        for property_node in properties:
            if _is_default_fuzzy_tolerance(property_node):
                properties_node.remove(property_node)

        # AttacherType stores the semantic engine class. AttacherEngine is a
        # redundant enum whose numeric index was rewritten between 1.1 builds.
        attacher_type = properties_by_name.get("AttacherType")
        attacher_engine = properties_by_name.get("AttacherEngine")
        type_value = (
            attacher_type.find("./String") if attacher_type is not None else None
        )
        if (
            attacher_engine is not None
            and type_value is not None
            and str(type_value.attrib.get("value") or "").strip()
        ):
            properties_node.remove(attacher_engine)

        properties_node.attrib["Count"] = str(
            len(properties_node.findall("./Property"))
        )


def normalized_document_xml(document_xml):
    try:
        root = ElementTree.fromstring(document_xml)
    except ElementTree.ParseError as exc:
        raise WorkspaceError("Document.xml konnte nicht gelesen werden.") from exc

    for name in IGNORED_DOCUMENT_ROOT_ATTRIBUTES:
        root.attrib.pop(name, None)

    properties_node = root.find("./Properties")
    if properties_node is not None:
        for property_node in list(properties_node.findall("./Property")):
            if property_node.attrib.get("name") in IGNORED_DOCUMENT_PROPERTIES:
                properties_node.remove(property_node)
        properties_node.attrib["Count"] = str(len(properties_node.findall("./Property")))

    _remove_redundant_object_properties(root)

    for node in root.iter():
        for name in IGNORED_DOCUMENT_ATTRIBUTES:
            node.attrib.pop(name, None)
        for name, value in list(node.attrib.items()):
            node.attrib[name] = _normalize_document_attribute_value(value)
        node.attrib = dict(sorted(node.attrib.items()))
        if node.text is not None and not node.text.strip():
            node.text = None
        if node.tail is not None and not node.tail.strip():
            node.tail = None

    return ElementTree.tostring(root, encoding="utf-8")


def fcstd_technical_hashes(path, *, include_brep=True):
    try:
        with ZipFile(path) as archive:
            if "Document.xml" not in archive.namelist():
                raise WorkspaceError(f"Document.xml fehlt in {path}")
            document_xml = normalized_document_xml(archive.read("Document.xml"))
            appearance_sha256 = fcstd_appearance_signature(archive)
    except BadZipFile as exc:
        raise WorkspaceError(f"Ungueltige FCStd-Datei: {path}") from exc
    except (ElementTree.ParseError, KeyError) as exc:
        raise WorkspaceError(f"FCStd-Darstellungseigenschaften konnten nicht gelesen werden: {path}") from exc

    return {
        "document_sha256": hashlib.sha256(document_xml).hexdigest(),
        "appearance_sha256": appearance_sha256,
        "brep_sha256": _hash_zip_members(path, _is_brep_member) if include_brep else None,
    }


def manifest_file_format(item):
    file_format = str(item.get("file_format") or "").strip().lower()
    if file_format:
        return file_format
    suffix = PurePosixPath(item.get("path") or "").suffix.lower()
    return {
        ".fcstd": "fcstd",
        ".step": "step",
        ".stp": "step",
        ".stl": "stl",
    }.get(suffix, "")


def checkout_file_metadata(item, target):
    metadata = {
        "path": item["path"],
        "revision_id": item.get("revision_id"),
        "revision_code": item.get("revision_code"),
        "file_format": manifest_file_format(item),
    }
    if metadata["file_format"] == "fcstd":
        metadata.update(fcstd_technical_hashes(target))
    else:
        metadata["sha256"] = sha256_file(target)
    return metadata


def build_checkout_metadata(manifest, path):
    target_root = files_root(path)
    files = []
    for item in manifest["files"]:
        target = safe_join(target_root, item["path"])
        if not target.exists():
            raise WorkspaceError(f"Checkout-Datei fehlt: {target}")
        files.append(checkout_file_metadata(item, target))
    metadata = {"version": CHECKOUT_METADATA_VERSION, "files": files}
    mode, documents = checkout_manifest_documents(manifest)
    if mode != "legacy":
        metadata["documents_pinned"] = mode == "pinned"
        metadata["documents"] = checkout_document_baseline(documents)
    return metadata


def _carry_checkout_document_sections(manifest, metadata, result):
    mode, documents = checkout_manifest_documents(manifest)
    if mode != "legacy":
        result["documents_pinned"] = mode == "pinned"
        result["documents"] = checkout_document_baseline(documents)
    else:
        for key in ("documents_pinned", "documents"):
            if key in metadata:
                result[key] = metadata[key]
    if isinstance(metadata.get("uploads"), list):
        result["uploads"] = metadata["uploads"]
    return result


def merge_checkout_metadata(manifest, metadata, path):
    if metadata.get("version") != CHECKOUT_METADATA_VERSION:
        raise WorkspaceError(
            "Checkout-Metadaten sind veraltet. Bitte Checkout abbrechen und neu auschecken."
        )
    existing_by_path = {
        item.get("path"): item
        for item in metadata.get("files", [])
        if isinstance(item, dict) and item.get("path")
    }
    target_root = files_root(path)
    files = []
    for item in manifest["files"]:
        existing = existing_by_path.get(item["path"])
        if existing and existing.get("revision_id") == item.get("revision_id"):
            files.append(existing)
            continue
        target = safe_join(target_root, item["path"])
        if not target.exists():
            raise WorkspaceError(f"Checkout-Datei fehlt: {target}")
        files.append(checkout_file_metadata(item, target))
    return _carry_checkout_document_sections(
        manifest,
        metadata,
        {"version": CHECKOUT_METADATA_VERSION, "files": files},
    )


def ensure_checkout_metadata(manifest, path):
    metadata_path = Path(path) / "checkout.json"
    if not metadata_path.exists():
        raise WorkspaceError(
            "Checkout-Metadaten fehlen. Bitte Checkout abbrechen und neu auschecken."
        )
    metadata = read_checkout_metadata(path)
    if metadata.get("version") != CHECKOUT_METADATA_VERSION:
        raise WorkspaceError(
            "Checkout-Metadaten sind veraltet. Bitte Checkout abbrechen und neu auschecken."
        )
    return metadata


def ensure_checkout_document_baseline(manifest, metadata, path):
    """Add a missing document baseline from a verified manifest only."""
    mode, documents = checkout_manifest_documents(manifest)
    if mode == "legacy":
        return metadata
    expected = checkout_document_baseline(documents)
    if (
        metadata.get("documents_pinned") == (mode == "pinned")
        and metadata.get("documents") == expected
    ):
        return metadata
    updated = dict(metadata)
    updated["documents_pinned"] = mode == "pinned"
    updated["documents"] = expected
    write_checkout_metadata(path, updated)
    return updated


def changed_manifest_files(manifest, path):
    target_root = files_root(path)
    changed = []
    for item in manifest["files"]:
        target = safe_join(target_root, item["path"])
        if not target.exists():
            raise WorkspaceError(f"Checkout-Datei fehlt: {target}")
        digest = sha256_file(target)
        if digest == item["sha256"]:
            continue
        changed.append(
            {
                "path": item["path"],
                "local_path": target,
                "revision_id": item.get("revision_id"),
                "revision_code": item.get("revision_code"),
                "base_sha256": item.get("sha256"),
                "sha256": digest,
                "is_root": bool(item.get("is_root")),
            }
        )
    return changed


def _checkout_metadata_by_path(metadata):
    return {
        item.get("path"): item
        for item in metadata.get("files", [])
        if item.get("path")
    }


def technically_changed_manifest_files(manifest, metadata, path):
    target_root = files_root(path)
    metadata_by_path = _checkout_metadata_by_path(metadata)
    changed = []
    for item in manifest["files"]:
        manifest_path = item["path"]
        base = metadata_by_path.get(manifest_path)
        if base is None:
            raise WorkspaceError(f"Checkout-Metadaten fehlen: {manifest_path}")
        target = safe_join(target_root, manifest_path)
        if not target.exists():
            raise WorkspaceError(f"Checkout-Datei fehlt: {target}")
        if manifest_file_format(item) != "fcstd":
            if sha256_file(target) != base.get("sha256"):
                raise WorkspaceError(
                    f"Externe CAD-Datei wurde lokal verändert: {manifest_path}. "
                    "STEP- und STL-Dateien sind im Checkout schreibgeschützt."
                )
            continue
        technical_hashes = fcstd_technical_hashes(target, include_brep=False)
        if (
            technical_hashes["document_sha256"] == base.get("document_sha256")
            and (
                technical_hashes["appearance_sha256"] == base.get("appearance_sha256")
                if "appearance_sha256" in base
                # Old checkouts have no appearance baseline. Send byte changes
                # to the server, which compares with the immutable source;
                # never replace the baseline with the already edited file.
                else sha256_file(target) == item.get("sha256")
            )
        ):
            continue
        digest = sha256_file(target)
        changed.append(
            {
                "path": manifest_path,
                "local_path": target,
                "revision_id": item.get("revision_id"),
                "revision_code": item.get("revision_code"),
                "base_sha256": item.get("sha256"),
                "sha256": digest,
                "is_root": bool(item.get("is_root")),
                **technical_hashes,
            }
        )
    return changed


def set_document_string_property(document_xml, name, value):
    root = ElementTree.fromstring(document_xml)
    properties_node = root.find("./Properties")
    if properties_node is None:
        properties_node = ElementTree.SubElement(root, "Properties")

    property_node = None
    for candidate in properties_node.findall("./Property"):
        if candidate.attrib.get("name") == name:
            property_node = candidate
            break

    if property_node is None:
        property_node = ElementTree.SubElement(
            properties_node,
            "Property",
            {"name": name, "type": "App::PropertyString"},
        )
    else:
        property_node.attrib["type"] = "App::PropertyString"

    for child in list(property_node):
        property_node.remove(child)
    ElementTree.SubElement(property_node, "String", {"value": value})
    properties_node.attrib["Count"] = str(len(properties_node.findall("./Property")))
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def set_fcstd_plm_revision(path, revision_code):
    path = Path(path)
    try:
        original_data = path.read_bytes()
        source = BytesIO(original_data)
        target = BytesIO()
        with ZipFile(source) as archive:
            if "Document.xml" not in archive.namelist():
                raise WorkspaceError(f"Document.xml fehlt in {path}")
            updated_document_xml = set_document_string_property(
                archive.read("Document.xml"),
                "PLMRevision",
                revision_code,
            )

            with ZipFile(target, "w") as updated_archive:
                for info in archive.infolist():
                    content = (
                        updated_document_xml
                        if info.filename == "Document.xml"
                        else archive.read(info.filename)
                    )
                    updated_archive.writestr(info, content)
    except BadZipFile as exc:
        raise WorkspaceError(f"Ungueltige FCStd-Datei: {path}") from exc
    except ElementTree.ParseError as exc:
        raise WorkspaceError(f"Document.xml konnte nicht gelesen werden: {path}") from exc

    updated_data = target.getvalue()
    if updated_data != original_data:
        path.write_bytes(updated_data)


def update_changed_files_plm_revisions(changed_files):
    updated = []
    for item in changed_files:
        revision_code = next_revision_code(item.get("revision_code"))
        set_fcstd_plm_revision(item["local_path"], revision_code)
        updated.append({**item, "expected_revision_code": revision_code})
    return updated


@contextmanager
def checkin_upload_copies(changed_files):
    """Upload immutable copies; never rewrite open working documents."""
    with TemporaryDirectory(prefix="plm-checkin-") as directory:
        copies = []
        for index, item in enumerate(changed_files):
            source = Path(item["local_path"])
            target = Path(directory) / str(index) / source.name
            target.parent.mkdir()
            shutil.copyfile(source, target)
            if sha256_file(target) != item["sha256"] or sha256_file(source) != item["sha256"]:
                raise WorkspaceError(f"Datei wurde während des Check-ins geändert: {source.name}. Bitte erneut einchecken.")
            copies.append({**item, "local_path": target})
        copies = update_changed_files_plm_revisions(copies)
        for item in copies:
            item["sha256"] = sha256_file(item["local_path"])
        yield copies


def root_file_path(manifest, path):
    roots = [item for item in manifest["files"] if item.get("is_root")]
    if len(roots) != 1:
        raise WorkspaceError("Manifest muss genau eine Root-Datei enthalten.")
    return safe_join(files_root(path), roots[0]["path"])
