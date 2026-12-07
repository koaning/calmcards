import os

import pytest

# The fixtures are now in tests/e2e/conftest.py
# This file is kept for any additional Playwright-specific configuration

@pytest.fixture(scope="session")
def playwright_cli_args():
    """Command line arguments for Playwright."""
    args = []
    if os.environ.get("HEADED"):
        args.append("--headed")
    if os.environ.get("SLOWMO"):
        args.extend(["--slowmo", os.environ.get("SLOWMO")])
    return args

# Additional Playwright configuration can be added here
