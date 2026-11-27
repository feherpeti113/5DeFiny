#!/usr/bin/env python3
"""Collect TASK-02.7 analysis artifacts without running a FiveAxis calculation.

Run `python3 scripts/export_task_02_7_analysis.py` from any directory.
The default outputs are 2.7.x.zip and TASK-02_7_DATA_EXPORT_REPORT.md at the
repository root. Only the Python standard library is required.
"""

import argparse
import base64
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import datetime, timezone
import fcntl
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import struct
import subprocess
import tempfile
import time
import zipfile
import zlib


MAX_ZIP_BYTES = 200_000_000
OUTPUT = "2.7.x.zip"
REPORT = "TASK-02_7_DATA_EXPORT_REPORT.md"
PROFILE_CONFIG = "fiveaxis_machine_geometry_v1_2.json"
TASK = re.compile(r"(?:^|[^a-z0-9])(?:task[_. -]*)?0?2[_. -]+0?7[_. -]+0?([1-5])(?:$|[^a-z0-9])", re.I)
GENERATION = re.compile(r"(?:^|[^a-z0-9])g[0-3](?:$|[^a-z0-9])", re.I)
RUN_SCRIPT = re.compile(r"(?:^|\s)(\S*task_02_07_05_head_position\.py)(?=\s|$)")
DB_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".db3"}
SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")
DATA_SUFFIXES = {".png", ".csv", ".json", ".jsonl", ".npz", ".md", ".txt", ".log"}
CATEGORIES = ("images", "generation_data", "collision_data", "database", "reports", "metadata")
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache"}
RESULT_DIRS = {"headless_results", "scratchpad", "reports", "results", "outputs"}
CHUNK_SIZE = 1024 * 1024


def utc_time():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def modified_at(st):
    seconds, ns = divmod(st.st_mtime_ns, 1_000_000_000)
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{ns:09d}Z"


def file_stamp(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=json_value) + "\n",
                    encoding="utf-8")
    return path


def json_value(value):
    if isinstance(value, bytes):
        return {"sqlite_blob_base64": base64.b64encode(value).decode("ascii")}
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


def command_output(args):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=4,
                            env={**os.environ, "LC_ALL": "C"})
    if result.returncode:
        raise OSError(f"{args[0]} exited with {result.returncode}")
    return result.stdout


def observe_producer(root):
    """Identify only this checkout's producer. Return evidence without signalling it."""
    observation = {"at_utc": utc_time(), "processes": [], "available": True, "errors": []}
    try:
        listing = command_output(["ps", "-axo", "pid=,lstart=,state=,time=,comm=,args="])
    except (OSError, subprocess.SubprocessError) as exc:
        observation.update(available=False, errors=[str(exc)])
        return observation
    for line in listing.splitlines():
        fields = line.strip().split(maxsplit=9)
        if len(fields) != 10 or not Path(fields[9].split(maxsplit=1)[0]).name.lower().startswith("python"):
            continue
        match = RUN_SCRIPT.search(fields[9])
        if match is None:
            continue
        pid = int(fields[0])
        paths = {}
        try:
            listing = command_output(["lsof", "-a", "-p", str(pid), "-d", "cwd,1,2", "-Fn"])
            fd = None
            for record in listing.splitlines():
                if record.startswith("f"):
                    fd = record[1:]
                if fd is not None and record.startswith("n"):
                    paths[fd] = record[1:]
        except (OSError, subprocess.SubprocessError):
            # Linux exposes the same observations through procfs.
            for fd, link in (("cwd", "cwd"), ("1", "fd/1"), ("2", "fd/2")):
                try:
                    paths[fd] = os.readlink(f"/proc/{pid}/{link}")
                except OSError:
                    continue
        script = Path(match.group(1))
        if script.is_absolute():
            matches_root = script.resolve() == root / "scripts" / script.name
        elif "cwd" in paths:
            matches_root = (Path(paths["cwd"]) / script).resolve() == root / "scripts" / script.name
        else:
            observation["available"] = False
            observation["errors"].append(f"PID {pid}: repository working directory unavailable")
            continue
        if not matches_root:
            continue
        logs = sorted({name for fd, name in paths.items()
                       if fd in {"1", "2"} and Path(name).is_absolute() and Path(name).suffix == ".log"
                       and ("scratchpad" in Path(name).parts or root in Path(name).parents)})
        observation["processes"].append({
            "pid": pid, "started_at": " ".join(fields[1:6]), "state": fields[6],
            "cpu_time": fields[7], "command": fields[9][match.start(1):],
            "run_logs": logs,
        })
    return observation


def classify(relative):
    """Return category, inclusion priority and whether the input is a SQLite companion."""
    name = relative.name.lower()
    context = relative.as_posix().lower()
    parts = set(context.split("/"))
    direct_task = TASK.search(context)
    generation = GENERATION.search(context)
    if name == PROFILE_CONFIG:
        return "metadata", 0, False
    result_context = bool(RESULT_DIRS & parts)
    relevant = direct_task or (result_context and (generation or name.startswith("head_position")
                                                  or name.startswith("hp_all.")))
    if not relevant:
        return None
    suffix = relative.suffix.lower()
    if any(name.endswith(companion) and Path(name[:-len(companion)]).suffix in DB_SUFFIXES
           for companion in SIDECAR_SUFFIXES):
        return "database", 5, True
    if suffix in DB_SUFFIXES:
        return "database", 5, False
    if suffix not in DATA_SUFFIXES and not name.endswith(".csv.gz"):
        return None
    if suffix == ".png":
        return "images", 1, False
    if suffix in {".md", ".txt", ".log"}:
        return "reports", 0, False
    if any(token in name for token in ("fingerprint", "profile", "config", "metadata", "coordinate")):
        return "metadata", 0, False
    if "summary" in name or suffix == ".json":
        return "generation_data", 2, False
    if any(token in name for token in ("boundary", "boundaries", "collision", "clearance",
                                       "distance", "limit", "interval", "obstacle")):
        return "collision_data", 3, False
    return "generation_data", 4, False


def external_archive_name(path, base):
    directory_id = hashlib.sha256(os.fsencode(base)).hexdigest()[:12]
    return f"external_scratchpad/{directory_id}/{path.relative_to(base).as_posix()}"


def discover_sources(root, extra_logs):
    found = {}
    scan_errors = []

    def scan(base, external=False):
        for directory, dirs, files in os.walk(base, onerror=lambda exc: scan_errors.append(str(exc))):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                             and not d.startswith((".venv", ".task_02_7_export-")))
            for name in sorted(files):
                if name in {OUTPUT, REPORT}:
                    continue
                path = Path(directory) / name
                rel = path.relative_to(base.parent if external else root)
                classification = classify(rel)
                if classification is None:
                    continue
                key = str(path) if external else rel.as_posix()
                archive_name = external_archive_name(path, base.parent) if external else key
                found[key] = (path, archive_name, *classification)

    scan(root)
    scratchpads = set()
    for path in extra_logs:
        path = Path(os.path.abspath(path))
        if path.is_relative_to(root):
            name = path.relative_to(root).as_posix()
            archive_name = name
        else:
            name = str(path)
            archive_name = external_archive_name(path, path.parent)
            if path.parent.name == "scratchpad":
                scratchpads.add(path.parent)
        found[name] = (path, archive_name, "reports", 0, False)
    # A producer-linked scratchpad can hold earlier runs moved out of the project tree.
    # Limit discovery there to explicitly task-named directories.
    for scratchpad in sorted(scratchpads):
        try:
            for related in sorted(scratchpad.iterdir()):
                task = TASK.search(related.name)
                if task is not None and task.group(1) == "5" and related.is_dir() and not related.is_symlink():
                    scan(related, external=True)
        except OSError as exc:
            scan_errors.append(str(exc))
    return found, scan_errors


def read_stable(path, target=None, attempts=3):
    """Hash one stable revision of a regular file, optionally staging its exact bytes."""
    last_error = None
    for _ in range(attempts):
        digest = hashlib.sha256()
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as source:
                before = os.fstat(source.fileno())
                if not stat.S_ISREG(before.st_mode):
                    raise OSError(f"Not a regular file: {path}")
                # Read at most the opened file's size, even for an actively appended log.
                remaining = before.st_size
                if target is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") if target is not None else open(os.devnull, "wb") as dest:
                    while remaining:
                        block = source.read(min(CHUNK_SIZE, remaining))
                        if not block:
                            break
                        digest.update(block)
                        if target is not None:
                            dest.write(block)
                        remaining -= len(block)
                after = os.fstat(source.fileno())
                if remaining == 0 and file_stamp(before) == file_stamp(after) == file_stamp(path.lstat()):
                    return digest.hexdigest(), after
            last_error = "Source changed during read"
        except OSError as exc:
            last_error = str(exc)
        if target is not None:
            target.unlink(missing_ok=True)
    raise OSError(last_error)


def check_png(path):
    """Check PNG signature, chunk checksums, header, and compressed image bitstream."""
    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Invalid PNG signature")
        types = []
        pixels = zlib.decompressobj()
        while True:
            header = stream.read(8)
            if len(header) != 8:
                raise ValueError("Missing PNG IEND")
            length, kind = struct.unpack(">I4s", header)
            if not types and (kind != b"IHDR" or length != 13):
                raise ValueError("Invalid PNG IHDR")
            types.append(kind)
            crc = zlib.crc32(kind)
            remaining = length
            while remaining:
                block = stream.read(min(CHUNK_SIZE, remaining))
                if not block:
                    raise ValueError("Truncated PNG chunk")
                crc = zlib.crc32(block, crc)
                remaining -= len(block)
                if kind == b"IDAT":
                    while block:
                        pixels.decompress(block, CHUNK_SIZE)
                        block = pixels.unconsumed_tail
            if stream.read(4) != struct.pack(">I", crc):
                raise ValueError("Invalid PNG chunk CRC")
            if kind == b"IEND":
                if length or stream.read(1) or not pixels.eof or pixels.unused_data:
                    raise ValueError("Invalid PNG image stream or trailer")
                return


