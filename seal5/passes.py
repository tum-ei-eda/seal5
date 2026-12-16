"""Schedule, filter, and track the execution of Seal5 passes."""

import os
import time

# import multiprocessing
from pathlib import Path
from enum import Enum, IntFlag, auto
from dataclasses import dataclass
from typing import Callable, Optional, List
from concurrent.futures import ThreadPoolExecutor

from seal5 import monitoring
from seal5.patch_provenance import run_with_provenance
from seal5.logging import Logger
from seal5.settings import Seal5Settings, PassesSettings

logger = Logger("passes")


# DEFAULT_NUM_THREADS = multiprocessing.cpu_count()
DEFAULT_NUM_THREADS = 1
NUM_THREADS = int(os.environ.get("SEAL5_NUM_THREADS", DEFAULT_NUM_THREADS))


class PassFormat(IntFlag):
    NONE = auto()
    CDSL = auto()
    YAML = auto()
    M2ISAR = auto()
    SEAL5 = auto()
    LLVMIR = auto()
    GMIR = auto()
    SRC = auto()


class PassType(Enum):
    TRANSFORM = auto()
    GENERATE = auto()


class PassStatus(Enum):
    CREATED = auto()
    RUNNING = auto()
    FAILED = auto()
    COMPLETED = auto()
    SKIPPED = auto()


class PassScope(Enum):
    GLOBAL = auto()
    MODEL = auto()
    SET = auto()  # not supported yet
    INSTR = auto()  # not supported yet


@dataclass
class PassResult:
    metrics: Optional[dict] = None
    outputs: Optional[List[Path]] = None


def check_filter(name, skip, only):
    if skip is None:
        skip = []
    if only is None:
        only = []
    if not ((name in only or len(only) == 0) and (name not in skip or len(skip) == 0)):
        return True
    return False


