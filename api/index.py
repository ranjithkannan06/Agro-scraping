import os
import sys

# Add backend/src to sys.path for FastAPI app imports
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_backend_src = os.path.join(_root, "backend", "src")

for _path in [_backend_src, _root]:
    if _path not in sys.path:
        sys.path.insert(0, _path)

from main import app  # noqa: E402

handler = app
