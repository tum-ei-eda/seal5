#
# Copyright (c) 2026 TUM Department of Electrical and Computer Engineering.
#
# Licensed under the Apache License, Version 2.0 (the "License");

"""Expose the pass that unrolls statically bounded loops."""

from .transform import main as UnrollLoops

__all__ = ["UnrollLoops"]
