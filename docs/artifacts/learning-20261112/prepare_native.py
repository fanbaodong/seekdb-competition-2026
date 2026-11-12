"""Build immutable local baseline and working sources with identical compiler flags."""
import argparse
import json
import pathlib
import subprocess
import tempfile

p = argparse.ArgumentParser()
p.add_argument("--variant", required=True)
args = p.parse_args()
here = pathlib.Path(__file__).resolve().parent
repo = here.parent / "repo"
root = pathlib.Path("/tmp/mvdb-performance-20261112")
build = root / args.variant
build.mkdir(parents=True, exist_ok=True)
source = build / "src"
source.mkdir(exist_ok=True)
for name in ("engine.cpp", "parser.cpp", "db.hpp"):
    if args.variant == "baseline":
        raw = subprocess.check_output(["git", "show", "053891820923d4b7f015fadbab747625599b09eb:src/" + name], cwd=repo)
    else:
        raw = (repo / "src" / name).read_bytes()
    (source / name).write_bytes(raw)
flags = ["g++", "-std=c++17", "-O3", "-DNDEBUG", "-Wall", "-Wextra", "-Wpedantic", "-I" + str(source)]
for name in ("engine", "parser"):
    subprocess.run(flags + ["-c", str(source / (name + ".cpp")), "-o", str(build / (name + ".o"))], check=True)
objects = [str(build / "engine.o"), str(build / "parser.o")]
for name, main in (("core_benchmark", "tests/benchmark.cpp"), ("core_tests", "tests/core_tests.cpp"), ("minivectordb", "tools/stdio_runner.cpp")):
    subprocess.run(flags + ["-I" + str(repo / "third_party"), str(repo / main)] + objects + ["-o", str(build / name)], check=True)
print(json.dumps({"variant": args.variant, "directory": str(build), "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0]}), flush=True)
