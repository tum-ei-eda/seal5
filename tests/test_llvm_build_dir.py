# SPDX-License-Identifier: Apache-2.0
"""LLVM build directory selection for fresh and existing builds."""

import pytest

from seal5.settings import LLVMSettings, Seal5Settings


def test_fresh_build_directory(tmp_path):
    root = tmp_path / "build"
    settings = Seal5Settings(build_dir=str(root), llvm=LLVMSettings(default_config="release"))
    assert settings.get_llvm_build_dir() == root / "release"
    assert settings.get_llvm_build_dir("debug") == root / "debug"
    with pytest.raises(AssertionError, match="does not exist"):
        settings.get_llvm_build_dir(check=True)


def test_only_implicit_config_uses_existing_build(tmp_path):
    settings = Seal5Settings(build_dir=str(tmp_path), llvm=LLVMSettings(default_config="debug"))
    release = tmp_path / "release"
    release.mkdir()
    (release / "CMakeCache.txt").touch()
    assert settings.get_llvm_build_dir(check=True) == release
    with pytest.raises(AssertionError, match="fallback is disabled"):
        settings.get_llvm_build_dir(fallback=False)

    debug = tmp_path / "debug"
    assert settings.get_llvm_build_dir("debug") == debug
    with pytest.raises(AssertionError, match="does not exist"):
        settings.get_llvm_build_dir("debug", check=True)
    debug.mkdir()
    assert settings.get_llvm_build_dir(check=True) == debug
    assert settings.get_llvm_build_dir("debug", check=True) == debug
