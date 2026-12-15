# SPDX-License-Identifier: Apache-2.0
"""Split exports isolate worker state and preserve deterministic metrics."""

from types import SimpleNamespace
from threading import Barrier

from m2isar.metrics import init_metrics
from seal5.backends.coredsl2.writer import write_cdsl_splitted


def test_cdsl_workers_copy_only_selected_instruction(tmp_path):
    copies = []
    barrier = Barrier(2)

    class Instruction:
        def __init__(self, name):
            self.name = name
            self.value = 0

        def __deepcopy__(self, memo):
            copies.append(self.name)
            result = Instruction(self.name)
            memo[id(self)] = result
            return result

    class Writer:
        def __init__(self, visitor, **kwargs):
            self.visitor = visitor

        def write_set(self, definition):
            instruction = next(iter(definition.instructions.values()))
            instruction.value += 1
            barrier.wait(timeout=5)
            self.text = instruction.name

    instructions = {(index, 255): Instruction(name) for index, name in enumerate(("A", "B"))}
    definition = SimpleNamespace(name="Set", instructions=instructions)
    model = SimpleNamespace(sets={"Set": definition}, cores={})
    metrics = write_cdsl_splitted(model, tmp_path, "core_desc", init_metrics(), Writer, {}, parallel=2)
    assert sorted(copies) == ["A", "B"]
    assert all(instruction.value == 0 for instruction in instructions.values())
    assert metrics["success_instructions"] == ["A", "B"]
    assert metrics["n_instructions"] == 2
    assert (tmp_path / "Set/A.core_desc").read_text() == "A"
    assert (tmp_path / "Set/B.core_desc").read_text() == "B"


def test_llvmir_parallel_and_missing_input(tmp_path, monkeypatch):
    import sys
    import pandas as pd
    from seal5.backends.llvmir import writer
    from seal5.settings import RISCVSettings

    barrier = Barrier(2)
    extension = SimpleNamespace(riscv=None, get_arch=lambda **kwargs: None)
    definition = SimpleNamespace(
        xlen=32,
        settings=extension,
        instructions={name: SimpleNamespace(name=name, attributes={}) for name in ("A", "B", "Missing")},
    )
    settings = SimpleNamespace(riscv=RISCVSettings(), models={"Model": SimpleNamespace(riscv=None)})
    model = SimpleNamespace(settings=settings, sets={"Set": definition})
    monkeypatch.setattr(writer, "load_model", lambda *a, **k: model)
    monkeypatch.setenv("CDSL2LLVM_DIR", str(tmp_path))
    (tmp_path / "Set").mkdir()
    for name in ("A", "B"):
        (tmp_path / f"Set/{name}.core_desc").write_text(name)

    def convert(install, source, output, **kwargs):
        assert source.is_file()
        barrier.wait(timeout=5)
        output.write_text(source.read_text())

    monkeypatch.setattr(writer.cdsl2llvm, "run_pattern_gen", convert)
    metrics = tmp_path / "metrics.csv"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "writer",
            str(tmp_path / "Model.seal5model"),
            "--output",
            str(tmp_path),
            "--splitted",
            "--parallel",
            "2",
            "--metrics",
            str(metrics),
        ],
    )
    writer.main()
    row = pd.read_csv(metrics).iloc[0]
    assert row.n_success == 2 and row.n_skipped == 1 and row.n_failed == 0
    assert (tmp_path / "Set/A.ll").read_text() == "A"
    assert not (tmp_path / "Set/Missing.ll").exists()


def test_gmir_parallel_jobs_keep_target_options(tmp_path, monkeypatch):
    from seal5 import pass_list
    from seal5.settings import RISCVSettings

    barrier = Barrier(2)
    extensions = {
        name: SimpleNamespace(instructions=["I"], riscv=RISCVSettings(xlen=xlen), get_arch=lambda **kwargs: None)
        for name, xlen in (("X32", 32), ("X64", 64))
    }
    settings = SimpleNamespace(
        riscv=RISCVSettings(),
        models={"Model": SimpleNamespace(riscv=None, extensions=extensions)},
        temp_dir=tmp_path,
        deps_dir=tmp_path,
        tools=SimpleNamespace(pattern_gen=SimpleNamespace(integrated=False)),
    )
    for name in extensions:
        directory = tmp_path / "Model" / name
        directory.mkdir(parents=True)
        (directory / "I.ll").write_text("input")

    def convert(build, source, output, *, xlen, **kwargs):
        barrier.wait(timeout=5)
        output.write_text(str(xlen))

    monkeypatch.setenv("SEAL5_PATTERN_THREADS", "2")
    monkeypatch.setattr(pass_list.cdsl2llvm, "convert_ll_to_gmir", convert)
    pass_list.convert_llvmir_to_gmir("Model", settings=settings)
    assert (tmp_path / "Model/X32/I.gmir").read_text() == "32"
    assert (tmp_path / "Model/X64/I.gmir").read_text() == "64"
