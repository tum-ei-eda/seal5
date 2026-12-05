#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Parse a tiny ISA and demonstrate extension views without building LLVM."""

import argparse
from pathlib import Path
import subprocess
import sys

from seal5.model_utils import dump_model, load_model
from seal5.settings_views import ExtensionSettingsView


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("/tmp/seal5-settings-view-poc"))
    args = parser.parse_args()
    source = Path(__file__).resolve().parent / "settings_views"
    args.output.mkdir(parents=True, exist_ok=True)

    def run(module, *arguments):
        subprocess.run([sys.executable, "-m", module, *map(str, arguments)], check=True)

    run("seal5.frontends.coredsl", source / "Views.core_desc", "-o", args.output)
    run("seal5.transform.converter", args.output / "Views.m2isarmodel")
    path = args.output / "Views.seal5model"
    run("seal5.transform.process_settings.transform", path, "--yaml", source / "views.yml", "--views")
    model = load_model(path)
    extension = model.sets["XViews"]
    view = extension.settings
    assert isinstance(view, ExtensionSettingsView)
    print(f"Before canonical update: {view.arch=}, {view.riscv.xlen=}")
    model.settings.models["Views"].extensions["XViews"].arch = "xviews_updated"
    assert view.arch == "xviews_updated"
    print(f"After canonical update:  {view.arch=}")
    try:
        view.riscv.features.append("zbb")
    except AttributeError:
        print("Nested configuration writes through the view are rejected.")
    else:
        raise AssertionError("Expected a read-only sequence")

    snapshot = view.materialize()
    snapshot.riscv.features.append("zbb")
    assert list(view.riscv.features) == ["m"]
    print(f"Independent snapshot: {snapshot.riscv.features}; canonical view: {list(view.riscv.features)}")
    dump_model(model, path)
    restored = load_model(path)
    binding = restored.sets["XViews"].__dict__["_settings_view_binding"]
    assert binding[0] is restored.settings
    assert restored.sets["XViews"].settings.arch == "xviews_updated"
    print("Model round-trip retains one shared root; transient views are reconstructed on access.")
    print(f"Saved example: {path}")


if __name__ == "__main__":
    main()
