"""Atomic private stage artifacts, verified against a caller-held receipt."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import uuid

from . import inputs

HEX = re.compile(r"[0-9a-f]{64}\Z")
LABEL = re.compile(r"[a-z0-9][a-z0-9_.-]{0,127}\Z")
MAX_FILE = 128 << 20
MAX_TOTAL = 1 << 30
MAX_FILES = 4096
MAX_MANIFEST = 1 << 20


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class StageReceipt:
    key: str
    stage: str
    manifest_sha256: str


class StageStore:
    def __init__(self, root):
        root = Path(root)
        inputs._reject_reparse(root)
        self.root = root.resolve()
        if self.root.exists() and not self.root.is_dir():
            raise inputs.InputError("Stage-cache root must be a directory")

    def _path(self, name):
        inputs._reject_reparse(self.root)
        path = self.root / name
        inputs._reject_reparse(path)
        if path.resolve().parent != self.root:
            raise inputs.InputError("Stage-cache path escapes its explicit root")
        return path

    def _receipt(self, receipt):
        if (not isinstance(receipt, StageReceipt) or
                any(not isinstance(v, str) for v in (receipt.key, receipt.stage, receipt.manifest_sha256)) or
                not HEX.fullmatch(receipt.key) or
                not HEX.fullmatch(receipt.manifest_sha256) or not LABEL.fullmatch(receipt.stage)):
            raise inputs.InputError("Valid stage key, stage and caller-held manifest identity required")

    def _read(self, path, size, digest, cancelled):
        inputs._reject_reparse(path)
        if not path.is_file() or not 0 <= size <= MAX_FILE or path.stat().st_size != size:
            raise inputs.InputError("Stage artifact size or type differs from its receipt")
        data = bytearray()
        with path.open("rb") as stream:
            before = inputs._state(path.stat())
            while len(data) < size:
                inputs._check_cancel(cancelled)
                block = stream.read(min(1 << 20, size - len(data)))
                if not block:
                    raise inputs.InputError("Stage artifact was truncated")
                data.extend(block)
            if stream.read(1) or inputs._state(path.stat()) != before:
                raise inputs.InputError("Stage artifact changed while reading")
        if hashlib.sha256(data).hexdigest() != digest:
            raise inputs.InputError("Stage artifact hash differs from its caller-held receipt")
        return bytes(data)

    def _manifest(self, receipt, cancelled):
        self._receipt(receipt)
        entry = self._path(receipt.key)
        if not entry.exists():
            return None
        if not entry.is_dir():
            raise inputs.InputError("Stage entry is not a directory")
        path = entry / "manifest.json"
        inputs._reject_reparse(path)
        if not path.is_file() or path.stat().st_size > MAX_MANIFEST:
            raise inputs.InputError("Stage entry has no bounded completion manifest")
        raw = self._read(path, path.stat().st_size, receipt.manifest_sha256, cancelled)
        try:
            manifest = json.loads(raw)
        except (ValueError, UnicodeError) as error:
            raise inputs.InputError("Stage completion manifest is invalid JSON") from error
        try:
            canonical_raw = canonical(manifest)
        except (ValueError, TypeError) as error:
            raise inputs.InputError("Stage manifest is not finite canonical JSON") from error
        if (not isinstance(manifest, dict) or set(manifest) != {"schema", "key", "stage", "artifacts"} or
                type(manifest["schema"]) is not int or manifest["schema"] != 1 or
                manifest["key"] != receipt.key or manifest["stage"] != receipt.stage or
                not isinstance(manifest["artifacts"], list) or not 0 < len(manifest["artifacts"]) <= MAX_FILES or
                canonical_raw != raw):
            raise inputs.InputError("Stage completion manifest differs from its canonical schema")
        names, physical, total = [], {"manifest.json"}, 0
        for item in manifest["artifacts"]:
            inputs._check_cancel(cancelled)
            if (not isinstance(item, dict) or set(item) != {"name", "blob", "bytes", "sha256"} or
                    not isinstance(item["name"], str) or not LABEL.fullmatch(item["name"]) or
                    not isinstance(item["sha256"], str) or not HEX.fullmatch(item["sha256"]) or
                    item["blob"] != item["sha256"] + ".blob" or
                    type(item["bytes"]) is not int or not 0 <= item["bytes"] <= MAX_FILE):
                raise inputs.InputError("Stage artifact record is invalid")
            names.append(item["name"])
            physical.add(item["blob"])
            total += item["bytes"]
        if names != sorted(set(names)) or total > MAX_TOTAL:
            raise inputs.InputError("Stage artifact order, uniqueness or total bound is invalid")
        if {p.name for p in entry.iterdir()} != physical:
            raise inputs.InputError("Stage entry contains missing or unexpected files")
        return manifest

    def load(self, receipt, cancelled=lambda: False):
        manifest = self._manifest(receipt, cancelled)
        if manifest is None:
            return None
        entry = self._path(receipt.key)
        result = {}
        for item in manifest["artifacts"]:
            result[item["name"]] = self._read(entry / item["blob"], item["bytes"], item["sha256"], cancelled)
        inputs._check_cancel(cancelled)
        return result

    def commit(self, key, stage, artifacts, cancelled=lambda: False, progress=lambda name: None):
        if (not isinstance(key, str) or not HEX.fullmatch(key) or not isinstance(stage, str) or
                not LABEL.fullmatch(stage) or not isinstance(artifacts, dict) or
                not 0 < len(artifacts) <= MAX_FILES or any(not isinstance(k, str) for k in artifacts)):
            raise inputs.InputError("Explicit bounded stage key and artifact mapping required")
        records, total = [], 0
        for name, data in sorted(artifacts.items()):
            inputs._check_cancel(cancelled)
            if not isinstance(name, str) or not LABEL.fullmatch(name) or not isinstance(data, bytes) or len(data) > MAX_FILE:
                raise inputs.InputError("Stage artifact name, bytes or bound is invalid")
            total += len(data)
            if total > MAX_TOTAL:
                raise inputs.InputError("Stage artifact total exceeds its offline bound")
            digest = hashlib.sha256(data).hexdigest()
            records.append({"name": name, "blob": digest + ".blob", "bytes": len(data), "sha256": digest})
        manifest = canonical({"schema": 1, "key": key, "stage": stage, "artifacts": records})
        if len(manifest) > MAX_MANIFEST:
            raise inputs.InputError("Stage completion manifest exceeds its bound")
        receipt = StageReceipt(key, stage, hashlib.sha256(manifest).hexdigest())
        if self.load(receipt, cancelled) is not None:
            return receipt
        inputs._check_cancel(cancelled)
        self.root.mkdir(parents=True, exist_ok=True)
        staging = self._path(".pending-" + uuid.uuid4().hex)
        staging.mkdir()

        def write(path, data):
            import os
            inputs._reject_reparse(path)
            with path.open("xb") as stream:
                for offset in range(0, len(data), 1 << 20):
                    inputs._check_cancel(cancelled)
                    block = data[offset:offset + (1 << 20)]
                    if stream.write(block) != len(block):
                        raise OSError("Incomplete stage artifact write")
                stream.flush()
                os.fsync(stream.fileno())

        written = set()
        for item in records:
            inputs._check_cancel(cancelled)
            if item["blob"] not in written:
                write(staging / item["blob"], artifacts[item["name"]])
                written.add(item["blob"])
            progress(item["name"])
        inputs._check_cancel(cancelled)
        write(staging / "manifest.json", manifest)
        inputs._check_cancel(cancelled)
        try:
            staging.rename(self._path(key))
        except FileExistsError:
            if self.load(receipt) is None:
                raise inputs.InputError("Concurrent stage commit has no valid completed entry")
        # Rename is the commit point. A later cancellation cannot undo a completed entry.
        if self.load(receipt) is None:
            raise inputs.InputError("Stage commit readback failed")
        return receipt
