"""Frozen research inputs after a deliberate production-model replacement.

Phase 11 and 12 locked the wallet's model export (web/serving-model.json) as a study input. When the
production bundle is replaced on purpose (src/realdata/promote.py), that file legitimately changes;
the study inputs stay reproducible because the replaced export is archived byte for byte under the
registry's rollback entry (models/archive/<version>/). Every other locked input must still match.
"""
from hashlib import sha256
import json
import shutil

EXPORT = "web/serving-model.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def export_folder(recorded_digest, root):
    """The folder holding the export with this SHA-256: web/ itself or a registry rollback archive, else None."""
    if digest(root / EXPORT) == recorded_digest:
        return root / "web"
    registry = json.loads((root / "configs/model-registry.json").read_text(encoding="utf-8"))
    for entry in registry["models"]:
        archived = root / entry.get("path", "") / "serving-model.json"
        if entry.get("status") == "rollback" and archived.is_file() and digest(archived) == recorded_digest:
            return archived.parent
    return None


def frozen_inputs_preserved(recorded, current, root):
    differing = {name for name, value in recorded.items() if current.get(name) != value}
    return not differing or (differing == {EXPORT} and export_folder(recorded[EXPORT], root) is not None)


def replay_root(recorded, root, destination, modules):
    """A copy of the named web modules that loads the export a frozen study recorded, so the study can be replayed."""
    source = export_folder(recorded[EXPORT], root)
    if source is None:
        raise FileNotFoundError("Neither the live nor an archived wallet export matches the recorded digest")
    web = destination / "web"
    web.mkdir(parents=True)
    for name in modules:
        shutil.copyfile(root / "web" / name, web / name)
    for name in ("serving-model.json", "serving-model.sha256"):
        shutil.copyfile(source / name, web / name)
    (destination / "package.json").write_text('{"type": "module"}\n', encoding="utf-8")
    return destination
