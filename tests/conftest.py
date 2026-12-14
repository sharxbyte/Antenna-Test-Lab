"""Keep every test's saved files out of the user's real Documents folder."""
import os

import pytest


@pytest.fixture(autouse=True, scope="session")
def _documents(tmp_path_factory):
    old = os.environ.get("RCSRANGE_DOCUMENTS")
    os.environ["RCSRANGE_DOCUMENTS"] = str(tmp_path_factory.mktemp("documents"))
    yield
    if old is None:
        os.environ.pop("RCSRANGE_DOCUMENTS", None)
    else:
        os.environ["RCSRANGE_DOCUMENTS"] = old
