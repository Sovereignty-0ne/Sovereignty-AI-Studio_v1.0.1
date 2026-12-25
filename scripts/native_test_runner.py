#!/usr/bin/env python3
"""First-party offline Python test runner; standard library only."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib.util
import inspect
import itertools
import json
import sys
import tempfile
import traceback
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for item in (ROOT, ROOT / "src", ROOT / "backend", ROOT / "prototypes"):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from scripts.native_testkit import Capture, Request, SkipTest, TempPathFactory, testkit

FORBIDDEN = ("import pytest", "from pytest", "pytest.", "@pytest")


class TestContext:
    def __init__(self):
        self.cleanups = []
        self.tmp_factory = TempPathFactory()
        self.request = Request()
        self.monkeypatch = testkit.MonkeyPatch()
        self.capsys = Capture()
        self.cleanups.extend([self.monkeypatch.undo, self.tmp_factory.cleanup])

    def builtin(self, name):
        if name == "tmp_path":
            temp = tempfile.TemporaryDirectory(prefix="sovereignty-test-")
            self.cleanups.append(temp.cleanup)
            return Path(temp.name)
        if name == "tmp_path_factory":
            return self.tmp_factory
        if name == "monkeypatch":
            return self.monkeypatch
        if name == "capsys":
            return self.capsys
        if name == "request":
            return self.request
        raise KeyError(name)

    def cleanup(self):
        for callback in reversed(self.cleanups):
            try:
                callback()
            except Exception:
                pass


def load_module(path: Path):
    relative = path.relative_to(ROOT).with_suffix("")
    name = "native_test_" + "_".join(relative.parts)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load test module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def fixture_table(module, cls=None):
    table = {}
    for name, value in vars(module).items():
        if inspect.isfunction(value) and getattr(value, "__native_fixture__", False):
            table[name] = (value, None)
    if cls is not None:
        for name, value in vars(cls).items():
            if inspect.isfunction(value) and getattr(value, "__native_fixture__", False):
                table[name] = (value, cls)
    return table


def param_cases(function):
    decorators = list(getattr(function, "__native_parametrize__", []))
    cases = [{}]
    for names, values in decorators:
        next_cases = []
        for value in values:
            values_tuple = tuple(value.values) if hasattr(value, "values") else ((value,) if len(names) == 1 else tuple(value))
            if len(values_tuple) != len(names):
                raise ValueError(f"parameter count mismatch for {function.__name__}")
            mapping = dict(zip(names, values_tuple))
            for prior in cases:
                next_cases.append({**prior, **mapping})
        cases = next_cases
    return cases


def fixture_param_cases(function, fixtures):
    names = list(inspect.signature(function).parameters)
    cases = [{}]
    for name in names:
        if name not in fixtures:
            continue
        fixture, _owner = fixtures[name]
        values = getattr(fixture, "__native_fixture_params__", None)
        if values:
            cases = [{**prior, name: value} for prior in cases for value in values]
    return cases


def resolve_arguments(function, context, fixtures, test_params=None, fixture_params=None, instance=None, stack=None):
    test_params = test_params or {}
    fixture_params = fixture_params or {}
    stack = stack or set()
    kwargs = {}
    for parameter in inspect.signature(function).parameters.values():
        name = parameter.name
        if name in test_params:
            kwargs[name] = test_params[name]
            continue
        try:
            kwargs[name] = context.builtin(name)
            continue
        except KeyError:
            pass
        if name in fixtures:
            if name in stack:
                raise RuntimeError(f"fixture dependency cycle: {name}")
            fixture, owner = fixtures[name]
            fixture_target = getattr(instance, name) if owner is not None and instance is not None else fixture
            next_stack = set(stack)
            next_stack.add(name)
            old_request = context.request
            context.request = Request(fixture_params.get(name))
            try:
                fixture_kwargs = resolve_arguments(
                    fixture_target, context, fixtures, {}, fixture_params, instance, next_stack
                )
                produced = fixture_target(**fixture_kwargs)
                if inspect.isgenerator(produced):
                    value = next(produced)
                    context.cleanups.append(lambda generator=produced: next(generator, None))
                elif inspect.isasyncgen(produced):
                    value = asyncio.run(produced.__anext__())
                    context.cleanups.append(lambda generator=produced: asyncio.run(generator.__anext__()))
                elif inspect.isawaitable(produced):
                    value = asyncio.run(produced)
                else:
                    value = produced
                kwargs[name] = value
            finally:
                context.request = old_request
            continue
        if parameter.default is not inspect.Parameter.empty:
            continue
        raise KeyError(f"unsupported fixture or parameter: {name}")
    return kwargs


def invoke(function, kwargs):
    if inspect.iscoroutinefunction(function):
        return asyncio.run(function(**kwargs))
    return function(**kwargs)


def run_test_case(function, label, module, fixtures, instance=None, test_params=None, fixture_params=None):
    test_params = test_params or {}
    fixture_params = fixture_params or {}
    skip = getattr(function, "__native_skipif__", None)
    if skip and skip[0]:
        return {"status": "SKIP", "name": label, "reason": skip[1]}
    context = TestContext()
    setup_done = False
    target = getattr(instance, function.__name__) if instance is not None else function
    try:
        if instance is not None:
            setup = getattr(instance, "setup_method", None)
            if setup:
                parameters = list(inspect.signature(setup).parameters.values())
                setup(function) if parameters else setup()
            set_up = getattr(instance, "setUp", None)
            if set_up:
                set_up()
            setup_done = True
        kwargs = resolve_arguments(target, context, fixtures, test_params, fixture_params, instance)
        with contextlib.redirect_stdout(context.capsys.stdout), contextlib.redirect_stderr(context.capsys.stderr):
            invoke(target, kwargs)
        return {"status": "PASS", "name": label}
    except SkipTest as exc:
        return {"status": "SKIP", "name": label, "reason": str(exc)}
    except KeyError as exc:
        return {"status": "BLOCKED", "name": label, "reason": str(exc)}
    except Exception:
        return {"status": "FAIL", "name": label, "error": traceback.format_exc()}
    finally:
        context.cleanup()
        if instance is not None and setup_done:
            try:
                tear = getattr(instance, "tearDown", None)
                if tear:
                    tear()
                teardown = getattr(instance, "teardown_method", None)
                if teardown:
                    parameters = list(inspect.signature(teardown).parameters.values())
                    teardown(function) if parameters else teardown()
            except Exception:
                pass


def record_outcome(report, outcome):
    if outcome["status"] == "PASS":
        report["executed"] += 1
    elif outcome["status"] == "SKIP":
        report["skipped"].append(outcome)
    elif outcome["status"] == "BLOCKED":
        report["blocked"].append(outcome)
    else:
        report["failures"].append(outcome)


def run_module(module, path, report):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    if suite.countTestCases():
        result = unittest.TextTestRunner(verbosity=1).run(suite)
        report["executed"] += result.testsRun
        if not result.wasSuccessful():
            report["failures"].append({"file": str(path.relative_to(ROOT)), "kind": "unittest", "failures": len(result.failures), "errors": len(result.errors)})

    module_fixtures = fixture_table(module)
    functions = [
        value for name, value in sorted(vars(module).items())
        if name.startswith("test_") and inspect.isfunction(value) and not getattr(value, "__native_fixture__", False)
    ]
    for function in functions:
        try:
            for test_params in param_cases(function):
                for fixture_params in fixture_param_cases(function, module_fixtures):
                    selected = {**test_params, **fixture_params}
                    label = f"{path.relative_to(ROOT)}::{function.__name__}[{selected}]" if selected else f"{path.relative_to(ROOT)}::{function.__name__}"
                    record_outcome(report, run_test_case(function, label, module, module_fixtures, test_params=test_params, fixture_params=fixture_params))
        except Exception:
            report["failures"].append({"file": str(path.relative_to(ROOT)), "test": function.__name__, "error": traceback.format_exc()})

    for name, cls in sorted(vars(module).items()):
        if not inspect.isclass(cls) or not name.startswith("Test") or issubclass(cls, unittest.TestCase):
            continue
        fixtures = fixture_table(module, cls)
        setup_class = getattr(cls, "setup_class", None)
        if setup_class:
            setup_class()
        try:
            methods = [value for method_name, value in sorted(vars(cls).items()) if method_name.startswith("test_") and inspect.isfunction(value)]
            for method in methods:
                try:
                    for test_params in param_cases(method):
                        for fixture_params in fixture_param_cases(method, fixtures):
                            selected = {**test_params, **fixture_params}
                            instance = cls()
                            label = f"{path.relative_to(ROOT)}::{name}.{method.__name__}[{selected}]" if selected else f"{path.relative_to(ROOT)}::{name}.{method.__name__}"
                            record_outcome(report, run_test_case(method, label, module, fixtures, instance, test_params, fixture_params))
                except Exception:
                    report["failures"].append({"file": str(path.relative_to(ROOT)), "class": name, "test": method.__name__, "error": traceback.format_exc()})
        finally:
            teardown_class = getattr(cls, "teardown_class", None)
            if teardown_class:
                teardown_class()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("roots", nargs="*", default=["tests"])
    args = parser.parse_args()
    roots = [Path(value).resolve() for value in args.roots]
    report = {"status": "PASS", "runner": "sovereignty-native-python", "executed": 0, "skipped": [], "blocked": [], "failures": []}
    files = []
    for root in roots:
        if not root.is_dir():
            report["blocked"].append({"root": str(root), "reason": "test root missing"})
            continue
        files.extend(sorted(root.rglob("test_*.py")))
    for path in sorted(set(files)):
        if any(part in {".git", ".venv", "venv", "__pycache__", "external", "node_modules"} for part in path.parts):
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        if any(token in source for token in FORBIDDEN):
            report["blocked"].append({"file": str(path.relative_to(ROOT)), "reason": "third-party test API remains; migrate to scripts.native_testkit"})
            continue
        try:
            run_module(load_module(path), path, report)
        except Exception:
            report["failures"].append({"file": str(path.relative_to(ROOT)), "error": traceback.format_exc()})
    if report["blocked"] or report["failures"] or report["executed"] == 0:
        report["status"] = "FAIL" if report["failures"] else "BLOCKED"
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
