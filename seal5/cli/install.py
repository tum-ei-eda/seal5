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
"""Command line subcommand for installing Seal5 LLVM."""

from seal5.flow import Seal5Flow
from seal5.logging import Logger

logger = Logger("cli")


def add_install_options(parser):
    """Setup parser for install argument group."""
    install_parser = parser.add_argument_group("install options")
    install_parser.add_argument("--cmake-extra-args", default=None, help="Additional CMake arguments.")
    install_parser.add_argument("--reduced", action="store_true", help="Build/install only ISAAC tools.")
    install_parser.add_argument("--strip", action="store_true", help="Strip installed binaries.")
    install_parser.add_argument(
        "--config",
        default=None,
        help="Choose build Config in Settings.yml",
    )
    install_parser.add_argument(
        "--dest",
        default=None,
        help="Choose destination. If not defined, installed to .seal5/install/$config.",
    )
    install_parser.add_argument(
        "--ccache",
        action="store_true",
        help="Enable CCache to speedup compilation.",
    )


def get_parser(subparsers):
    """ "Define and return a subparser for the install subcommand."""
    parser = subparsers.add_parser("install", description="Install Seal5.")
    parser.set_defaults(func=handle)
    add_install_options(parser)
    return parser


def handle(args):
    """Callback function which will be called to process the install subcommand"""
    seal5_flow = Seal5Flow(args.dir, name=args.name)
    seal5_flow.install(
        dest=args.dest,
        config=args.config,
        verbose=args.verbose,
        enable_ccache=args.ccache,
        cmake_extra_args=args.cmake_extra_args,
        reduced=args.reduced,
        strip=args.strip,
    )
