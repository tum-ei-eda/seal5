#
# Copyright (c) 2023 TUM Department of Electrical and Computer Engineering.
#
# This file is part of Seal5.
# See https://github.com/tum-ei-eda/seal5.git for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Seal5 utility functions."""

import os
import sys
import shutil

# import distutils
import subprocess
import multiprocessing
from pathlib import Path
from typing import List, Callable, Optional


def get_logger():
    from seal5.logging import Logger

    return Logger("utils")


def str2bool(value, allow_none=False):
    if value is None:
        assert allow_none, "str2bool received None value while allow_none=False"
        return value
    if isinstance(value, (int, bool)):
        return bool(value)
    assert isinstance(value, str), "Expected str value"
    # return bool(distutils.util.strtobool(value))
    value = value.strip()
    if value.isdigit():
        return bool(int(value))
    value = value.lower()
    if value in ["true", "on", "yes"]:
        return True
    if value in ["false", "off", "no"]:
        return False
    if len(value) == 0:
        return False
    assert False, f"Unhandled case: {value}"


def copy(src, dest):
    shutil.copy(src, dest)


def is_populated(path):
    if not isinstance(path, Path):
        path = Path(path)
    return path.is_dir() and os.listdir(path.resolve())


def exec_getout(
    *args: List[str],
    ignore_output: bool = False,
    live: bool = False,
    separate_stderr: bool = False,
    print_func: Callable = print,
    handle_exit=None,
    err_func: Optional[Callable] = None,
    **kwargs,
) -> str:
    """Wrapper for running a program in a subprocess.

    Parameters
    ----------
    args : list
        The actual command.
    ignore_output : bool
        Do not get the stdout and stderr or the subprocess.
    live : bool
        Print the output line by line instead of only at the end.
    separate_stderr : bool
        Buffer streams independently and append stderr after stdout. This prevents
        diagnostics from interrupting stdout records; logging occurs after exit.
    print_func : Callable
        Function which should be used to print sysout messages.
    err_func : Callable
        Function which should be used to print errors.
    kwargs: dict
        Arbitrary keyword arguments passed through to the subprocess.

    Returns
    -------
    out : str
        The command line output of the command
    """

    logger = get_logger()  # instantiate here
    logger.debug("- Executing: %s", str(args))
    if err_func is None:
        err_func = logger.error
    else:
        err_func = print

    if ignore_output:
        assert not live
        subprocess.run(args, **kwargs, check=True)
        return None

    out_str = ""
    if live and not separate_stderr:
        with subprocess.Popen(
            args,
            **kwargs,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as process:
            for line in process.stdout:
                new_line = line.decode(errors="replace")
                out_str = out_str + new_line
                print_func(new_line.replace("\n", ""))
            exit_code = None
            while exit_code is None:
                exit_code = process.poll()
            if handle_exit is not None:
                exit_code = handle_exit(exit_code, out_str)
            if exit_code != 0:
                err_func(out_str)
            assert exit_code == 0, "The process returned an non-zero exit code {}! (CMD: `{}`)".format(
                exit_code, " ".join(list(map(str, args)))
            )
    else:
        stderr = subprocess.PIPE if separate_stderr else subprocess.STDOUT
        with subprocess.Popen(args, **kwargs, stdout=subprocess.PIPE, stderr=stderr) as p:
            stdout_data, stderr_data = p.communicate()
            out_str = stdout_data.decode(errors="replace")
            if stderr_data:
                out_str += "\n" + stderr_data.decode(errors="replace")
            exit_code = p.poll()
        print_func(out_str)
        if handle_exit is not None:
            exit_code = handle_exit(exit_code, out_str)
        if exit_code != 0:
            err_func(out_str)
        assert exit_code == 0, "The process returned an non-zero exit code {}! (CMD: `{}`)".format(
            exit_code, " ".join(list(map(str, args)))
        )

    return out_str


def get_cmake_args(cfg: dict):
    ret = []
    for key, value in cfg.items():
        if isinstance(value, bool):
            value = "ON" if value else "OFF"
        elif isinstance(value, list):
            value = ";".join(value)
        else:
            assert isinstance(value, (int, str)), "Unsupported cmake cfg"
        ret.append(f"-D{key}={value}")
    return ret


def cmake(src, *args, debug: Optional[bool] = None, use_ninja: Optional[bool] = None, cwd=None, **kwargs):
    if cwd is None:
        raise RuntimeError("Please always pass a cwd to cmake()")
    if isinstance(cwd, Path):
        cwd = str(cwd.resolve())
    extra_args = []
    if not any("CMAKE_BUILD_TYPE" in x for x in args):
        if debug is not None:
            build_type = "Debug" if debug else "Release"
        extra_args.append("-DCMAKE_BUILD_TYPE=" + build_type)
    if use_ninja:
        extra_args.append("-GNinja")
    cmd = ["cmake", "-B", cwd, "-S", str(src)] + extra_args + list(args)
    return exec_getout(*cmd, cwd=cwd, **kwargs)


def make(*args, target=None, threads=multiprocessing.cpu_count(), use_ninja=False, cwd=None, verbose=False, **kwargs):
    del verbose  # unused
    if cwd is None:
        raise RuntimeError("Please always pass a cwd to make()")
    if isinstance(cwd, Path):
        cwd = str(cwd.resolve())
    # TODO: make sure that ninja is installed?
    extra_args = []
    if target:
        extra_args.extend(target.split(",") if isinstance(target, str) else target)
    tool = "ninja" if use_ninja else "make"
    threads = int(os.environ.get("SEAL5_BUILD_THREADS", threads))
    if threads < 1:
        raise ValueError("SEAL5_BUILD_THREADS must be positive")
    extra_args.append("-j" + str(threads))
    cmd = [tool] + extra_args + list(args)
    return exec_getout(*cmd, cwd=cwd, **kwargs)


def python(*args, **kwargs):
    """Run a python script with the current interpreter."""
    return exec_getout(sys.executable, *args, **kwargs)


def clean_path(path: Path, interactive: bool = False):
    if interactive:
        answer = input(f"Remove '{path}' [Y|n]")
        if len(answer) == 0:
            answer = "Y"
        allow = answer.lower() in ["j", "y"]
    else:
        allow = True
    if not path.is_dir():
        # TODO: warning
        return
    if allow:
        shutil.rmtree(path)


def merge_dicts(a: dict, b: dict, path: Optional[list] = None):
    if path is None:
        path = []
    for key in b:
        if key in a:
            if isinstance(a[key], dict) and isinstance(b[key], dict):
                merge_dicts(a[key], b[key], path + [str(key)])
            elif a[key] != b[key]:
                assert type(a[key]) is type(b[key])
                a[key] = b[key]
        else:
            a[key] = b[key]
    return a


def ask_user(
    text, default: bool, yes_keys: Optional[list] = None, no_keys: Optional[list] = None, interactive: bool = True
):
    if yes_keys is None:
        yes_keys = ["y", "j"]
    if no_keys is None:
        no_keys = ["n"]

    assert len(yes_keys) > 0 and len(no_keys) > 0
    if not interactive:
        return default
    if default:
        suffix = " [{}/{}] ".format(yes_keys[0].upper(), no_keys[0].lower())
    else:
        suffix = " [{}/{}] ".format(yes_keys[0].lower(), no_keys[0].upper())
    message = text + suffix
    answer = input(message)
    if default:
        return answer.lower() not in no_keys and answer.upper() not in no_keys
    return not (answer.lower() not in yes_keys and answer.upper() not in yes_keys)


def is_power_of_two(n):
    return (n & (n - 1) == 0) and n != 0


def parse_cond(cond, settings=None):
    # TODO: is this secure enough?
    locals_ = {"settings": settings} if settings is not None else {}
    res = eval(cond, {"__builtins__": {}}, locals_)
    return res


def worker_count(value):
    """Resolve an explicit worker count or the CPUs available to this process."""
    if value == "auto":
        try:
            return max(1, len(os.sched_getaffinity(0)))
        except AttributeError:
            return max(1, multiprocessing.cpu_count())
    if isinstance(value, bool):
        raise ValueError("Worker count must be a positive integer or auto")
    count = int(value)
    if count < 1:
        raise ValueError("Worker count must be positive")
    return count
