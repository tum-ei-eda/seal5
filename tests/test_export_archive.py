# SPDX-License-Identifier: Apache-2.0
"""Metadata archives contain each input path exactly once."""

import logging
import tarfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from seal5.flow import Seal5Flow


@pytest.mark.parametrize("include_temp", [False, True])
def test_export_has_unique_members_and_preserves_input_contents(tmp_path, include_temp):
    meta = tmp_path / ".seal5"
    meta.mkdir()
    settings = SimpleNamespace(metrics=[], save=Mock())
    for name in ("inputs", "gen", "patches", "tests", "models", "logs", "temp"):
        folder = meta / name
        folder.mkdir()
        setattr(settings, f"{name}_dir", folder)
    settings.settings_file = meta / "settings.yml"
    settings.settings_file.write_text("{}")
    source = settings.inputs_dir / "sources" / "nested" / "corev.yml"
    source.parent.mkdir(parents=True)
    source.write_text("models: {}\n")
    (settings.inputs_dir / "Example.core_desc").write_text("Core Example {}\n")
    (settings.temp_dir / "intermediate").write_text("temporary")
    flow = SimpleNamespace(settings=settings, meta_dir=meta, logger=logging.getLogger(__name__))
    archive_path = tmp_path / "metadata.tar.gz"
    Seal5Flow.export(flow, archive_path, temp=include_temp)
    with tarfile.open(archive_path) as archive:
        names = archive.getnames()
        assert len(names) == len(set(names))
        assert archive.extractfile("inputs/sources/nested/corev.yml").read() == source.read_bytes()
        assert "inputs/Example.core_desc" in names
        assert ("temp/intermediate" in names) == include_temp
    settings.save.assert_called_once()