def inspect_file(path):
    """Parse a staged file by its format and return a row count when defined."""
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix == ".png":
        check_png(path)
    elif suffix == ".npz":
        with zipfile.ZipFile(path) as data:
            if data.testzip() is not None:
                raise ValueError("Invalid NPZ member CRC")
            for member in data.infolist():
                if member.is_dir():
                    continue
                with data.open(member) as array:
                    if array.read(6) != b"\x93NUMPY":
                        raise ValueError(f"Invalid NPY header: {member.filename}")
    elif suffix == ".json":
        with path.open(encoding="utf-8-sig") as stream:
            data = json.load(stream)
        return len(data) if isinstance(data, list) else None
    elif suffix == ".jsonl":
        with path.open(encoding="utf-8-sig") as stream:
            count = 0
            for line in stream:
                if line.strip():
                    json.loads(line)
                    count += 1
            return count
    elif suffix == ".csv" or name.endswith(".csv.gz"):
        opener = gzip.open if name.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, None)
            if not header:
                return 0
            count = 0
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise ValueError(f"CSV width mismatch at line {reader.line_num}")
                count += 1
            return count
    else:
        with path.open(encoding="utf-8-sig") as stream:
            for _ in stream:
                pass
    return None


def candidate(category, name, path, priority, sources=(), representation="derived", records=None):
    return {"path": f"{category}/{name}", "local": path, "priority": priority,
            "sources": list(sources), "representation": representation, "records": records}


def stage_database(path, name, archive_name, work, entry):
    snapshot = work / "snapshots" / archive_name
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    result = inspect_export_database(path, snapshot, full_snapshot_limit=MAX_ZIP_BYTES)
    entry["source_records"] = result["row_count"]
    prefix = work / "sqlite_metadata" / archive_name
    outputs = [candidate("database", archive_name + ".schema.json",
                         write_json(prefix.with_name(prefix.name + ".schema.json"), result["schema"]),
                         2, [name], "sqlite_schema")]
    stats = {"original_path": name, "row_count": result["row_count"],
             "metadata": result["metadata"], "tables": {
                 table: {key: value for key, value in values.items() if key != "samples"}
                 for table, values in result["tables"].items()}}
    outputs.append(candidate("database", archive_name + ".statistics.json",
                             write_json(prefix.with_name(prefix.name + ".statistics.json"), stats),
                             2, [name], "sqlite_statistics"))
    if result["sample_count"]:
        path_out = prefix.with_name(prefix.name + ".samples.jsonl")
        with path_out.open("w", encoding="utf-8") as stream:
            for table, values in result["tables"].items():
                for row in values["samples"]:
                    stream.write(json.dumps({"table": table, "sample": row}, ensure_ascii=False,
                                            default=json_value) + "\n")
        outputs.append(candidate("database", archive_name + ".samples.jsonl", path_out, 4,
                                 [name], "sqlite_sample", result["sample_count"]))
    if result["snapshot"]:
        outputs.append(candidate("database", archive_name, snapshot, 5, [name],
                                 "sqlite_backup", result["row_count"]))
    elif "snapshot_omission" in result:
        entry["full_snapshot_omission"] = result["snapshot_omission"]
    else:
        entry["full_snapshot_omission"] = "SQLite backup exceeds the 200,000,000-byte pre-staging threshold"
    return result, outputs


def stage_sources(found, work):
    entries, stamps, staged, databases, outputs = {}, {}, {}, {}, []
    for name, (path, archive_name, category, priority, sidecar) in found.items():
        entry = entries[name] = {"original_path": name, "size_bytes": None,
                                 "modified_at_utc": None, "mtime_ns": None, "source_sha256": None,
                                 "source_records": None, "disposition_notes": []}
        try:
            initial = path.lstat()
            stamps[name] = file_stamp(initial)
            entry.update(size_bytes=initial.st_size, modified_at_utc=modified_at(initial),
                         mtime_ns=initial.st_mtime_ns)
            if not stat.S_ISREG(initial.st_mode):
                raise OSError("Skipped non-regular file (including symbolic links)")
        except OSError as exc:
            entry.update(disposition_notes=[str(exc)], staging_error=True)
    # Capture all DBs first. Plain files are staged afterward, with the run log last.
    order = sorted(found, key=lambda name: (found[name][2] != "database",
                                            found[name][0].suffix == ".log", name))
    for name in order:
        path, archive_name, category, priority, sidecar = found[name]
        entry = entries[name]
        if entry.get("staging_error"):
            continue
        try:
            if sidecar:
                entry["disposition_notes"].append(
                    "SQLite companion file. The backup provides committed data when safely obtainable.")
                entry["source_sha256"], _ = read_stable(path)
            elif category == "database":
                try:
                    entry["source_sha256"], digest_stat = read_stable(path)
                    entry["sha256_revision_changed_since_discovery"] = file_stamp(digest_stat) != stamps[name]
                except OSError as exc:
                    entry["disposition_notes"].append(f"Source byte hash unavailable: {exc}")
                result, members = stage_database(path, name, archive_name, work, entry)
                databases[name] = result
                outputs.extend(members)
            else:
                target = work / "sources" / archive_name
                digest, copied = read_stable(path, target)
                entry.update(source_sha256=digest, staged_size_bytes=copied.st_size,
                             staged_modified_at_utc=modified_at(copied),
                             sha256_revision_changed_since_discovery=file_stamp(copied) != stamps[name])
                count = inspect_file(target)
                entry["source_records"] = count
                staged[name] = target
                outputs.append(candidate(category, archive_name, target, priority, [name],
                                         "original", count))
        except (OSError, sqlite3.Error, ValueError, RuntimeError, UnicodeError, zipfile.BadZipFile,
                zlib.error, csv.Error, struct.error) as exc:
            entry["disposition_notes"].append(f"{type(exc).__name__}: {exc}")
            entry["staging_error"] = True
    return entries, stamps, staged, databases, outputs


def make_profile_metadata(work, staged, entries):
    configs = [name for name in staged if Path(name).name.lower() == PROFILE_CONFIG]
    rows = []
    for name in configs:
        with staged[name].open(encoding="utf-8-sig") as stream:
            config = json.load(stream)
        digest = entries[name]["source_sha256"]
        references = []
        for source, path in staged.items():
            if path.suffix.lower() != ".json" or "summary" not in path.name.lower():
                continue
            with path.open(encoding="utf-8-sig") as stream:
                summary = json.load(stream)
            identity = summary.get("identity") if isinstance(summary, dict) else None
            if isinstance(identity, dict) and identity.get("config_sha256") == digest:
                references.append({"source": source, "reported_identity": identity})
        rows.append({"path": name, "sha256": digest, "units": config.get("units", "NOT_AVAILABLE"),
                     "configuration_coordinate_convention": config.get("coordinate_convention", "NOT_AVAILABLE"),
                     "matching_run_identities": references})
    model = {"model_z": "+Z up; nozzle plane Z = 0",
             "actuators": "Z1/Z2/Z3: ball-joint centers, positive down",
             "config_world_z": "+Z down; world_z = nozzle_tip_world_z_mm - model_z",
             "evidence": "versions/v2.0.11/source/core/machine/machine_profiles.py:388–396"}
    # Attach the convention only to the profile it describes.
    payload = {"profile_configs": rows, "config-v1.2_runtime_coordinate_convention": model if rows else "NOT_AVAILABLE"}
    return candidate("metadata", "profile_config_provenance.json",
                     write_json(work / "profile_config_provenance.json", payload), 0, configs)


def check_sources(found, entries, stamps, root, extra_logs):
    checked = {}
    current, errors = discover_sources(root, extra_logs)
    for name, (path, _, _, _, _) in found.items():
        entry = entries[name]
        try:
            digest, final = read_stable(path, attempts=1)
            entry["post_export_source_sha256"] = digest
            entry["post_export_size_bytes"] = final.st_size
            entry["post_export_mtime_ns"] = final.st_mtime_ns
            if stamps.get(name) == file_stamp(final) and digest == entry["source_sha256"]:
                checked[name] = "UNCHANGED"
            elif stamps.get(name) != file_stamp(final) or entry["source_sha256"] not in {None, digest}:
                checked[name] = "SOURCE_CHANGED_DURING_OBSERVATION"
            else:
                checked[name] = "UNVERIFIABLE"
        except OSError as exc:
            checked[name] = "UNVERIFIABLE"
            entry["disposition_notes"].append(f"Final source check: {exc}")
        entry["source_verification"] = checked[name]
    return {"counts": dict(Counter(checked.values())), "new_paths_since_discovery": sorted(current.keys() - found.keys()),
            "scan_errors": errors}


def measure(item):
    digest = hashlib.sha256()
    compressor = zlib.compressobj(6, zlib.DEFLATED, -15)
    compressed_size = size = 0
    with item["local"].open("rb") as stream:
        for block in iter(lambda: stream.read(CHUNK_SIZE), b""):
            size += len(block)
            digest.update(block)
            compressed_size += len(compressor.compress(block))
    compressed_size += len(compressor.flush())
    item.update(size_bytes=size, sha256=digest.hexdigest(), compressed_bytes=compressed_size)
    # Local + central headers, both copies of the entry name, and ZIP64 headroom.
    return compressed_size + 120 + 2 * len(item["path"].encode("utf-8"))


def member_json(item):
    return {key: item[key] for key in ("path", "priority", "sources", "representation",
                                       "records", "size_bytes", "sha256")}


def summarize_selection(entries, included, omitted):
    exported = defaultdict(list)
    excluded = defaultdict(list)
    for item in included:
        for name in item["sources"]:
            exported[name].append(item)
    for item in omitted:
        for name in item["sources"]:
            excluded[name].append(item["path"])
    rows = []
    for name, entry in entries.items():
        members = exported[name]
        own_members = [item for item in members if item["representation"] != "derived"]
        records = [item["records"] for item in own_members if item["records"] is not None]
        count = entry["source_records"]
        exported_count = max(records, default=0) if count is not None else None
        omitted_count = count - exported_count if count is not None else None
        skipped = excluded[name]
        if entry.get("staging_error"):
            status = "BLOCKED"
        elif any(item["representation"] in {"sqlite_backup", "original"} for item in own_members):
            status = "EXPORTED"
        elif own_members:
            status = "REPRESENTATIVE_EXPORT"
        else:
            status = "OMITTED"
        comparison = {
            item["path"]: item["sha256"] == entry["source_sha256"]
            for item in own_members if item["representation"] in {"original", "sqlite_backup"}
            and entry["source_sha256"] is not None
        }
        rows.append({**entry, "export_status": status,
                     "archive_entries": [item["path"] for item in members],
                     "source_sha256_matches_archive": comparison,
                     "exported_records": exported_count, "omitted_records": omitted_count,
                     "excluded_archive_entries": skipped})
    return rows


