# SPDX-License-Identifier: Apache-2.0
"""Settings readers must see complete snapshots during parallel saves."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from unittest.mock import patch
import os

import pytest
import yaml

from seal5.settings import YAMLSettings


@dataclass
class Snapshot(YAMLSettings):
    marker: int
    payload: str


def test_previous_snapshot_remains_readable_until_replace(tmp_path):
    path = tmp_path / "settings.yml"
    old = Snapshot(1, "old" * 10000)
    new = Snapshot(2, "new" * 10000)
    old.to_yaml_file(path)
    replace = os.replace

    def publish(source, destination):
        assert Snapshot.from_yaml_file(path) == old
        assert Snapshot.from_yaml_file(source) == new
        replace(source, destination)

    with patch("seal5.settings.os.replace", side_effect=publish) as mocked:
        new.to_yaml_file(path)
    mocked.assert_called_once()
    assert Snapshot.from_yaml_file(path) == new
    assert list(tmp_path.iterdir()) == [path]


def test_failed_publish_preserves_previous_snapshot_and_removes_temporary(tmp_path):
    path = tmp_path / "settings.yml"
    old = Snapshot(1, "keep")
    old.to_yaml_file(path)
    with patch("seal5.settings.os.replace", side_effect=OSError("publish failed")):
        with pytest.raises(OSError, match="publish failed"):
            Snapshot(2, "discard").to_yaml_file(path)
    assert Snapshot.from_yaml_file(path) == old
    assert list(tmp_path.iterdir()) == [path]


def test_parallel_saves_and_reads_observe_complete_snapshots(tmp_path):
    path = tmp_path / "settings.yml"
    snapshots = [Snapshot(i, str(i) * 20000) for i in range(8)]
    snapshots[0].to_yaml_file(path)

    def writer(snapshot):
        for _ in range(4):
            snapshot.to_yaml_file(path)

    def reader():
        for _ in range(40):
            data = yaml.safe_load(path.read_text())
            assert data is not None
            assert data["payload"] == str(data["marker"]) * 20000

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(writer, s) for s in snapshots]
        futures += [pool.submit(reader) for _ in range(2)]
        for future in futures:
            future.result()
    assert Snapshot.from_yaml_file(path) in snapshots
    assert list(tmp_path.iterdir()) == [path]
