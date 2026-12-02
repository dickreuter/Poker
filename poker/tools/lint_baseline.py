"""Fail CI on Pylint findings introduced since the base revision."""

from collections import Counter
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


def base_ref(environ):
    ref = environ.get("LINT_BASE_REF", "").strip()
    if not ref or set(ref) == {"0"}:
        ref = "origin/" + (environ.get("LINT_DEFAULT_BRANCH") or "master")
    if ref.startswith("-"):
        raise ValueError("Invalid lint base revision")
    return ref


def diagnostic_key(diagnostic):
    path = diagnostic["path"].replace("\\", "/").lower()
    symbol = diagnostic["symbol"]
    message = diagnostic["message"]
    if symbol == "duplicate-code":
        modules = re.findall(r"^==([^:\n]+):\[\d+:\d+\]", message, re.MULTILINE)
        if modules:
            message = "duplicate-code: " + ", ".join(sorted(modules))
    else:
        message = re.sub(r"\(line \d+\)", "(line #)", message)
    return path, symbol, diagnostic.get("obj", ""), message


def line_mapping(old, new):
    mapping = {}
    matcher = SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    for tag, old_start, old_end, new_start, _ in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(old_end - old_start):
                mapping[old_start + offset + 1] = new_start + offset + 1
    return mapping


def changed_line_maps(root, ref):
    result = subprocess.run(
        ["git", "diff", "--name-status", "-z", "--no-renames", ref, "--", "poker"],
        cwd=root, capture_output=True, check=True,
    )
    fields = result.stdout.split(b"\0")
    mappings = {}
    for index in range(0, len(fields) - 1, 2):
        status = fields[index].decode("ascii")
        name = os.fsdecode(fields[index + 1])
        path = name.replace("\\", "/").lower()
        if status == "A":
            mappings[path] = {}
        elif status != "D":
            old = subprocess.run(
                ["git", "show", f"{ref}:{name}"], cwd=root,
                capture_output=True, check=True,
            ).stdout
            mappings[path] = line_mapping(old, (root / name).read_bytes())
    return mappings


def _mapped_line(path, line, mappings):
    return mappings[path].get(line) if path in mappings else line


def _duplicate_parts(diagnostic):
    if diagnostic["symbol"] != "duplicate-code":
        return []
    return [(module, int(start), int(end)) for module, start, end in re.findall(
        r"^==([^:\n]+):\[(\d+):(\d+)\]", diagnostic["message"], re.MULTILINE
    )]


def _duplicate_coverage(diagnostic, mappings, root):
    parts = _duplicate_parts(diagnostic)
    modules = tuple(sorted(part[0] for part in parts))
    coverage = set()
    for module, start, end in parts:
        stem = module.replace(".", "/")
        path = stem + ".py" if (root / (stem + ".py")).is_file() else stem + "/__init__.py"
        path = path.lower()
        for line in range(start + 1, end + 1):
            mapped = _mapped_line(path, line, mappings)
            if mapped is not None:
                coverage.add((modules, path, mapped))
    return coverage


def new_findings(baseline, current, mappings=None, root=None):
    mappings = mappings or {}
    root = root or Path.cwd()
    old = Counter()
    duplicate_coverage = set()
    for item in baseline:
        if _duplicate_parts(item):
            duplicate_coverage.update(_duplicate_coverage(item, mappings, root))
        else:
            key = diagnostic_key(item)
            line = _mapped_line(key[0], item["line"], mappings)
            if line is not None:
                old[(key, line)] += 1

    added = Counter()
    for item in current:
        key = diagnostic_key(item)
        if _duplicate_parts(item):
            if _duplicate_coverage(item, {}, root) - duplicate_coverage:
                added[(key, item["line"])] += 1
        elif old[(key, item["line"])]:
            old[(key, item["line"])] -= 1
        else:
            added[(key, item["line"])] += 1
    return added


def run_pylint(directory, config):
    command = [
        sys.executable, "-m", "pylint", "--persistent=n",
        "--output-format=json", "--reports=n", "--score=n",
        f"--rcfile={config}", "poker",
    ]
    result = subprocess.run(command, cwd=directory, capture_output=True, text=True, check=False)
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    if result.returncode < 0 or result.returncode & 33:
        raise RuntimeError(f"Pylint could not run successfully (exit {result.returncode})")
    try:
        findings = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Pylint returned invalid JSON") from exc
    if not isinstance(findings, list):
        raise RuntimeError("Pylint returned an unexpected report")
    return findings


def _report(baseline, current, added):
    for finding in current:
        print(
            f"{finding['path']}:{finding['line']}:{finding['column']}: "
            f"{finding['message-id']}: {finding['message']} ({finding['symbol']})"
        )
    print(f"\nPylint baseline: {len(baseline)} findings; current: {len(current)}; "
          f"new: {sum(added.values())}")
    if added:
        print("\nNew Pylint findings:")
        for ((path, symbol, obj, message), line), count in sorted(added.items()):
            print(f"{path}:{line}: {symbol} ({obj}): {message} [count: {count}]")


def main():
    root = Path(__file__).resolve().parents[2]
    config = root / ".pylintrc"
    ref = base_ref(os.environ)
    with tempfile.TemporaryDirectory(prefix="poker-lint-") as directory:
        temporary = Path(directory)
        archive = temporary / "base.zip"
        with archive.open("wb") as output:
            subprocess.run(
                ["git", "archive", "--format=zip", ref, "poker"],
                cwd=root, stdout=output, check=True,
            )
        with zipfile.ZipFile(archive) as source:
            source.extractall(temporary)
        baseline = run_pylint(temporary, config)
        current = run_pylint(root, config)

    added = new_findings(baseline, current, changed_line_maps(root, ref), root)
    _report(baseline, current, added)
    return int(bool(added))


if __name__ == "__main__":
    sys.exit(main())