def build_manifest(root, entries, selected, omitted, cap, scan_errors, source_checks,
                   observations, generation_info):
    rows = summarize_selection(entries, selected, omitted)
    return {"format_version": 1, "created_at_utc": utc_time(), "project_root": str(root),
            "max_zip_bytes": cap, "compression": "ZIP_DEFLATED",
            "sources": "Project-relative POSIX paths unless absolute (explicit or observed run logs).",
            "capture_method": "Individual stable file revisions and independent consistent SQLite backups.",
            "source_sha256_method": (
                "Original SHA-256 is a stable byte read. Backup SHA-256 describes a SQLite export image "
                "and can differ from the original pager-file bytes, including for committed WAL data."),
            "record_count_method": (
                "Per-source parsed tabular rows and SQLite table rows. An included full SQLite backup "
                "supersedes its sample count. Different sources can describe the same physical sample. "
                "Null means no record count was available; generated forms are excluded from totals."),
            "files": rows, "archive_members": [member_json(item) for item in selected],
            "omitted_members": [{"path": item["path"], "sources": item["sources"], "records": item["records"],
                                "reason": "ZIP size budget"} for item in omitted],
            "source_scan_errors": scan_errors, "source_verification": source_checks,
            "producer_observations": observations, "generation_analysis": generation_info}


def zip_info(name):
    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def save_archive(path, selected, manifest):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for category in CATEGORIES:
            archive.writestr(zip_info(category + "/"), b"")
        for item in selected:
            with item["local"].open("rb") as source, archive.open(zip_info(item["path"]), "w") as target:
                shutil.copyfileobj(source, target, CHUNK_SIZE)
        archive.writestr(zip_info("MANIFEST.json"),
                         json.dumps(manifest, ensure_ascii=False, indent=2, default=json_value) + "\n")


def verify_archive(path, manifest, cap):
    size = path.stat().st_size
    if size > cap:
        raise ValueError(f"ZIP contains {size} bytes, limit {cap}")
    expected = {item["path"]: item for item in manifest["archive_members"]}
    originals = {row["original_path"]: row["source_sha256"] for row in manifest["files"]}
    with zipfile.ZipFile(path) as archive:
        files = [info for info in archive.infolist() if not info.is_dir()]
        if sorted(item.filename for item in files) != sorted([*expected, "MANIFEST.json"]):
            raise ValueError("ZIP member inventory differs from the manifest")
        if any(item.compress_type != zipfile.ZIP_DEFLATED for item in files):
            raise ValueError("One or more ZIP members are missing DEFLATE compression")
        if json.loads(archive.read("MANIFEST.json"))["archive_members"] != manifest["archive_members"]:
            raise ValueError("ZIP manifest does not match the generated member inventory")
        for info in files:
            if info.filename == "MANIFEST.json":
                continue
            item = expected[info.filename]
            digest = hashlib.sha256()
            with archive.open(info) as stream:
                for block in iter(lambda: stream.read(CHUNK_SIZE), b""):
                    digest.update(block)
            if digest.hexdigest() != item["sha256"] or info.file_size != item["size_bytes"]:
                raise ValueError(f"SHA-256/size mismatch for {info.filename}")
            if item["representation"] == "original":
                if digest.hexdigest() != originals[item["sources"][0]]:
                    raise ValueError(f"Original SHA-256 mismatch for {info.filename}")
    return size


def package(work, root, entries, outputs, cap, scan_errors, source_checks, observations, generation_info):
    ordered = sorted(outputs, key=lambda item: (item["priority"], item["path"]))
    paths = [item["path"] for item in ordered]
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicate archive output path")
    selected, omitted = [], []
    available = cap - 32_768
    for item in ordered:
        estimated = measure(item)
        if estimated > available:
            omitted.append(item)
        else:
            selected.append(item)
            available -= estimated
    archive = work / OUTPUT
    while True:
        manifest = build_manifest(root, entries, selected, omitted, cap, scan_errors, source_checks,
                                  observations, generation_info)
        save_archive(archive, selected, manifest)
        if archive.stat().st_size <= cap:
            return archive, manifest
        if not selected:
            raise ValueError("ZIP size budget is too small for MANIFEST.json")
        omitted.append(selected.pop())


def check_generated(outputs):
    for item in outputs:
        if item["representation"] in {"original", "sqlite_backup"}:
            continue
        count = inspect_file(item["local"])
        if item["records"] is not None and count != item["records"]:
            raise ValueError(f"Derived record count mismatch in {item['path']}: {count} != {item['records']}")


def process_check(observations, final_process, study):
    before = observations["before"]
    if not observations["available"] or not final_process["available"]:
        return ("BLOCKED", "A futó folyamat azonosításának egy része nem volt megfigyelhető.")
    initial = {(entry["pid"], entry["started_at"]) for entry in before}
    latest = {(entry["pid"], entry["started_at"]) for entry in final_process["processes"]}
    if initial and initial <= latest:
        ids = ", ".join(str(pid) for pid, _ in sorted(initial))
        return ("PASS", f"Ugyanaz a TASK-02.7.5 folyamat az export előtt és után is látható (PID {ids}).")
    if study.get("status") == "COMPLETE_FOR_ALL_DEFAULT_POSITIONS" and not latest:
        return ("PASS", "A futási bizonyítékok befejezést jeleznek. Az ellenőrzéskor nincs aktív producer.")
    return ("BLOCKED", "Az export végén elérhető folyamatadat nem bizonyít folytonosságot vagy befejezést.")


def result_lines(root, manifest, size):
    analysis = manifest["generation_analysis"]
    indexed = Counter(item["representation"] for item in manifest["archive_members"])
    categories = Counter(item["path"].split("/", 1)[0] for item in manifest["archive_members"])
    states = analysis.get("generations", {})
    stage_labels = ", ".join(f"{gen} = {states.get(gen, {}).get('status', 'UNKNOWN')}"
                             for gen in ("G0", "G1", "G2", "G3"))
    totals = {field: sum(source[field] or 0 for source in manifest["files"])
              for field in ("exported_records", "omitted_records")}
    db_entries = sum(any(name.startswith("database/") for name in source["archive_entries"])
                     for source in manifest["files"])
    study = analysis.get("task_02_7_5", {})
    return [
        f"ZIP: {root / OUTPUT}",
        f"Méret: {size / 1_000_000:.3f} MB ({size:,} bájt)",
        f"PNG: {categories['images']}",
        f"Generációs adatfájl: {categories['generation_data']}",
        f"SQLite-forrás adat a csomagban: {db_entries}, ebből teljes pillanatkép: {indexed['sqlite_backup']}",
        f"Exportált forrásrekord: {totals['exported_records']:,}; kihagyott: {totals['omitted_records']:,}",
        f"Generációk: {stage_labels}",
        f"TASK-02.7.5 állapot: {study.get('status', 'UNKNOWN')}",
    ]


