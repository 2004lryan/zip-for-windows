"""Create ZIP archives on macOS whose file names read correctly on Windows."""

from .core import Options, Result, check_archive, make_zip

__version__ = "0.1.0"
__all__ = ["Options", "Result", "check_archive", "make_zip", "__version__"]
