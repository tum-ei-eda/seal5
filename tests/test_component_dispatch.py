# SPDX-License-Identifier: Apache-2.0
"""Pass dispatch should use the same component in both execution modes."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from seal5.pass_list import gen_auto_intrinsics


@pytest.mark.parametrize("use_subprocess", [False, True])
def test_auto_intrinsics_dispatch_uses_existing_module(tmp_path, use_subprocess):
    (tmp_path / "example.seal5model").touch()
    settings = SimpleNamespace(models_dir=tmp_path, save=lambda: None)
    with patch("seal5.pass_list._run_transform") as run:
        gen_auto_intrinsics("example", settings=settings, use_subprocess=use_subprocess, ignore_failing=True)
    assert run.call_args.args[0] == "seal5.transform.gen_auto_intrisics.transform"
    assert "--skip-failing" in run.call_args.args[1]
    assert run.call_args.kwargs["use_subprocess"] is use_subprocess