def write_report(path, root, manifest, size, observations, final_process):
    analysis = manifest["generation_analysis"]
    study = analysis.get("task_02_7_5", {})
    source_check = manifest["source_verification"]
    process_status, process_detail = process_check(observations, final_process, study)
    blocked = [row for row in manifest["files"] if row["export_status"] == "BLOCKED"]
    gaps = analysis.get("missing", [])
    analysis_errors = analysis.get("errors", [])
    missing_reports = []
    for task in ("3", "4", "5"):
        if not any((match := TASK.search(row["original_path"])) and match.group(1) == task
                   and Path(row["original_path"]).suffix.lower() == ".md"
                   and row["export_status"] == "EXPORTED" for row in manifest["files"]):
            missing_reports.append(f"TASK-02.7.{task} önálló Markdown-jelentés nem került a csomagba.")
    affected = [row for row in manifest["files"] if row["source_verification"] != "UNCHANGED"]
    backup_notes = Counter(
        row["source_sha256_matches_archive"][member["path"]]
        for member in manifest["archive_members"] if member["representation"] == "sqlite_backup"
        for row in manifest["files"] if member["path"] in row["source_sha256_matches_archive"]
    )
    summary_lines = result_lines(root, manifest, size)
    lines = ["# TASK-02.7 adatexport", "", f"UTC ellenőrzési idő: {final_process['at_utc']}", "",
             *[f"- {line}" for line in summary_lines], "", "## PASS", "",
             "- A ZIP olvasható. Az összes fájl CRC-je, mérete és SHA-256 értéke egyezik a manifesttel.",
             "- A változatlan bájtokkal exportált fájlok SHA-256 értéke egyezik a forrásból olvasott értékkel.",
             "- Az adatfájlok formátumát és a pillanatképek SQLite-integritását a csomagolás előtt ellenőriztem.",
             f"- A ZIP megfelel a {manifest['max_zip_bytes']:,} bájtos méretkorlátnak.",
             f"- {source_check['counts'].get('UNCHANGED', 0)} forrás mérete, időbélyege és SHA-256 értéke egyezik az export előtti és utáni olvasáskor.",
             f"- {backup_notes[True]} SQLite-pillanatkép bájtszinten egyezik a forrással, {backup_notes[False]} eltérő fájlképet adott vissza a Backup API. Mindegyik pillanatkép átment az SQLite integritásellenőrzésén."]
    if process_status == "PASS":
        lines.append(f"- {process_detail}")
    positions = study.get("positions", {})
    if positions:
        lines.extend(["", "### Fejpozíciók", "", "| Pozíció | Exportált állapot |",
                      "|---|---|"])
        for name, value in positions.items():
            status = value.get("status", "UNKNOWN") if isinstance(value, dict) else value
            lines.append(f"| {name} | {status} |")
    for run in study.get("runs", []):
        center = run.get("center_recheck", {})
        if not run.get("archived") and not isinstance(center.get("rechecked_nodes"), int):
            continue
        label = "Archivált futás" if run.get("archived") else "Aktuális futás"
        lines.extend(["", f"### {label}", "",
                      f"- Állapot: {run['status']}.",
                      f"- Középső pozíció: {center.get('head_xy_mm', 'NOT_AVAILABLE')} mm.",
                      f"- Vizsgált Z-tartomány: {center.get('z_range_mm', 'NOT_AVAILABLE')} mm.",
                      f"- Újraellenőrzött korábbi ütközési pontok: {center.get('rechecked_nodes', 'NOT_AVAILABLE')}.",
                      f"- Újonnan szabaddá vált pontok: {center.get('newly_free_nodes', 'NOT_AVAILABLE')}."])
        for name, position in run.get("positions", {}).items():
            boundary_checks = position.get("checks", {}).get("verified_boundaries")
            if isinstance(boundary_checks, str) and "/" in boundary_checks:
                accepted, total = boundary_checks.split("/", 1)
                if accepted != total:
                    lines.append(f"- {name} pozíció határellenőrzése: {boundary_checks} sikeres.")
    lines.extend(["", "## FAIL", ""])
    if analysis_errors:
        lines.extend(f"- {error}" for error in analysis_errors)
    else:
        lines.append("- Nincs azonosított exporthiba.")
    lines.extend(["", "## BLOCKED", ""])
    notes = [*manifest["source_scan_errors"], *source_check["scan_errors"], *missing_reports, *gaps]
    if process_status == "BLOCKED":
        notes.append(process_detail)
    for row in blocked:
        notes.append(f"`{row['original_path']}` – {'; '.join(row['disposition_notes'])}")
    for row in affected:
        notes.append(f"`{row['original_path']}` – {row['source_verification']}")
    for name in source_check["new_paths_since_discovery"]:
        notes.append(f"`{name}` az első felkutatás után jelent meg.")
    if not notes:
        notes.append("Az export ellenőrzéseihez minden szükséges forrás elérhető volt.")
    lines.extend(f"- {note}" for note in notes)
    omissions = manifest["omitted_members"]
    large = [row for row in manifest["files"] if row.get("full_snapshot_omission")]
    lines.extend(["", "## Kihagyások és rekordszámok", "",
                  f"- Méretkorlát miatt kihagyott ZIP-bejegyzés: {len(omissions)}.",
                  f"- Teljes adatbázisfájl helyett sémából, statisztikából és rétegzett mintából ábrázolt SQLite-forrás: {len(large)}.",
                  "- A rekordszámok forrásonként értendők. Különböző fájlok ugyanazt a fizikai mintát is tartalmazhatják.",
                  "- A kihagyások, a forrásutak, a hash-ek és a futás állapotjelzői a MANIFEST.json fájlban szerepelnek."])
    lines.extend(f"- `{row['original_path']}` – {row['full_snapshot_omission']}, kihagyott rekord: {row['omitted_records']}."
                 for row in large)
    lines.extend(f"- `{item['path']}` – {item['reason']}." for item in omissions)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export(root, cap, run_logs):
    with tempfile.TemporaryDirectory(prefix=".task_02_7_export-", dir=root) as tmp:
        work = Path(tmp)
        before = observe_producer(root)
        extra_logs = {*run_logs, *(log for entry in before["processes"] for log in entry["run_logs"])}
        found, scan_errors = discover_sources(root, sorted(extra_logs))
        entries, stamps, staged, databases, outputs = stage_sources(found, work)
        after = observe_producer(root)
        observations = {"before": before["processes"], "after": after["processes"],
                        "before_at_utc": before["at_utc"], "after_at_utc": after["at_utc"],
                        "available": before["available"] and after["available"],
                        "errors": before["errors"] + after["errors"]}
        extra_outputs, generation_info = build_generation_exports(root, staged, databases, observations, work / "analysis")
        for item in extra_outputs:
            outputs.append(candidate(item["category"], item["name"], item["path"], item.get("priority", 2),
                                     item.get("sources", ()), records=item.get("records")))
        outputs.append(make_profile_metadata(work, staged, entries))
        check_generated(outputs)
        source_checks = check_sources(found, entries, stamps, root, sorted(extra_logs))
        archive, manifest = package(work, root, entries, outputs, cap, scan_errors,
                                    source_checks, observations, generation_info)
        size = verify_archive(archive, manifest, cap)
        final_source_checks = check_sources(found, entries, stamps, root, sorted(extra_logs))
        final = observe_producer(root)
        staged_report = work / REPORT
        # Report the later observation while leaving the ZIP manifest bound to its capture.
        final_report_data = {**manifest, "source_verification": final_source_checks, "files": [
            {**row, **entries[row["original_path"]]} for row in manifest["files"]
        ]}
        write_report(staged_report, root, final_report_data, size, observations, final)
        os.replace(archive, root / OUTPUT)
        os.replace(staged_report, root / REPORT)
        for line in result_lines(root, manifest, size):
            print(line)
        print(f"Jelentés: {root / REPORT}")
        for row in manifest["files"]:
            if row["export_status"] == "BLOCKED":
                print(f"BLOCKED {row['original_path']}: {', '.join(row['disposition_notes'])}")
        for key in ("errors", "missing"):
            for detail in generation_info.get(key, []):
                print(f"{key}: {detail}")
        print(f"Méretkeret miatt kihagyott ZIP-bejegyzés: {len(manifest['omitted_members'])}")
        process_status, detail = process_check(observations, final, generation_info.get("task_02_7_5", {}))
        print(f"{process_status} folyamatellenőrzés: {detail}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--run-log", type=Path, action="append", default=[],
                        help="Include a verified run log (also after the producer exits). Repeatable.")
    parser.add_argument("--max-bytes", type=int, default=MAX_ZIP_BYTES,
                        help=f"ZIP byte limit, at most {MAX_ZIP_BYTES}")
    args = parser.parse_args()
    if not 65_536 <= args.max_bytes <= MAX_ZIP_BYTES:
        parser.error(f"--max-bytes must be between 65,536 and {MAX_ZIP_BYTES:,}")
    root = args.root.resolve()
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            export(root, args.max_bytes, [str(path) for path in args.run_log])
        finally:
            os.close(fd)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    return 0


_SQLITE_BUSY = getattr(sqlite3, "SQLITE_BUSY", 5)
_SQLITE_LOCKED = getattr(sqlite3, "SQLITE_LOCKED", 6)
_SQLITE_COORDINATES = ("ia", "it", "iz")
_SQLITE_STRATA = (
    "position", "name", "generation", "status", "reference_state", "state",
    "code", "inferred_code", "search_state", "axis", "code_lo", "code_hi",
    "primary_pair", "reference_limited_by", "limited_by",
)
_SQLITE_MEASUREMENTS = (
    "azimuth", "azimuth_deg", "tilt", "tilt_deg", "z", "plate_z_mm",
    "z1", "z2", "z3", "head_x", "head_y", "beam_y",
    "min_margin", "d_head", "d_beam", "d_other",
    "lo", "hi", "free_tilt_deg", "free_tilt_exact_deg", "gain_deg",
    "gain_exact_deg", "head_first_violation_deg", "beam_first_violation_deg",
    "actuator_limit_first_deg",
)


def sqlite_readonly(path):
    """Return a connection that cannot write SQLite database pages."""
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.15)
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.row_factory = sqlite3.Row
        return connection
    except BaseException:
        connection.close()
        raise


