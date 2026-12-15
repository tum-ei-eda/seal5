# SPDX-License-Identifier: Apache-2.0
"""Incremental interfaces for command-line and Python components."""

from abc import ABC, abstractmethod


class Seal5Component(ABC):
    """A component whose CLI and Python entry points share a parser and runner."""

    @staticmethod
    @abstractmethod
    def get_parser():
        """Return the argument parser for this component."""

    @staticmethod
    @abstractmethod
    def run(args):
        """Run with an argparse namespace produced by the parser."""

    @classmethod
    def main(cls, argv=None):
        """Parse an argument list and run the component."""
        return cls.run(cls.get_parser().parse_args(argv))

    @classmethod
    def create(cls, name, get_parser, run, *, doc=None):
        """Create a named component class from its parser and runner."""

        def init(self, argv=None):
            if argv is not None:
                self.main(argv)

        return type(
            name,
            (cls,),
            {
                "__doc__": doc,
                "__init__": init,
                "__module__": run.__module__,
                "get_parser": staticmethod(get_parser),
                "run": staticmethod(run),
            },
        )


class Seal5Frontend(Seal5Component):
    """Interface for frontends."""


class Seal5Transform(Seal5Component):
    """Interface for transforms."""


class Seal5Backend(Seal5Component):
    """Interface for backends."""


def add_log_argument(parser, default="info"):
    """Add the common component logging option."""
    parser.add_argument("--log", default=default, choices=["critical", "error", "warning", "info", "debug"])