class Seal5Pass:
    def __init__(self, name, pass_type, pass_scope, handler, fmt=PassFormat.NONE, order=-1, options=None):
        self.name: str = name
        self.pass_type: PassType = pass_type
        self.pass_scope: PassScope = pass_scope
        self.handler: Callable = handler
        self.fmt: PassFormat = fmt
        self.status = PassStatus.CREATED
        self.order: int = order  # not supported yet
        self.options: Optional[dict] = options
        self.metrics: dict = {}

    def __repr__(self):
        return f"Seal5Pass({self.name}, {self.pass_type}, {self.pass_scope})"

    @property
    def is_pending(self):
        return self.status in [PassStatus.CREATED, PassStatus.SKIPPED]

    def skip(self):
        self.status = PassStatus.SKIPPED

    def run(self, inputs: List[str], *_args, settings: Optional[Seal5Settings] = None, **kwargs):
        logger.debug("Running pass: %s", self)
        self.status = PassStatus.RUNNING
        assert settings is not None
        passes_settings = settings.passes
        assert passes_settings is not None
        self.metrics["models"] = []
        try:
            kwargs_ = {**kwargs}
            if self.options:
                kwargs_.update(self.options)
            start = time.time()
            parent = kwargs.get("parent", None)
            if parent:
                parallel = parent.parallel
            else:
                parallel = 1
            if self.pass_scope == PassScope.SET:
                with ThreadPoolExecutor(max_workers=parallel) as executor:
                    futures = []
                    # passes_settings_ = dataclasses.replace(passes_settings)
                    passes_settings_ = PassesSettings(
                        skip=[*passes_settings.skip],
                        only=[*passes_settings.only],
                        overrides=[*passes_settings.overrides],
                    )
                    for key, val in passes_settings_.overrides.items():
                        passes_settings_.overrides[key] = {**val}
                    for input_model in inputs:
                        model_settings = settings.models[input_model]
                        model_passes_settings = model_settings.passes
                        if model_passes_settings is not None:
                            passes_settings_ = passes_settings_.merge(model_passes_settings)
                        if check_filter(self.name, passes_settings_.skip, passes_settings_.only):
                            logger.info("Skipped pass %s for model %s", self.name, input_model)
                            continue
                        # passes_settings__ = dataclasses.replace(passes_settings_)
                        # FIX
                        passes_settings__ = PassesSettings(
                            skip=[*passes_settings_.skip],
                            only=[*passes_settings_.only],
                            overrides={**passes_settings_.overrides},
                        )
                        for key, val in passes_settings__.overrides.items():
                            passes_settings__.overrides[key] = {**val}
                        for ext_name, ext_settings in model_settings.extensions.items():
                            ext_passes_settings = model_settings.passes
                            if ext_passes_settings is not None:
                                passes_settings__.overrides = {**passes_settings__.overrides}
                                passes_settings__ = passes_settings__.merge(ext_passes_settings)
                            if check_filter(self.name, passes_settings__.skip, passes_settings__.only):
                                logger.info("Skipped pass %s for extension %s", self.name, ext_name)
                                continue
                            kwargs__ = kwargs_.copy()
                            if passes_settings__.overrides:
                                overrides = passes_settings__.overrides.get(self.name)
                                if overrides:
                                    kwargs__.update(overrides)
                            future = executor.submit(
                                run_with_provenance,
                                self.handler,
                                self.name,
                                input_model,
                                ext_name,
                                settings=settings,
                                **kwargs__,
                            )
                            futures.append(future)
                    results = []
                    for i, future in enumerate(futures):
                        result = future.result()
                        input_model = inputs[i]
                        if result:
                            metrics = result.metrics
                            if metrics:
                                self.metrics["models"].append({input_model: metrics})
                        results.append(result)
                    # TODO: check results (metrics?)
            elif self.pass_scope == PassScope.MODEL:

                with ThreadPoolExecutor(max_workers=parallel) as executor:
                    futures = []
                    for input_model in inputs:
                        # passes_settings_ = dataclasses.replace(passes_settings)
                        # FIX
                        passes_settings_ = PassesSettings(
                            skip=[*passes_settings.skip],
                            only=[*passes_settings.only],
                            overrides={**passes_settings.overrides},
                        )
                        for key, val in passes_settings_.overrides.items():
                            passes_settings_.overrides[key] = {**val}
                        model_settings = settings.models.get(input_model)
                        model_passes_settings = model_settings.passes if model_settings is not None else None
                        kwargs__ = kwargs_.copy()
                        if model_passes_settings is not None:
                            passes_settings_.overrides = {**passes_settings_.overrides}
                            passes_settings_ = passes_settings_.merge(model_passes_settings)
                        if check_filter(self.name, passes_settings_.skip, passes_settings_.only):
                            logger.info("Skipped pass %s for model %s", self.name, input_model)
                            continue
                        if passes_settings_.overrides:
                            overrides = passes_settings_.overrides.get(self.name)
                            if overrides:
                                kwargs__.update(overrides)
                        future = executor.submit(
                            run_with_provenance, self.handler, self.name, input_model, settings=settings, **kwargs__
                        )
                        futures.append(future)
                    results = []
                    for i, future in enumerate(futures):
                        result = future.result()
                        input_model = inputs[i]
                        if result:
                            metrics = result.metrics
                            if metrics:
                                self.metrics["models"].append({input_model: metrics})
                        results.append(result)
                    # TODO: check results (metrics?)
            elif self.pass_scope == PassScope.GLOBAL:
                input_model = None
                result = run_with_provenance(self.handler, self.name, input_model, settings=settings, **kwargs_)
                if result:
                    metrics = result.metrics
                    if metrics:
                        self.metrics["models"].append({input_model: metrics})
            else:
                raise NotImplementedError
            end = time.time()
            diff = end - start
            self.status = PassStatus.COMPLETED
            self.metrics["start"] = start
            self.metrics["end"] = end
            self.metrics["time_s"] = diff
        except Exception as e:
            self.status = PassStatus.FAILED
            raise e
        return PassResult(metrics=self.metrics)


PROGRESS_MODES = ("none", "tqdm", "rich")
PROGRESS_ENV_VAR = "SEAL5_PROGRESS"


def get_progress_mode(settings: Optional[Seal5Settings]):
    """Resolve progress mode: SEAL5_PROGRESS env var (set by --progress CLI flag) overrides settings."""
    mode = os.environ.get(PROGRESS_ENV_VAR) or None
    if mode is not None:
        mode = mode.lower()
        if mode not in PROGRESS_MODES:
            raise ValueError(f"Invalid {PROGRESS_ENV_VAR}: {mode} (expected {', '.join(PROGRESS_MODES)})")
    else:
        mode = getattr(getattr(settings, "logging", None), "progress", None)
    return mode if mode in ("tqdm", "rich") else None