def _sqlite_file_signature(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _sqlite_optional_signature(path):
    try:
        return _sqlite_file_signature(path)
    except FileNotFoundError:
        return None


def _sqlite_stream_digest(path, deadline, destination=None):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            if time.monotonic() >= deadline:
                raise TimeoutError("SQLite WAL staging exceeded its time limit")
            digest.update(chunk)
            if destination is not None:
                destination.write(chunk)
    return digest.hexdigest()


def _sqlite_stage_wal(path, stage_dir, deadline):
    """Copy stable DB/WAL bytes for SQLite recovery against a private SHM."""
    source_wal = path.with_name(path.name + "-wal")
    sources = (path, source_wal)
    initial = [_sqlite_optional_signature(source) for source in sources]
    staged = stage_dir / path.name
    digests = []
    for source, signature in zip(sources, initial):
        if signature is None:
            digests.append(None)
            continue
        with (stage_dir / source.name).open("xb") as destination:
            digests.append(_sqlite_stream_digest(source, deadline, destination))
    if (
        [_sqlite_optional_signature(source) for source in sources] != initial
        or [
            _sqlite_stream_digest(source, deadline) if signature is not None else None
            for source, signature in zip(sources, initial)
        ] != digests
        or [_sqlite_optional_signature(source) for source in sources] != initial
    ):
        raise sqlite3.OperationalError("source SQLite DB/WAL changed while staging; skipped")
    return staged


def _sqlite_backup(source_path, snapshot_path, deadline):
    locked_since = None

    def observe(status, remaining, total):
        nonlocal locked_since
        now = time.monotonic()
        if now >= deadline:
            raise TimeoutError("SQLite online backup exceeded its time limit")
        if status in (_SQLITE_BUSY, _SQLITE_LOCKED):
            if locked_since is None:
                locked_since = now
            if now - locked_since > 0.35:
                raise sqlite3.OperationalError("source SQLite database is busy or locked")
        else:
            locked_since = None

    with closing(sqlite_readonly(source_path)) as source:
        source_mode = source.execute("PRAGMA journal_mode").fetchone()[0]
        with closing(sqlite3.connect(str(snapshot_path), timeout=0.15)) as destination:
            source.backup(destination, pages=128, progress=observe, sleep=0.025)
    # Reopen so SQLite reads the copied page-one journal flags before switching modes.
    # A retained snapshot must open as a standalone file.
    with closing(sqlite3.connect(str(snapshot_path), timeout=0.15)) as destination:
        restored_mode = destination.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if restored_mode != "delete":
            raise sqlite3.DatabaseError("could not normalize the SQLite snapshot journal mode")
    # SQLite on some platforms leaves a private, unused SHM file behind.
    snapshot_path.with_name(snapshot_path.name + "-shm").unlink(missing_ok=True)
    return source_mode


def _sqlite_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def _sqlite_json_value(value):
    if isinstance(value, bytes):
        return {"encoding": "hex", "value": value.hex()}
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _sqlite_decoded_json(value):
    if isinstance(value, str):
        try:
            # Retain nonstandard constants as strings so exports remain valid JSON.
            return json.loads(value, parse_constant=str)
        except (ValueError, RecursionError):
            pass
    return _sqlite_json_value(value)


def _sqlite_rows(cursor):
    return [
        {key: _sqlite_json_value(row[key]) for key in row.keys()}
        for row in cursor
    ]


def _sqlite_table_data(connection, name, schema, samples_per_stratum):
    columns = [column["name"] for column in schema[name]]
    table = _sqlite_identifier(name)
    from_sql = f"FROM {table} AS data"
    derived_generation = (
        name == "pair_samples" and "generation" not in columns
        and all(column in columns for column in _SQLITE_COORDINATES)
        and all(
            column in {entry["name"] for entry in schema.get("samples", ())}
            for column in (*_SQLITE_COORDINATES, "generation")
        )
    )
    expressions = {column: "data." + _sqlite_identifier(column) for column in columns}
    if derived_generation:
        from_sql += " LEFT JOIN samples AS sampled USING (ia, it, iz)"
        expressions["generation"] = "sampled.generation"

    strata_names = [column for column in _SQLITE_STRATA if column in expressions]
    measurements = [column for column in _SQLITE_MEASUREMENTS if column in expressions]
    strata_sql = ", ".join(expressions[column] for column in strata_names)
    projection = ", ".join(
        f"{expression} AS {_sqlite_identifier(column)}"
        for column, expression in expressions.items()
    )
    stat_fields = ["COUNT(*)"]
    for column in measurements:
        expression = expressions[column]
        stat_fields.extend((f"MIN({expression})", f"MAX({expression})", f"COUNT({expression})"))
    groups = f" GROUP BY {strata_sql} ORDER BY {strata_sql}" if strata_sql else ""
    strata = []
    row_count = 0
    statistics = {
        column: {"min": None, "max": None, "non_null_count": 0}
        for column in measurements
    }
    counts = f"{strata_sql}, " if strata_sql else ""
    counts += ", ".join(stat_fields)
    for row in connection.execute(f"SELECT {counts} {from_sql}{groups}"):
        strata_entry = {
            column: _sqlite_json_value(row[index]) for index, column in enumerate(strata_names)
        }
        offset = len(strata_names)
        strata_entry["row_count"] = row[offset]
        row_count += row[offset]
        offset += 1
        if measurements:
            strata_statistics = {}
            for column in measurements:
                low, high, non_null = row[offset:offset + 3]
                offset += 3
                strata_statistics[column] = {
                    "min": _sqlite_json_value(low), "max": _sqlite_json_value(high),
                    "non_null_count": non_null,
                }
                totals = statistics[column]
                if isinstance(low, (int, float)) and (totals["min"] is None or low < totals["min"]):
                    totals["min"] = low
                if isinstance(high, (int, float)) and (totals["max"] is None or high > totals["max"]):
                    totals["max"] = high
                totals["non_null_count"] += non_null
            strata_entry["statistics"] = strata_statistics
        strata.append(strata_entry)

    primary_key = sorted(
        (column for column in schema[name] if column["pk"]),
        key=lambda column: column["pk"],
    )
    # Within each stratum use primary-key order, or all columns for tables
    # without a declared key. Identical ties are equivalent sample rows.
    tie_break = [expressions[column["name"]] for column in primary_key]
    tie_break.extend(expressions[column] for column in columns if column not in {
        key["name"] for key in primary_key
    })
    sample_columns = ", ".join(_sqlite_identifier(column) for column in expressions)
    order_sql = ", ".join(tie_break)
    partition = f"PARTITION BY {strata_sql}" if strata_sql else ""
    outer_order = ", ".join(_sqlite_identifier(column) for column in strata_names)
    if outer_order:
        outer_order += ", "
    row_alias = "_export_row_number"
    size_alias = "_export_group_size"
    while row_alias in expressions:
        row_alias += "_"
    while size_alias in expressions:
        size_alias += "_"
    samples = _sqlite_rows(connection.execute(f"""
        WITH ranked AS (
            SELECT {projection},
                   ROW_NUMBER() OVER ({partition} ORDER BY {order_sql}) AS {row_alias},
                   COUNT(*) OVER ({partition}) AS {size_alias}
            {from_sql}
        )
        SELECT {sample_columns} FROM ranked
        WHERE {size_alias} <= :limit
           OR (({row_alias} - 1) * :limit % {size_alias}) < :limit
        ORDER BY {outer_order}{row_alias}
    """, {"limit": samples_per_stratum}))
    for totals in statistics.values():
        totals["min"] = _sqlite_json_value(totals["min"])
        totals["max"] = _sqlite_json_value(totals["max"])
    return {
        "columns": list(expressions),
        "row_count": row_count,
        "strata_fields": strata_names,
        "strata": strata,
        "samples": samples,
        "statistics": statistics,
    }


def _sqlite_snapshot_contents(path, analysis_timeout, samples_per_stratum):
    deadline = time.monotonic() + analysis_timeout
    with closing(sqlite_readonly(path)) as connection:
        connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 10_000)
        integrity = [row[0] for row in connection.execute("PRAGMA quick_check")]
        if integrity != ["ok"]:
            raise sqlite3.DatabaseError(f"SQLite snapshot quick_check failed: {integrity[:5]}")
        objects = _sqlite_rows(connection.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ))
        table_schema = {
            obj["name"]: _sqlite_rows(connection.execute(
                f"PRAGMA table_info({_sqlite_identifier(obj['name'])})"
            ))
            for obj in objects if obj["type"] == "table"
        }
        metadata = {"meta": {}, "progress": {}, "positions": []}
        for table, key in (("meta", "key"), ("progress", "step")):
            if {key, "value"} <= {column["name"] for column in table_schema.get(table, ())}:
                metadata[table] = {
                    row[0]: _sqlite_decoded_json(row[1])
                    for row in connection.execute(f"SELECT {key}, value FROM {table} ORDER BY {key}")
                }
        if "name" in {column["name"] for column in table_schema.get("positions", ())}:
            metadata["positions"] = _sqlite_rows(connection.execute(
                "SELECT * FROM positions ORDER BY name"
            ))
            for position in metadata["positions"]:
                if "summary" in position:
                    position["summary"] = _sqlite_decoded_json(position["summary"])

        tables = {
            name: _sqlite_table_data(connection, name, table_schema, samples_per_stratum)
            for name in table_schema
        }
    return {
        "schema": {"objects": objects, "tables": table_schema, "quick_check": "ok"},
        "metadata": metadata,
        "tables": tables,
        "row_count": sum(table["row_count"] for table in tables.values()),
        "sample_count": sum(len(table["samples"]) for table in tables.values()),
    }


def inspect_export_database(path, snapshot_path, *, full_snapshot_limit=20_000_000,
                            samples_per_stratum=200, backup_timeout=20, analysis_timeout=45):
    """Back up an original through SQLite, then inspect only the private copy."""
    if path.resolve() == snapshot_path.resolve() or snapshot_path.exists():
        raise ValueError("SQLite snapshot needs a new destination outside the source")
    if samples_per_stratum < 1:
        raise ValueError("samples_per_stratum must be positive")

    with path.open("rb") as input_file:
        header = input_file.read(20)
    if len(header) < 20 or header[:16] != b"SQLite format 3\0":
        raise sqlite3.DatabaseError("file does not have a readable SQLite header")
    wal_mode = 2 in header[18:20]
    source_wal = path.with_name(path.name + "-wal")
    wal_stat = _sqlite_optional_signature(source_wal)
    # WAL files must be opened only from staging, including an empty WAL
    # that SQLite might create if an original were opened in WAL mode.
    stage_wal = wal_mode or wal_stat is not None
    source_size = path.stat().st_size
    minimum_space = source_size
    if stage_wal:
        minimum_space += source_size + 2 * (wal_stat[2] if wal_stat else 0)
    if minimum_space > shutil.disk_usage(snapshot_path.parent).free:
        raise OSError("insufficient temporary space for a consistent SQLite snapshot")
    deadline = time.monotonic() + backup_timeout

    retain_snapshot = False
    try:
        if stage_wal:
            with tempfile.TemporaryDirectory(prefix="sqlite-wal-", dir=snapshot_path.parent) as temp:
                staged_path = _sqlite_stage_wal(path, Path(temp), deadline)
                source_mode = _sqlite_backup(staged_path, snapshot_path, deadline)
        else:
            source_mode = _sqlite_backup(path, snapshot_path, deadline)
        result = _sqlite_snapshot_contents(snapshot_path, analysis_timeout, samples_per_stratum)
        snapshot_size = snapshot_path.stat().st_size
        retain_snapshot = snapshot_size <= full_snapshot_limit
        result["schema"].update({
            "journal_mode": source_mode,
            "read_strategy": "stable_wal_staging_then_backup" if stage_wal else "read_only_backup",
            "source_size_bytes": source_size,
            "snapshot_size_bytes": snapshot_size,
            "samples_per_stratum": samples_per_stratum,
            "sample_method": "deterministic evenly spaced primary-key ordered rows per stratum",
        })
        result["snapshot"] = retain_snapshot
        return result
    finally:
        if not retain_snapshot:
            snapshot_path.unlink(missing_ok=True)
            for suffix in ("-shm", "-wal", "-journal"):
                snapshot_path.with_name(snapshot_path.name + suffix).unlink(missing_ok=True)


GENERATION_NAMES = ("G0", "G1", "G2", "G3")
UNAVAILABLE = "NOT_AVAILABLE"
UNKNOWN = "UNKNOWN"
SEARCH_CODES = {
    0: "VALID", 1: "COLLISION:CLEARANCE", 2: "COLLISION:INTERSECTION",
    3: "OUT_OF_LIMITS", 4: UNKNOWN,
}
HP_COLLISION_CLASSES = {"HEAD_TO_BED", "BEAM_TO_BED", "MIXED", "OTHER_PAIR"}
HP_DEFAULT_POSITIONS = ("C", "SW", "SE", "NW", "NE", "N")

GENERATION_COLUMNS = (
    "study", "run", "position", "search_config_id", "generation", "status",
    "head_x_mm", "head_y_mm", "plate_z_min_mm", "plate_z_max_mm",
    "tilt_min_deg", "tilt_max_deg", "azimuth_start_deg", "azimuth_step_deg",
    "azimuth_count", "examined_samples", "skipped_samples", "unknown_samples",
    "remaining_samples", "reachable_samples", "unreachable_samples",
    "collision_samples", "mixed_cells", "boundary_records", "source",
)
POINT_COLUMNS = (
    "study", "run", "position", "search_config_id", "generation", "record_kind",
    "head_x_mm", "head_y_mm", "plate_z_mm", "tilt_deg", "azimuth_deg",
    "z1_mm", "z2_mm", "z3_mm", "kinematic_reachability", "collision_status",
    "collision_detail", "machine_part", "obstacle_id", "min_obstacle_distance_mm",
    "distance_to_clearance_margin_mm", "head_distance_mm", "beam_distance_mm",
    "other_distance_mm", "reference_state", "axis", "boundary_lo", "boundary_hi",
    "state_lo", "state_hi", "lattice_ia", "lattice_it", "lattice_iz", "source",
)


def generation_status_label(value):
    if isinstance(value, str):
        return value
    return SEARCH_CODES.get(value, UNKNOWN) if isinstance(value, int) else UNKNOWN


