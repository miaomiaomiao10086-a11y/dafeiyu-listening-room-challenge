import sys
from pathlib import Path


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def local_directory():
    if getattr(sys, "frozen", False):
        package = Path(sys.executable).resolve().parent
        if (package / "local-entries.json").is_file():
            return package
        if package.name == "FishListeningRoom" and package.parent.name == "dist":
            project = package.parent.parent
            if (project / "local-entries.json").is_file():
                try:
                    if (project / "catalog.json").read_bytes() == (ROOT / "catalog.json").read_bytes():
                        return project
                except OSError:
                    pass
        return package
    return ROOT