class PassManager:
    def __init__(
        self,
        name: str,
        pass_list: List[Seal5Pass],
        skip: Optional[List[str]] = None,
        only: Optional[List[str]] = None,
        parent: Optional["PassManager"] = None,
        parallel: Optional[int] = None,
    ):
        self.name = name
        self.pass_list = pass_list
        self.skip = skip if skip is not None else (parent.skip if parent else [])
        self.only = only if only is not None else (parent.only if parent else [])
        self.parallel = parallel if parallel is not None else (parent.parallel if parent else NUM_THREADS)
        self.metrics: dict = {}
        self.open: bool = False
        self.has_parent = parent is not None
        # Nested PatternGen managers can run in multiple model worker threads.
        self.activity = parent.activity if parent else monitoring.current_stage()

    @property
    def size(self):
        return len(self.pass_list)

    def __enter__(self):
        assert not self.open
        self.open = True
        logger.debug("Processing %d passes...", self.size)
        return self

    def __exit__(self, *exc):
        self.open = False
        logger.debug("Done.")
        # return False

    def run(
        self,
        input_models: List[str],
        settings: Optional[Seal5Settings] = None,
        env: Optional[dict] = None,
        verbose: bool = False,
    ):
        assert self.open, "PassManager needs context"
        start = time.time()
        self.metrics["passes"] = []
        # passes_settings = settings.passes
        # assert passes_settings is not None
        # assert passes_settings.per_model is not None

        # Verify model settings
        # TODO: move somewhere else?
        if settings is not None and not self.has_parent:
            if settings.models is not None:
                model_names = set(input_models)
                settings_model_names = set(settings.models.keys())
                unknown_models = settings_model_names - model_names
                ignore_unknown_models = False
                if len(unknown_models) > 0:
                    unknown_str = ", ".join(unknown_models)
                    known_str = ", ".join(model_names)
                    msg = f"Unknown model settings found: {unknown_str} (vs. {known_str})"
                    if ignore_unknown_models:
                        logger.warning(msg)
                    else:
                        logger.error(msg)
                        raise RuntimeError(msg)

        progress_mode = None if self.has_parent else get_progress_mode(settings)
        progress = None
        task = None
        pass_iter = self.pass_list
        if progress_mode == "tqdm":
            from tqdm import tqdm

            pass_iter = progress = tqdm(self.pass_list, desc=self.name, unit="pass")
        elif progress_mode == "rich":
            from rich.progress import Progress

            progress = Progress()
            progress.start()
            task = progress.add_task(self.name, total=len(self.pass_list))

        try:
            self._run_passes(pass_iter, input_models, settings, env, verbose, progress_mode, progress, task)
        finally:
            if progress_mode == "rich":
                progress.stop()
            elif progress_mode == "tqdm":
                progress.close()
        end = time.time()
        diff = end - start
        self.metrics["start"] = start
        self.metrics["end"] = end
        self.metrics["time_s"] = diff
        return PassResult(metrics=self.metrics)

    def _run_passes(self, pass_iter, input_models, settings, env, verbose, progress_mode, progress, task):
        for pass_ in pass_iter:
            if progress_mode == "tqdm":
                progress.set_postfix_str(pass_.name)
            elif progress_mode == "rich":
                progress.update(task, description=f"{self.name}: {pass_.name}")
            # input_models_ = []
            # for model_name in input_models:
            #    overrides = passes_settings.per_model.get(model_name, None)
            #    if overrides:
            if check_filter(pass_.name, self.skip, self.only):
                pass_.skip()
                if progress_mode == "rich":
                    progress.advance(task)
                continue
            assert pass_.is_pending, f"Pass {pass_.name} is not pending"
            with monitoring.active_pass(self.activity, pass_.name, input_models if self.has_parent else ()):
                result = pass_.run(input_models, settings=settings, env=env, verbose=verbose, parent=self)
            if result:
                metrics = result.metrics
                if metrics:
                    self.metrics["passes"].append({pass_.name: metrics})
            if progress_mode == "rich":
                progress.advance(task)


def filter_passes(
    passes: List[Seal5Pass],
    pass_name: Optional[str] = None,
    pass_type: Optional[PassType] = None,
    pass_scope: Optional[PassScope] = None,
):
    # TODO: support regex patters in name
    ret = []
    for pass_ in passes:
        if pass_name is not None:
            if pass_.name != pass_name:
                continue
        if pass_type is not None:
            if pass_.pass_type != pass_type:
                continue
        if pass_scope is not None:
            if pass_.pass_scope != pass_scope:
                continue
        ret.append(pass_)
    return ret