def generation_present(value):
    return UNAVAILABLE if value is None else value


def generation_study(source):
    for component in Path(source).parts:
        match = re.fullmatch(r"task[-_. ]*0?2[-_. ]*0?7[-_. ]*0?([1-5])(?:[-_. ]*run[0-9]+)?",
                             Path(component).stem, re.IGNORECASE)
        if match:
            return f"TASK-02.7.{match.group(1)}"
    return UNKNOWN


def generation_site(source):
    parts = Path(source).parts
    return parts[-2] if len(parts) > 2 and parts[-3].lower() == "positions" else UNAVAILABLE


def generation_table(database, name):
    return database.get("tables", {}).get(name, {})


def generation_row_count(table):
    return table.get("row_count", UNAVAILABLE)


def generation_sql_counts(database):
    counts = {name: {} for name in GENERATION_NAMES}
    for row in generation_table(database, "samples").get("strata", []):
        name = f"G{row.get('generation')}"
        if name in counts:
            label = generation_status_label(row.get("code", row.get("state")))
            counts[name][label] = counts[name].get(label, 0) + row["row_count"]
    mixed = generation_row_count(generation_table(database, "cells"))
    boundaries = generation_row_count(generation_table(database, "transitions"))
    if mixed != UNAVAILABLE:
        counts["G1"]["mixed_cells"] = mixed
    if boundaries != UNAVAILABLE:
        counts["G3"]["transitions"] = boundaries
    return counts


def generation_json_counts(document):
    source_counts = document.get("generations", {})
    return {
        "G0": source_counts.get("G0", {}),
        "G1": {"mixed_cells": source_counts.get("G1_mixed_cells", UNAVAILABLE)},
        "G2": source_counts.get("G2", {}),
        "G3": {"transitions": source_counts.get("G3_transitions", UNAVAILABLE)},
    }


def generation_range_fields(lattice, settings, document, xy):
    z_range = document.get("z_range_mm") or settings.get("z_range") or [None, None]
    z0 = lattice.get("z0", z_range[0])
    t0 = lattice.get("t0")
    return {
        "head_x_mm": generation_present(xy[0]),
        "head_y_mm": generation_present(xy[1]),
        "plate_z_min_mm": generation_present(z0),
        "plate_z_max_mm": (z0 + (lattice["nz"] - 1) * lattice["dz"]
                           if z0 is not None and {"nz", "dz"} <= lattice.keys()
                           else generation_present(z_range[-1])),
        "tilt_min_deg": generation_present(t0),
        "tilt_max_deg": (t0 + (lattice["nt"] - 1) * lattice["dt"]
                         if t0 is not None and {"nt", "dt"} <= lattice.keys()
                         else UNAVAILABLE),
        "azimuth_start_deg": generation_present(lattice.get("a0")),
        "azimuth_step_deg": generation_present(lattice.get("da")),
        "azimuth_count": generation_present(lattice.get("na")),
    }


def generation_search_rows(source, database, document=None, comparison=None):
    document = document or {}
    metadata = database.get("metadata", {})
    meta = metadata.get("meta", {})
    progress = metadata.get("progress", {})
    lattice = meta.get("lattice", document.get("lattice", {}))
    settings = meta.get("settings", document.get("settings", {}))
    position = generation_site(source)
    xy = meta.get("head_position", {}).get("head_xy_mm", [None, None])
    run_id = meta.get("search_config_id", document.get("search_config_id", UNAVAILABLE))
    domain = generation_range_fields(lattice, settings, document, xy)
    table = generation_table(database, "samples")
    table_has_generation = "generation" in table.get("columns", []) or any(
        "generation" in row for row in table.get("strata", [])
    )
    counts = generation_sql_counts(database) if database else generation_json_counts(document)
    for name in GENERATION_NAMES:
        stage_counts = counts[name]
        status = UNKNOWN
        if name in progress or (not database and document.get("status") == "complete"):
            status = "COMPLETE"
        elif any(isinstance(value, int) and value > 0 for value in stage_counts.values()):
            status = "PARTIAL"
        elif database and any(stage in progress for stage in GENERATION_NAMES):
            status = "NO_COMPLETION_MARKER"
        metrics = {}
        if name in {"G0", "G2"} and (table_has_generation or stage_counts):
            unknown = sum(value for key, value in stage_counts.items() if key.startswith("UNKNOWN"))
            out_of_limits = stage_counts.get("OUT_OF_LIMITS", 0)
            collisions = sum(value for key, value in stage_counts.items() if key.startswith("COLLISION"))
            examined = sum(stage_counts.values())
            metrics.update(examined_samples=examined, unknown_samples=unknown,
                           reachable_samples=stage_counts.get("VALID", 0) + collisions,
                           unreachable_samples=out_of_limits, collision_samples=collisions)
            if name == "G0" and {"na", "nt", "nz", "ratio"} <= lattice.keys():
                expected = 1
                for axis, ratio in zip(("na", "nt", "nz"), lattice["ratio"]):
                    expected *= len(range(0, lattice[axis], ratio))
                if expected >= examined:
                    metrics.update(skipped_samples=0, remaining_samples=expected - examined)
            if name == "G2" and status == "COMPLETE":
                coverage = document.get("coverage", (comparison or {}).get("search_info", {}))
                if (isinstance(coverage.get("inferred_nodes"), int)
                        and isinstance(coverage.get("evaluated_nodes"), int)
                        and coverage["evaluated_nodes"] == examined + sum(counts["G0"].values())):
                    metrics["skipped_samples"] = coverage["inferred_nodes"]
                metrics["remaining_samples"] = 0
        elif name == "G1":
            metrics["mixed_cells"] = stage_counts.get("mixed_cells", UNAVAILABLE)
        elif name == "G3":
            metrics["boundary_records"] = stage_counts.get("transitions", UNAVAILABLE)
        yield {
            "study": document.get("study", generation_study(source)), "run": str(Path(source).parent),
            "position": position, "search_config_id": run_id, "generation": name,
            "status": status, "source": source, **domain, **metrics,
        }


def generation_pose_state(value):
    state = generation_status_label(value)
    if state == "OUT_OF_LIMITS":
        return "UNREACHABLE", UNAVAILABLE
    if state in ("VALID", "FREE", "DIRECT_VALID", "INFERRED_VALID"):
        return "REACHABLE", "NO_COLLISION_IN_CHECKED_GEOMETRY"
    if state.startswith("COLLISION") or state in HP_COLLISION_CLASSES:
        return "REACHABLE", "COLLISION"
    if state in ("CONTACT_COLLISION", "CLEARANCE_LIMIT"):
        return "REACHABLE", "COLLISION"
    return UNKNOWN, UNKNOWN


def generation_sample_base(source, position, meta, summary):
    point = meta.get("head_position", summary)
    xy = point.get("head_xy_mm", [summary.get("head_x"), summary.get("head_y")])
    return {
        "study": generation_study(source), "run": str(Path(source).parent), "position": position,
        "search_config_id": generation_present(meta.get("search_config_id",
                                                       summary.get("search_config_id"))),
        "head_x_mm": generation_present(xy[0]), "head_y_mm": generation_present(xy[1]),
        "source": source,
    }


def generation_lattice_position(lattice, indices):
    if any(index is None for index in indices):
        return {}
    origins = ("a0", "t0", "z0")
    steps = ("da", "dt", "dz")
    if not (set(origins + steps) <= lattice.keys()):
        return {}
    a, t, z = (lattice[origin] + index * lattice[step]
               for origin, index, step in zip(origins, indices, steps))
    return {"azimuth_deg": a % 360.0, "tilt_deg": t, "plate_z_mm": z}


def generation_distance_fields(row):
    distances = (row.get("d_head"), row.get("d_beam"), row.get("d_other"))
    values = [value for value in distances if isinstance(value, (int, float)) and math.isfinite(value)]
    return dict(zip(("head_distance_mm", "beam_distance_mm", "other_distance_mm"), distances),
                min_obstacle_distance_mm=min(values) if values else UNAVAILABLE)


def generation_point_rows(databases, head_sites):
    for source, database in sorted(databases.items()):
        metadata = database.get("metadata", {})
        meta = metadata.get("meta", {})
        lattice = meta.get("lattice", {})
        position = generation_site(source)
        base = generation_sample_base(source, position, meta, {})
        by_position = {row["name"]: row for row in metadata.get("positions", [])}
        samples = generation_table(database, "samples").get("samples", [])
        pairs = {
            (row.get("ia"), row.get("it"), row.get("iz")): row
            for row in generation_table(database, "pair_samples").get("samples", [])
        }
        for row in samples:
            indices = row.get("ia"), row.get("it"), row.get("iz")
            reach, collision = generation_pose_state(row.get("code"))
            part = row.get("cause") if collision == "COLLISION" else None
            yield {
                **base, "record_kind": "EVALUATED_SEARCH_SAMPLE",
                "generation": f"G{row['generation']}" if row.get("generation") is not None else UNAVAILABLE,
                "plate_z_mm": row.get("z"), "tilt_deg": row.get("tilt"), "azimuth_deg": row.get("azimuth"),
                "z1_mm": row.get("z1"), "z2_mm": row.get("z2"), "z3_mm": row.get("z3"),
                "kinematic_reachability": reach, "collision_status": collision,
                "collision_detail": generation_status_label(row.get("code")),
                "machine_part": part, "obstacle_id": part,
                "distance_to_clearance_margin_mm": row.get("min_margin"),
                "lattice_ia": indices[0], "lattice_it": indices[1], "lattice_iz": indices[2],
                **generation_distance_fields(pairs.get(indices, {})),
            }
        for row in generation_table(database, "transitions").get("samples", []):
            indices = row.get("ia"), row.get("it"), row.get("iz")
            coordinates = generation_lattice_position(lattice, indices)
            if row.get("axis") == "tilt":
                coordinates.pop("tilt_deg", None)
            elif row.get("axis") == "z":
                coordinates.pop("plate_z_mm", None)
            yield {
                **base, **coordinates, "record_kind": "BOUNDARY_INTERVAL",
                "generation": f"G{row['generation']}" if row.get("generation") is not None else UNAVAILABLE,
                "axis": row.get("axis"), "boundary_lo": row.get("lo"), "boundary_hi": row.get("hi"),
                "state_lo": generation_status_label(row.get("code_lo")),
                "state_hi": generation_status_label(row.get("code_hi")),
                "lattice_ia": indices[0], "lattice_it": indices[1], "lattice_iz": indices[2],
            }
        for row in generation_table(database, "node_states").get("samples", []):
            indices = row.get("ia"), row.get("it"), row.get("iz")
            position = row.get("position")
            result = by_position.get(position, {})
            sites = head_sites.get(str(Path(source).parent), {})
            site = sites.get(position, {})
            site_lattice = site.get("lattice", {}) if site.get("search_config_id") == result.get("search_config_id") else {}
            reach, collision = generation_pose_state(row.get("state"))
            yield {
                **generation_sample_base(source, position, {}, result),
                **generation_lattice_position(site_lattice, indices),
                "record_kind": "REFERENCE_COLLISION_RECHECK",
                "kinematic_reachability": reach, "collision_status": collision,
                "collision_detail": row.get("state_detail"), "machine_part": row.get("primary_pair"),
                "reference_state": row.get("reference_state"),
                "lattice_ia": indices[0], "lattice_it": indices[1], "lattice_iz": indices[2],
                **generation_distance_fields(row),
            }


