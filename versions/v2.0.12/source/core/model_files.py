"""GEOMETRY-CLOSEOUT-01: where the STL models of a project are.

The models live in ``<project>/stl``; a model in the project root is the legacy place and is
used only when ``stl/`` does not have it. Read-only: nothing is moved, copied or created.
"""

from pathlib import Path

MODEL_FOLDER = 'stl'


def model_directory(project):
    """``<project>/stl`` if it exists, else the project root (start folder of the dialogs)."""
    project = Path(project)
    folder = project / MODEL_FOLDER
    return folder if folder.is_dir() else project


def find_model(project, name):
    """``<project>/stl/<name>``, else the legacy ``<project>/<name>``, else None."""
    project = Path(project)
    for path in (project / MODEL_FOLDER / name, project / name):
        if path.is_file():
            return path
    return None


def discover_models(project):
    """STL files directly in ``<project>/stl``; only if there is none, those in the project
    root. The suffix is matched without case, hidden files are skipped, and the order does
    not depend on the file system (name without case, then name)."""
    project = Path(project)
    for folder in (project / MODEL_FOLDER, project):
        if folder.is_dir():
            found = [p for p in folder.iterdir() if p.suffix.lower() == '.stl'
                     and not p.name.startswith('.') and p.is_file()]
            if found:
                return sorted(found, key=lambda p: (p.name.casefold(), p.name))
    return []
