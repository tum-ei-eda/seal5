# SPDX-License-Identifier: Apache-2.0
"""Optional, isolated PatternGen extraction profiles and conservative rule merging."""

import json
from pathlib import Path
import re
import shutil
import time

import yaml

RULE = re.compile(r"(?m)^[ \t]*(?:let [^\n]+ in )?def[ \t]*:[ \t]*Pat<.*?>;", re.S)


def validate_profiles(profiles):
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("generation_profiles must be a nonempty list")
    names = set()
    for profile in profiles:
        if not isinstance(profile, dict) or set(profile) - {"name", "opt_level", "features"}:
            raise ValueError("Profile keys: name, opt_level, features")
        name = profile.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name in names:
            raise ValueError("Profile names must be unique safe path components")
        names.add(name)
        level = profile.get("opt_level", 3)
        if type(level) is not int or level not in range(4):
            raise ValueError("Profile opt_level must be an integer from 0 to 3")
        features = profile.get("features", [])
        if not isinstance(features, list) or any(
            not isinstance(f, str) or not re.fullmatch(r"[+-][A-Za-z0-9_-]+", f) for f in features
        ):
            raise ValueError("Profile features must be a list of signed feature names")


def split_rules(contents):
    outer = re.fullmatch(r"\s*(let Predicates = \[[^]]*\] in \{)\s*(.*?)\s*}\s*", contents, re.S)
    if outer is None:
        raise ValueError("Profile output must have one explicit predicate scope")
    rules = RULE.findall(outer[2])
    declaration = RULE.sub("", outer[2]).strip()
    if not rules or not re.fullmatch(r"let hasSideEffects[^\n]* in def \w+ : RVInst_[^\n]*;", declaration):
        raise ValueError("Unsupported profile output layout; refusing an unsafe merge")
    return outer[1], declaration, rules


def merge_profiles(outputs):
    """Deduplicate complete rules, retaining eligibility flags and operand mapping."""
    identity = None
    unique = {}
    for name, contents in outputs:
        scope, declaration, rules = split_rules(contents)
        key = (re.sub(r"\s+", "", scope), re.sub(r"\s+", "", declaration))
        if identity is not None and key != identity:
            raise ValueError("Profile instruction declarations or predicates differ")
        identity = key
        for rule in rules:
            rule_key = re.sub(r"\s+", "", rule)
            if rule_key not in unique:
                unique[rule_key] = {"text": rule.strip(), "profiles": []}
            unique[rule_key]["profiles"].append(name)
    if identity is None:
        raise ValueError("No successful profile output")
    text = scope + "\n\n" + declaration + "\n\n" + "\n\n".join(r["text"] for r in unique.values()) + "\n}\n"
    return text, list(unique.values())


def generation_time(records):
    values = [r.get("statistics", {}).get("seal5", {}).get("generation_time_s") for r in records]
    return sum(values) if all(value is not None for value in values) else None