def generation_center_recheck(position, strata, reference, reference_source, database_source):
    xy = position.get("head_xy_mm")
    z_range = position.get("z_range_mm")
    direct_counts = {}
    for row in strata:
        if row.get("position") == "C" and row.get("reference_state") in HP_COLLISION_CLASSES:
            state = generation_present(row.get("state"))
            direct_counts[state] = direct_counts.get(state, 0) + row["row_count"]
    checks = position.get("checks", {})
    source_states = reference.get("states", {})
    prior_count = (sum(value for state, value in source_states.items() if state in HP_COLLISION_CLASSES)
                   if source_states else UNAVAILABLE)
    checked_total = UNAVAILABLE
    if {"direct_checked", "inferred_checked"} <= checks.keys():
        checked_total = checks.get("direct_checked", 0) + checks.get("inferred_checked", 0)
    rechecked = sum(direct_counts.values()) if direct_counts else (checked_total if not strata else 0)
    newly_free = direct_counts.get("FREE", 0) if direct_counts else position.get("newly_free_nodes", UNAVAILABLE)
    return {
        "label": "TASK-02.7.5 center and prior collision cohort",
        "head_xy_mm": xy if xy is not None else UNAVAILABLE,
        "z_range_mm": z_range if z_range is not None else UNAVAILABLE,
        "requested_target": {"head_xy_mm": [210.0, 210.0], "z_range_mm": [-23.0, 137.0],
                             "prior_collision_points": 43746},
        "matches_center_xy": (all(math.isclose(value, 210.0, abs_tol=1e-8) for value in xy)
                              if isinstance(xy, list) and len(xy) == 2
                              and all(isinstance(value, (int, float)) for value in xy) else UNKNOWN),
        "matches_z_range": (all(math.isclose(value, expected, abs_tol=1e-8)
                                for value, expected in zip(z_range, (-23.0, 137.0)))
                            if isinstance(z_range, list) and len(z_range) == 2
                            and all(isinstance(value, (int, float)) for value in z_range) else UNKNOWN),
        "prior_collision_target": prior_count,
        "rechecked_nodes": rechecked,
        "newly_free_nodes": newly_free,
        "counts_by_state": direct_counts if direct_counts else UNAVAILABLE,
        "matches_prior_cohort_count": (rechecked == prior_count
                                       if isinstance(rechecked, int) and isinstance(prior_count, int)
                                       else UNKNOWN),
        "node_counts_source": database_source if strata else position.get("source", UNAVAILABLE),
        "recheck_method": "Separate direct evaluation when absent from the saved prior-collision recheck table.",
        "coverage_split_meaning": "The direct/inferred split describes adaptive-search lattice coverage of the rechecked poses.",
        "prior_cohort_source": reference_source,
        "summary_search_classification_comparison": {
            key: checks[key] for key in ("direct_checked", "inferred_checked", "verified_boundaries",
                                         "monotonic_violations") if key in checks
        },
    }


def generation_archived_run(path):
    return any(re.fullmatch(r"task[-_. ]*0?2[-_. ]*0?7[-_. ]*0?5[-_. ]*run[0-9]+",
                            part, re.IGNORECASE) for part in Path(path).parts)


def generation_position_results(documents, databases, head_sites, processes, logs):
    results = []
    parents = set(head_sites)
    parents.update(str(Path(source).parent) for source in documents
                   if Path(source).name == "head_position_summary.json")
    result_db = {str(Path(source).parent): (source, database)
                 for source, database in databases.items()
                 if Path(source).name == "head_position.sqlite"}
    parents.update(result_db)
    for parent in sorted(parents):
        published_source = (Path(parent) / "head_position_summary.json").as_posix()
        published = documents.get(published_source, {})
        database_source, database = result_db.get(parent, (UNAVAILABLE, {}))
        metadata = database.get("metadata", {})
        meta = metadata.get("meta", {})
        identity = meta.get("identity", published.get("identity", {}))
        publications = {}
        for source, data in ((published_source, published), (database_source, meta.get("summary", {}))):
            if isinstance(data, dict) and data.get("positions"):
                publications[source] = {
                    site: value.get("status", UNKNOWN).upper() for site, value in data["positions"].items()
                }
        sites = head_sites.get(parent, {})
        positions = {}
        for site, value in published.get("positions", {}).items():
            positions[site] = dict(value, source=published_source)
        for row in metadata.get("positions", []):
            current_position = positions.get(row["name"], {})
            stored_summary = row.get("summary")
            if isinstance(stored_summary, str):
                stored_summary = json.loads(stored_summary)
            positions[row["name"]] = {
                **current_position, **row,
                "head_xy_mm": [row.get("head_x"), row.get("head_y")],
                **(stored_summary if isinstance(stored_summary, dict) else {}),
                "source": database_source,
            }
        for site, site_meta in sites.items():
            position = positions.get(site, {})
            current_config = site_meta.get("search_config_id")
            if position.get("search_config_id") != current_config and current_config is not None:
                domain = generation_range_fields(site_meta.get("lattice", {}), site_meta.get("settings", {}),
                                                 {}, site_meta.get("head_xy_mm", [None, None]))
                position = {
                    "head_xy_mm": site_meta.get("head_xy_mm", UNAVAILABLE),
                    "search_config_id": current_config,
                    "z_range_mm": [domain["plate_z_min_mm"], domain["plate_z_max_mm"]],
                    "source": site_meta["source"],
                }
            positions[site] = dict(position, search_progress=site_meta["phase_status"])
        for site in sorted(set(HP_DEFAULT_POSITIONS) | positions.keys()):
            position = positions.setdefault(site, {})
            if position.get("status") == "complete":
                position["status"] = "COMPLETE"
            elif any(status in ("COMPLETE", "PARTIAL") for status in position.get("search_progress", {}).values()):
                position["status"] = "SEARCH_DATA_PRESENT"
            else:
                position["status"] = UNKNOWN
            position.setdefault("head_xy_mm", UNAVAILABLE)
            position.setdefault("z_range_mm", UNAVAILABLE)
        reference_id = identity.get("reference_search_config_id")
        reference_source, reference = next(
            ((source, document) for source, document in sorted(documents.items())
             if Path(source).name == "simplified_summary.json" and reference_id is not None
             and document.get("identity", {}).get("source_search_config_id") == reference_id),
            (UNAVAILABLE, {}),
        )
        strides = generation_table(database, "node_states").get("strata", [])
        archived = generation_archived_run(parent)
        observed = not archived and bool(processes.get("before") or processes.get("after"))
        active = not archived and bool(processes.get("after"))
        logs_for_run = {
            source: value for source, value in logs.items()
            if (Path(source).name == "hp_all.log") == archived or len(parents) == 1
        }
        complete_all = any(
            all(positions[site]["status"] == "COMPLETE" and
                recorded.get(site) == "COMPLETE" for site in HP_DEFAULT_POSITIONS)
            for recorded in publications.values()
        )
        if active:
            status = "RUNNING_PROCESS_OBSERVED"
        elif complete_all:
            status = "COMPLETE_FOR_ALL_DEFAULT_POSITIONS"
        elif any(position["status"] == "COMPLETE" for position in positions.values()):
            status = "COMPLETED_POSITIONS_ONLY"
        elif observed and any(log.get("completion_marker") for log in logs_for_run.values()):
            status = "FINAL_LOG_MARKER_OBSERVED"
        else:
            status = UNKNOWN
        results.append({
            "run": parent, "archived": archived, "status": status,
            "default_positions": list(HP_DEFAULT_POSITIONS),
            "process_observed": observed, "process_observed_after": active,
            "positions": positions, "published_position_status": publications,
            "center_recheck": generation_center_recheck(positions["C"], strides, reference,
                                                        reference_source, database_source),
            "identity": identity, "log_evidence": logs_for_run,
        })
    return results


def generation_log_evidence(staged_sources, errors):
    evidence = {}
    for source, path in sorted(staged_sources.items()):
        if not re.fullmatch(r"(?:hp_all[0-9]*|head_position)\.log", Path(source).name):
            continue
        record = {"latest_relevant_lines": [], "completion_marker": False}
        try:
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    line = line.strip()
                    if line.startswith("Kész:"):
                        record["completion_marker"] = True
                    if re.match(r"(?:Fejpozíció |Kész:|\[\w+\] (?:közvetlen ellenőrzés:|kész:|megszakítva))", line):
                        record["latest_relevant_lines"].append(line)
                        if len(record["latest_relevant_lines"]) > 24:
                            record["latest_relevant_lines"].pop(0)
            evidence[source] = record
        except OSError as exc:
            errors.append(f"{source}: {exc}")
    return evidence


