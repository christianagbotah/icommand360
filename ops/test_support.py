"""Safely simulate root-owned *temporary fixtures* in unprivileged unit tests.

The production permission guards are never altered; only Path.stat() metadata
for explicitly selected synthetic files is replaced while inside a test scope.
This allows CI to exercise both the accepted 0600/0700 owner=0 case and the
rejected permission/symlink cases without running untrusted tests as root.
"""
import os
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


@contextmanager
def synthetic_root_owned(*fixtures: Path):
    originals = Path.stat
    selected = {Path(item) for item in fixtures}

    def fixture_stat(path, *args, **kwargs):
        result = originals(path, *args, **kwargs)
        if path not in selected:
            return result
        fields = list(result)
        fields[4] = 0  # st_uid; never changes the real file's ownership
        return os.stat_result(fields)

    with patch.object(Path, "stat", fixture_stat):
        yield
