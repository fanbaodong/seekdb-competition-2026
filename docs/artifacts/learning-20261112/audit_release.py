"""Independent pre-commit audit; never launches platform evaluation."""
import hashlib
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parent
repo = root.parent / "repo"
archive = repo / "docs/artifacts/learning-20261112"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def git(*args):
    return subprocess.check_output(["git", *args], cwd=repo)

def unique(pairs):
    result = {}
    for key, value in pairs:
        assert key not in result, "duplicate JSON key: " + key
        result[key] = value
    return result

def forbidden(value):
    raise ValueError("nonstandard JSON number: " + value)

def strict(raw):
    assert not raw.startswith(b"\xef\xbb\xbf"), "unexpected BOM"
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=forbidden)

raw = (repo / "agent/conversation.json").read_bytes()
data = strict(raw)
assert isinstance(data, dict) and data["synthetic"] is False
assert len(raw) <= 128 * 1024
assert raw == (repo / "conversation.json").read_bytes()
checksum = sha(raw)
for line in (repo / "agent/material.sha256").read_text().splitlines():
    expected, name = line.split("  ", 1)
    assert expected == sha((repo / name).read_bytes()) == checksum

manifest = strict((archive / "release-context.json").read_bytes())
assert manifest["passed"]
assert manifest["formal_platform_attempts_used_by_agent"] == 0
assert manifest["source_sha256"] == data["version_context"]["source_sha256"]
for name, digest in manifest["source_sha256"].items():
    assert sha((repo / name).read_bytes()) == digest, name
image = subprocess.check_output([
    "docker", "image", "inspect", "minivectordb:release-20261112",
    "--format", "{{.Id}}"], text=True).strip()
assert image == manifest["image"] == data["version_context"]["candidate_image_id"]
assert sha((root / "crash-release/minivectordb-linux").read_bytes()) == manifest["binary_sha256"]

official = manifest["official_package_commit"]
official_names = git("ls-tree", "-r", "--name-only", official, "--",
                     "STDIO_PROTOCOL.md", "mysqltest", "protocol_check").decode().splitlines()
assert len(official_names) == 49
for name in official_names:
    assert (repo / name).read_bytes() == git("show", official + ":" + name), name

ids = [m["id"] for m in data["conversations"]]
assert len(ids) == len(set(ids))
original = strict(git("show", manifest["base_commit"] + ":agent/conversation.json"))
assert data["conversations"][:len(original["conversations"])] == original["conversations"]
validation = strict((archive / "material-validation.json").read_bytes())
assert validation["material_sha256"] == checksum
for identifier, name in validation["actual_user_sources_preserved"].items():
    message = next(m for m in data["conversations"] if m["id"] == identifier)
    if identifier == "tx-plan":
        source = json.loads((root.parent / "learning-evidence/fresh-session/next-transaction-question.json").read_bytes())["participant_answer"]
    else:
        source = (archive / name).read_text(encoding="utf-8").removesuffix("\n")
    assert message["role"] == "user" and message["content"] == source
for identifier, question in strict((archive / "actual-questions.json").read_bytes()).items():
    assert next(m["content"] for m in data["conversations"] if m["id"] == identifier) == question

for experiment in data["experiments"]:
    artifact = repo / experiment["artifact"]
    assert sha(artifact.read_bytes()) == experiment["sha256"], artifact
    strict(experiment["output"].encode())
for entry in data["evidence_locations"]:
    value = data
    for part in entry["pointer"].split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    assert isinstance(value, str)
    assert entry["exact_excerpt"] in value and len(entry["exact_excerpt"]) <= 240

for name in ("release-core-and-parser.json", "release-resource.json", "release-stdio.json",
             "release-official-public.json", "release-protocol-five-receipt.json",
             "release-core-five-receipt.json"):
    assert strict((archive / name).read_bytes())["exit_code"] == 0, name
for name in ("release-protocol-five.json", "release-core-five.json", "memory-recheck.json", "transaction-final.json"):
    assert strict((archive / name).read_bytes())["passed"] is True, name
for name in ("release-protocol-five.json", "memory-recheck.json"):
    report = strict((archive / name).read_bytes())
    for trial in report["trials"]:
        assert trial["executable_or_image"] == manifest["image" if trial["variant"] == "candidate" else "baseline_image"]
        assert trial["exact_topk_and_distances_verified"]
        assert trial["durable_rows_bitwise_verified"] == 10000
crashes = strict((archive / "transaction-final.json").read_bytes())
assert crashes["binary_context"]["binary_sha256"] == manifest["binary_sha256"]
assert crashes["summary"]["cases"] == 35

result = {
    "passed": True, "scope": "Independent local pre-commit audit; no platform attempt",
    "base_commit": manifest["base_commit"], "image_id": image,
    "source_files_hashed": len(manifest["source_sha256"]), "official_files_byte_identical": len(official_names),
    "material_sha256": checksum, "material_bytes": len(raw),
    "actual_participant_messages": sum(m["role"] == "user" for m in data["conversations"]),
    "experiments_with_checked_artifact_hashes": len(data["experiments"]),
    "exact_excerpt_pointers": len(data["evidence_locations"]),
    "pending": "Bind committed Git objects and verify remote branch SHA after commit/push."
}
(archive / "release-audit.json").write_bytes((json.dumps(result, indent=2) + "\n").encode())
print(json.dumps(result))