def generation_study_counts(documents):
    for source, document in sorted(documents.items()):
        name = Path(source).name
        if name == "coverage_summary.json":
            counts = document.get("counts", {})
            unknown = sum(value for label, value in counts.get("by_class", {}).items()
                          if label.startswith("UNKNOWN"))
            yield {
                "source": source, "study": "TASK-02.7.3", "record_kind": "G2_LATTICE_COVERAGE",
                "examined": counts.get("direct", UNAVAILABLE), "inferred": counts.get("inferred", UNAVAILABLE),
                "unexamined": counts.get("not_examined", UNAVAILABLE), "unknown": unknown,
                "breakdown": counts, "boundaries": document.get("boundaries", UNAVAILABLE),
                "boundary_adjacent_inferred": document.get("boundary_adjacent_inferred", UNAVAILABLE),
            }
        elif name == "densify_summary.json":
            yield {
                "source": source, "study": "TASK-02.7.3", "record_kind": "DENSIFICATION",
                "status": document.get("status", UNKNOWN), "cells": document.get("cells", UNAVAILABLE),
                "azimuth": document.get("azimuth", UNAVAILABLE),
            }
        elif name == "simplified_summary.json":
            yield {
                "source": source, "study": "TASK-02.7.4", "record_kind": "G2_LATTICE_COLLISION_MAP",
                "total_nodes": document.get("nodes", UNAVAILABLE), "by_state": document.get("states", UNAVAILABLE),
                "by_inspection": document.get("states_by_inspection", UNAVAILABLE),
                "collision_detail": document.get("collision_detail", UNAVAILABLE),
                "limits_by": document.get("limits_by", UNAVAILABLE),
                "beam_bound": document.get("beam_bound", UNAVAILABLE),
                "pair_pass_z_max_mm": document.get("pair_pass_z_max_mm", UNAVAILABLE),
                "consistency": document.get("consistency", UNAVAILABLE),
            }


def build_generation_exports(root, staged_sources, databases, process_observations, work):
    """Read staged results and snapshot-derived structures, exporting analysis tables."""
    errors = []
    documents = {}
    identities = []
    outputs = []
    head_sites = {}
    for source, path in sorted(staged_sources.items()):
        name = Path(source).name
        if not (name.endswith("summary.json") or name == "fiveaxis_machine_geometry_v1_2.json"):
            continue
        try:
            with path.open(encoding="utf-8") as stream:
                data = json.load(stream)
            if isinstance(data, dict):
                documents[source] = data
                record = {
                    key: data[key] for key in (
                        "identity", "search_config_id", "settings", "lattice", "qualification",
                        "notes", "coordinate_convention", "result_sha256", "beam_follows_head",
                    ) if key in data
                }
                if record:
                    identities.append(dict(record, source=source))
        except (OSError, ValueError) as exc:
            errors.append(f"{source}: {exc}")
    generation_rows = []
    sources_used = set()
    for source, database in sorted(databases.items()):
        meta = database.get("metadata", {}).get("meta", {})
        record = {
            key: meta[key] for key in ("identity", "search_config_id", "settings", "lattice", "head_position")
            if key in meta
        }
        if record:
            identities.append(dict(record, source=source))
        if not (generation_table(database, "samples") and generation_table(database, "progress")):
            continue
        sample_table = generation_table(database, "samples")
        if ("generation" not in sample_table.get("columns", []) and
                not any("generation" in row for row in sample_table.get("strata", [])) and
                "search_config_id" not in meta):
            continue
        sources_used.add(source)
        source_summary = str(Path(source).parent / "summary.json")
        document = documents.get(source_summary, {})
        if document and document.get("search_config_id") != meta.get("search_config_id"):
            document = {}
        position = generation_site(source)
        comparison = {}
        if position != UNAVAILABLE:
            parent = str(Path(source).parents[2])
            study_source = str(Path(parent) / "head_position_summary.json")
            comparison = documents.get(study_source, {}).get("positions", {}).get(position, {})
            if comparison.get("search_config_id") != meta.get("search_config_id"):
                comparison = {}
        rows = list(generation_search_rows(source, database, document, comparison))
        generation_rows.extend(rows)
        if position != UNAVAILABLE:
            head_sites.setdefault(parent, {})[position] = {
                **meta.get("head_position", {}), "search_config_id": meta.get("search_config_id"),
                "settings": meta.get("settings", {}), "lattice": meta.get("lattice", {}),
                "phase_status": {row["generation"]: row["status"] for row in rows}, "source": source,
            }
    for source, document in sorted(documents.items()):
        if "generations" in document and (Path(source).parent / "search.sqlite").as_posix() not in sources_used:
            generation_rows.extend(generation_search_rows(source, {}, document))
        if Path(source).name == "head_position_summary.json":
            parent = str(Path(source).parent)
            for position, data in document.get("positions", {}).items():
                if position in head_sites.get(parent, {}) or data.get("status") != "complete":
                    continue
                run = str(Path(parent) / "positions" / position)
                domain = generation_range_fields({}, {}, data, data.get("head_xy_mm", [None, None]))
                for name in GENERATION_NAMES:
                    generation_rows.append({
                        "study": "TASK-02.7.5", "run": run, "position": position,
                        "search_config_id": data.get("search_config_id", UNAVAILABLE),
                        "generation": name, "status": "COMPLETE", "source": source, **domain,
                    })

    logs = generation_log_evidence(staged_sources, errors)
    tasks = generation_position_results(documents, databases, head_sites, process_observations, logs)
    current_runs = [run for run in tasks if not run["archived"]]
    if len(current_runs) == 1 or len(tasks) == 1:
        current = current_runs[0] if current_runs else tasks[0]
        task = dict(current, runs=tasks,
                    historical_center_rechecks=[run["center_recheck"] for run in tasks if run is not current])
    else:
        task = {"status": "MULTIPLE_RUNS" if tasks else UNKNOWN, "runs": tasks,
                "process_observed": bool(process_observations.get("before") or process_observations.get("after")),
                "process_observed_after": bool(process_observations.get("after"))}
    by_generation = {}
    for name in GENERATION_NAMES:
        rows = [row for row in generation_rows if row["generation"] == name]
        focused = [row for row in rows if row["study"] == "TASK-02.7.5"]
        expected = {(run["run"], position) for run in (current_runs or tasks)
                    for position in HP_DEFAULT_POSITIONS}
        completed = {(str(Path(row["run"]).parents[1]), row["position"]) for row in focused
                     if row["status"] == "COMPLETE"}
        if expected and expected <= completed:
            status = "COMPLETE_FOR_ALL_DEFAULT_POSITIONS"
        elif focused:
            evidenced_phases = {row["status"] for row in focused
                                if (str(Path(row["run"]).parents[1]), row["position"]) in expected}
            status = "PARTIAL" if evidenced_phases & {"COMPLETE", "PARTIAL"} else UNKNOWN
        elif rows:
            status = "HISTORICAL_EVIDENCE_ONLY"
        else:
            status = UNKNOWN
        by_generation[name] = {"status": status, "by_run": {row["run"]: row["status"] for row in rows}}

    def write_json(category, name, data, sources, priority):
        path = work / category / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
        outputs.append({"category": category, "name": name, "path": path,
                        "sources": sorted(set(sources)), "priority": priority})

    def write_table(category, name, columns, rows, priority):
        path = work / category / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sources = set()
        count = 0
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({key: generation_present(row.get(key)) for key in columns})
                sources.add(row["source"])
                count += 1
        outputs.append({"category": category, "name": name, "path": path, "records": count,
                        "sources": sorted(sources), "priority": priority})

    identity_payload = {
        "sources": identities,
        "search_coordinates": {
            "units": {"length": "mm", "angle": "degrees"},
            "world_z_positive_direction": "down", "plate_z_reference": "center of the top plate face",
            "azimuth_reference": "direction of descent of the plate, 0°=+X, 90°=+Y",
            "semantic_source": "versions/v2.0.11/source/core/machine/boundary_search.py",
        },
        "column_notes": {
            "skipped_samples": "For completed G2 with matching coverage, inferred lattice nodes that were not directly evaluated by the generational search.",
            "remaining_samples": "Unprocessed stage samples where a denominator exists. UNKNOWN classified records form a separate count.",
            "distance_to_clearance_margin_mm": "Distance minus the required clearance for the limiting part, stored as min_margin.",
            "min_obstacle_distance_mm": "Minimum available stored pair distance for that exact pose.",
            "obstacle_id": "Recorded cause component identifier for a colliding generational sample.",
            "head_x_mm/head_y_mm": "Only populated for fixed head position evidence. Swept search has no fixed head XY.",
            "generation": "Source generation tag. TASK-02.7.5 separate recheck records do not carry search generations.",
            "BOUNDARY_INTERVAL": "Two recorded endpoint states and the corresponding tilt or Z interval. Coordinate on interval axis is supplied by that interval.",
            "unknown_values": "UNKNOWN is a recorded or unproven state. NOT_AVAILABLE indicates an absent or inapplicable field.",
        },
    }
    write_json("metadata", "run_identities.json", identity_payload, (row["source"] for row in identities), 0)
    state_sources = list(logs)
    state_sources += [source for source in documents if Path(source).name in {
        "head_position_summary.json", "simplified_summary.json",
    }]
    state_sources += [source for source in databases if generation_study(source) == "TASK-02.7.5"]
    write_json("metadata", "task_02_7_5_status.json", task, state_sources, 0)
    study_counts = list(generation_study_counts(documents))
    write_json("generation_data", "study_summaries.json", study_counts,
               (row["source"] for row in study_counts), 2)
    write_table("generation_data", "generation_summary.csv", GENERATION_COLUMNS, generation_rows, 2)
    normalized = list(generation_point_rows(databases, head_sites))
    write_table("generation_data", "pose_samples.csv", POINT_COLUMNS,
                (row for row in normalized if row["record_kind"] == "EVALUATED_SEARCH_SAMPLE"), 4)
    write_table("collision_data", "boundary_and_recheck_samples.csv", POINT_COLUMNS,
                (row for row in normalized if row["record_kind"] != "EVALUATED_SEARCH_SAMPLE"), 4)
    recheck_counts = {}
    for source, database in sorted(databases.items()):
        for row in generation_table(database, "node_states").get("strata", []):
            key = (source, row.get("position"), row.get("reference_state"), row.get("state"))
            recheck_counts[key] = recheck_counts.get(key, 0) + row["row_count"]
    strata = (
        dict(source=source, position=site, reference_state=reference_state,
             state=state, row_count=count)
        for (source, site, reference_state, state), count in recheck_counts.items()
    )
    write_table("collision_data", "reference_recheck_counts.csv",
                ("position", "reference_state", "state", "row_count", "source"), strata, 3)
    missing = []
    for name in ("coverage_summary.json", "simplified_summary.json", "head_position_summary.json"):
        if not any(Path(source).name == name for source in documents):
            missing.append(name)
    if not tasks:
        missing.append("TASK-02.7.5 position-level status evidence")
    if any(run["center_recheck"]["rechecked_nodes"] == UNAVAILABLE for run in tasks):
        missing.append("TASK-02.7.5 center recheck record count")
    return outputs, {"generations": by_generation, "task_02_7_5": task, "errors": errors, "missing": missing}


if __name__ == "__main__":
    raise SystemExit(main())
