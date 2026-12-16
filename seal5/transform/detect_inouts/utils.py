# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Define read and write modes for instruction operand analysis."""

from enum import IntFlag, auto


class IOMode(IntFlag):
    READ = auto()
    WRITE = auto()
