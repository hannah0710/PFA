import sys
from pathlib import Path

# helpers.py sits next to the tests that import it.
sys.path.insert(0, str(Path(__file__).parent / "fulfillment"))


def pytest_configure(config):
    import os
    import tempfile

    # Never write to the real ~/.pfa-tools from a test.
    os.environ.setdefault("PFA_DATA_DIR", tempfile.mkdtemp(prefix="pfa-test-"))
