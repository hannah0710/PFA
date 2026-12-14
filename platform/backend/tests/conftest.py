import sys
from pathlib import Path

# helpers.py / transit_helpers.py sit next to the tests that import them.
sys.path.insert(0, str(Path(__file__).parent / "fulfillment"))
sys.path.insert(0, str(Path(__file__).parent / "transit"))
sys.path.insert(0, str(Path(__file__).parent / "temu_management"))


def pytest_configure(config):
    import os
    import tempfile

    # Never write to the real ~/.pfa-tools from a test.
    os.environ.setdefault("PFA_DATA_DIR", tempfile.mkdtemp(prefix="pfa-test-"))
