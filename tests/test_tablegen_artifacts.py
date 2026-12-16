# SPDX-License-Identifier: Apache-2.0
"""Combined TableGen publication preserves bodies, dependencies and test artifacts."""

from pathlib import Path
from types import SimpleNamespace
import sys

import pytest
import yaml

from seal5.index import File, NamedPatch, TestFile as GeneratedTest
from seal5.tablegen_artifacts import combine_tablegen_artifacts, normalize_tablegen_artifacts


def test_multiple_sets_formats_and_unreferenced_outputs(tmp_path):
    artifacts = {None: [File("shared.inc", content="shared")]}
    for name in ("XFirst", "XSecond"):
        root = f"llvm/lib/Target/RISCV/seal5/{name}"
        fmt = File(root + "/AInstrFormat.td", content="class A;\n")
        pat = File(root + "/A.td", content="let Predicates = [Feature] in { def P : A; }\n")
        test = GeneratedTest("llvm/test/example.ll", content="; RUN: test\n")
        # A stale intermediate must never be picked up by directory globbing.
        (tmp_path / "stale.td").write_text("def STALE;\n")
        includes = NamedPatch(
            root + ".td",
            key=name.lower() + "_set_td_includes",
            content=f'include "seal5/{name}/A.td"\ninclude "seal5/{name}/AInstrFormat.td"',
        )
        artifacts[name] = [pat, test, fmt, includes]
    combine_tablegen_artifacts(artifacts, tmp_path, "Patterns")
    assert artifacts[None][0].content == "shared"
    for name in ("XFirst", "XSecond"):
        assert "STALE" not in (tmp_path / f"{name}Patterns.td").read_text()
        assert "Predicates = [Feature]" in (tmp_path / f"{name}Patterns.td").read_text()
        include = next(item for item in artifacts[name] if isinstance(item, NamedPatch))
        assert include.content.splitlines() == [
            f'include "seal5/{name}InstrFormats.td"',
            f'include "seal5/{name}Patterns.td"',
        ]
        assert sum(item.is_test for item in artifacts[name] if isinstance(item, File)) == 1


@pytest.mark.parametrize("split", [False, True])
def test_pattern_writer_publication(tmp_path, monkeypatch, split):
    """Exercise the writer, including parallel extraction and failed/skipped cases."""
    from seal5.backends.patterngen import writer
    from seal5.settings import Seal5Settings

    settings = Seal5Settings.from_dict({"models": {"Model": {"extensions": {"XTest": {"vendor": True}}}}})
    instructions = {
        name: SimpleNamespace(name=name, mnemonic=name, attributes={}, operands={})
        for name in ("A", "B", "Failed", "Skipped")
    }
    model = SimpleNamespace(
        settings=settings,
        sets={
            "XTest": SimpleNamespace(
                xlen=32, instructions=instructions, settings=settings.models["Model"].extensions["XTest"]
            )
        },
    )
    monkeypatch.setattr(writer, "load_model", lambda *a, **k: model)
    directory = tmp_path / "XTest"
    directory.mkdir()
    for name in ("A", "B", "Failed"):
        (directory / f"{name}.core_desc").write_text("input")
    (directory / "Skipped.td").write_text("def StaleSkipped;")

    def extract(*args, **kwargs):
        # Signature is input, output, ...; discover the output path explicitly.
        output = next(Path(arg) for arg in args if str(arg).endswith(".td"))
        if output.stem == "Failed":
            raise AssertionError("deliberate extraction failure")
        output.write_text(f"let Predicates = [HasVendorXTest] in {{ def {output.stem}; }}\n")
        return []

    monkeypatch.setattr(writer.cdsl2llvm, "run_pattern_gen", extract)
    monkeypatch.setenv("CDSL2LLVM_DIR", str(tmp_path))
    index = tmp_path / "index.yml"
    argv = [
        "writer",
        str(tmp_path / "Model.seal5model"),
        "-o",
        str(tmp_path),
        "--patterns",
        "--parallel",
        "2",
        "--index",
        str(index),
    ]
    if split:
        argv.append("--splitted")
    monkeypatch.setattr(sys, "argv", argv)
    writer.main()
    entries = yaml.safe_load(index.read_text())["extensions"][0]["artifacts"]
    files = [entry for entry in entries if "key" not in entry]
    assert len(files) == (2 if split else 1)
    text = "\n".join(Path(entry["src_path"]).read_text() for entry in files)
    assert "def A;" in text and "def B;" in text
    assert "Skipped" not in text and "Failed" not in text
    if not split:
        assert text.index("def A;") < text.index("def B;")
        assert files[0]["dest_path"].endswith("/XTestPatterns.td")


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("handler_name", ["gen_riscv_instr_info_patch", "convert_behav_to_tablegen"])
def test_pass_output_directory_and_split_option(tmp_path, monkeypatch, split, handler_name):
    from seal5 import pass_list

    for name in ("models", "patches", "temp"):
        (tmp_path / name).mkdir()
    (tmp_path / "models/Model.seal5model").touch()
    settings = SimpleNamespace(
        models_dir=tmp_path / "models", patches_dir=tmp_path / "patches", temp_dir=tmp_path / "temp"
    )
    commands = []
    monkeypatch.setattr(pass_list.utils, "python", lambda *args, **kwargs: commands.append(args))
    monkeypatch.setattr(pass_list, "read_metrics", lambda *args: {})
    getattr(pass_list, handler_name)("Model", settings=settings, split=split)
    args = commands[0]
    assert ("--splitted" in args) == split
    assert Path(args[args.index("--output") + 1]).is_dir()


@pytest.mark.parametrize("inline", [False, True])
def test_normalize_tablegen_blank_lines(tmp_path, inline):
    original = "def A;\n\n \n\t\n\n  def B;  \n\n\n"
    source = tmp_path / "A.td"
    source.write_text(original)
    artifact = File("A.td", **({"content": original} if inline else {"src_path": source}))
    include = NamedPatch("Set.td", key="includes", content=original)
    test = GeneratedTest("test.td", content=original)
    other = File("other.cpp", content=original)
    artifacts = {"Set": [artifact, include, test, other]}
    normalize_tablegen_artifacts(artifacts)
    expected = "def A;\n\n\n  def B;  \n"
    assert (artifact.content if inline else source.read_text()) == expected
    assert include.content == test.content == other.content == original
    normalize_tablegen_artifacts(artifacts)
    assert (artifact.content if inline else source.read_text()) == expected