def run_profiles(run, build_dir, src, dest, profiles, kwargs):
    """Keep every attempt; use the first successful profile's IR/test artifacts."""
    validate_profiles(profiles)
    if kwargs.get("gisel_table") or kwargs.get("skip_patterns") or not kwargs.get("skip_formats"):
        raise ValueError("generation_profiles requires TableGen patterns only (formats generated separately)")
    dest = Path(dest)
    dest.unlink(missing_ok=True)
    Path(str(dest) + ".stats").unlink(missing_ok=True)
    manifest_path = dest.with_suffix(".profiles.json")
    manifest = {"profiles": [], "primary_profile": None, "rules": []}
    outputs = []
    primary = None
    test_files = []
    started = time.perf_counter()
    try:
        for profile in profiles:
            directory = dest.parent / (dest.stem + ".profiles") / profile["name"]
            # Keep each invocation isolated; discard only this profile's prior generated artifacts.
            if directory.exists():
                shutil.rmtree(directory)
            directory.mkdir(parents=True)
            output = directory / dest.name
            options = dict(kwargs)
            # Apply the import budget once, after merging. Existing exclusions survive.
            options["gisel_max_expansion_nodes"] = None
            options["opt_level"] = profile.get("opt_level", 3)
            options["mattr"] = ",".join(filter(None, [kwargs.get("mattr"), *profile.get("features", [])]))
            options["test_mattr"] = kwargs.get("mattr")
            options["generate_codegen_tests"] = kwargs.get("generate_codegen_tests", True) and primary is None
            record = {
                "name": profile["name"],
                "opt_level": options["opt_level"],
                "mattr": options["mattr"],
                "status": "failed",
            }
            attempt = time.perf_counter()
            try:
                files = run(build_dir, src, output, **options) or []
                if not output.is_file():
                    raise AssertionError("Profile produced no usable TableGen file")
                split_rules(output.read_text())
                outputs.append((profile["name"], output.read_text()))
                record["status"] = "success"
                if primary is None:
                    primary = output
                    test_files = files
                    manifest["primary_profile"] = profile["name"]
            except AssertionError as exc:
                # Extraction failures are expected for some feature/optimization profiles.
                record["error"] = str(exc)
            except Exception as exc:
                record["error"] = str(exc)
                raise
            finally:
                record["elapsed_s"] = time.perf_counter() - attempt
                stats = Path(str(output) + ".stats")
                if stats.is_file():
                    record["statistics"] = yaml.safe_load(stats.read_text())
                manifest["profiles"].append(record)
        if not outputs:
            raise AssertionError("All PatternGen generation profiles failed")
        text, manifest["rules"] = merge_profiles(outputs)
        # Auxiliary files and tests share the same basename and relative helper references.
        for artifact in primary.parent.iterdir():
            if artifact.is_file() and artifact != primary:
                shutil.copyfile(artifact, dest.parent / artifact.name)
        from seal5.tools.cdsl2llvm import limit_gisel_expansion

        maximum = kwargs.get("gisel_max_expansion_nodes")
        excluded = 0
        primary_excluded = 0
        if maximum is not None:
            text, excluded = limit_gisel_expansion(text, maximum)
            _, primary_excluded = limit_gisel_expansion(primary.read_text(), maximum)
        manifest["gisel_budget_excluded_patterns"] = excluded
        manifest["primary_gisel_budget_excluded_patterns"] = primary_excluded
        dest.write_text(text)
        test_files = [str(dest.parent / Path(path).name) for path in test_files]
        stats_path = Path(str(dest) + ".stats")
        # Do not present one profile's extraction/import counters as merged evidence.
        stats = {
            "seal5": {
                "schema_version": 1,
                "mode": "tablegen",
                "returncode": 0,
                "generation_time_s": generation_time(manifest["profiles"]),
                "n_patterns": len(manifest["rules"]),
                "tablegen_bytes": dest.stat().st_size,
                "n_profiles": len(profiles),
                "n_failed_profiles": sum(r["status"] != "success" for r in manifest["profiles"]),
                "n_gisel_budget_excluded_patterns": 0,
            }
        }
        if primary_excluded:
            # Supplemental rules must not disable coverage of the primary profile.
            for path in test_files:
                if path.endswith(".test-cg-gisel.ll"):
                    test = Path(path)
                    text = test.read_text()
                    if "; UNSUPPORTED: true" not in text:
                        test.write_text(
                            "; UNSUPPORTED: true\n; GlobalISel expansion budget exceeded in the primary profile.\n"
                            + text
                        )
        stats["seal5"]["n_gisel_budget_excluded_patterns"] = excluded
        stats["seal5"]["gisel_max_expansion_nodes"] = maximum
        stats_path.write_text(yaml.safe_dump(stats, sort_keys=True))
        return test_files
    except Exception as exc:
        manifest["error"] = str(exc)
        raise
    finally:
        if not dest.is_file():
            data = {
                "seal5": {
                    "n_patterns": 0,
                    "returncode": 1,
                    "generation_time_s": generation_time(manifest["profiles"]),
                    "n_profiles": len(manifest["profiles"]),
                    "n_failed_profiles": sum(r["status"] != "success" for r in manifest["profiles"]),
                }
            }
            Path(str(dest) + ".stats").write_text(yaml.safe_dump(data))
        manifest["elapsed_s"] = time.perf_counter() - started
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
