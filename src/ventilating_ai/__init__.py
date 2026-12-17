"""VentilatingAI package metadata and managed-release import path."""
import os
from pathlib import Path

_release=os.environ.get("VAI_RELEASE_PATH")
if _release:
    _package=Path(_release)/"ventilating_ai"
    if _package.is_dir() and str(_package) not in __path__:
        __path__.insert(0,str(_package))
__version__=os.environ.get("VAI_RELEASE_VERSION","0.8.0")
