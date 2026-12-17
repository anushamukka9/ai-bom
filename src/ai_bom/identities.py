"""Machine identity inventory: who, or what, can act for this app.

Models and tools are only half of a review. The other half is the
machine identities an agent app runs as: the service accounts it
authenticates with, the API keys named in its environment, and the
MCP servers it connects to. Those identities are what actually hold
permission, and they are usually the part nobody wrote down.

This module builds that list as a separate document from the
manifest, on purpose. The manifest format and its digests stay
exactly as they were, and an identity inventory can be pasted into
a security review on its own.

The rule that matters most: credential values are never recorded.
An API key appears by variable name and declared scope only. A
service account file contributes its client email and project only;
its private key is not read into the inventory, not hashed into it,
and not printed by it. If a value is in the output, that is a bug.

Sources, in scan order (the first source to name an identity wins):

1. Declarations: a ``machine_identities`` list in ``identities.json``
   at the project root, or in ``aibom.json`` / ``ai-bom.json``.
   Entries name the identity, its kind, its owner if there is one,
   and its scopes.
2. Service account files: JSON files whose top level says
   ``"type": "service_account"``, or whose name says service
   account. Only ``client_email`` and ``project_id`` are taken.
3. MCP client configs: every ``mcpServers`` entry, with an
   ``owner`` or ``scopes`` field taken from the entry when the
   config declares one.
4. Env files: variable names ending in ``_API_KEY``, ``_TOKEN``,
   ``_SECRET``, ``_ACCESS_KEY``, or ``_PRIVATE_KEY`` in ``.env``
   style files. The name is the finding; the value is discarded
   on the same line it is read.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ai_bom.discovery import _rel, _walk_files
from ai_bom.models import utc_now_iso

IDENTITY_SCHEMA_VERSION = "1.0"

KINDS = ("service_account", "api_key", "mcp_server", "other")

_KIND_ORDER = {name: idx for idx, name in enumerate(KINDS)}

_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_ACCESS_KEY", "_PRIVATE_KEY")
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


@dataclass
class MachineIdentity:
    """One machine identity: a name, a kind, and never a credential."""

    name: str
    kind: str
    source: str
    owner: str | None = None
    scopes: list[str] = field(default_factory=list)
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown identity kind {self.kind!r}")
        self.scopes = sorted({str(scope) for scope in self.scopes if str(scope)})

    def key(self) -> tuple[str, str]:
        return (self.kind, self.name.lower())

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "source": self.source,
            "owner": self.owner,
            "scopes": list(self.scopes),
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> MachineIdentity:
        scopes = data.get("scopes")
        return cls(
            name=str(data["name"]),
            kind=str(data.get("kind", "other")),
            source=str(data.get("source", "")),
            owner=data.get("owner"),  # type: ignore[arg-type]
            scopes=[str(item) for item in scopes] if isinstance(scopes, list) else [],
            detail=data.get("detail"),  # type: ignore[arg-type]
        )


def _identity_sort_key(identity: MachineIdentity) -> tuple[int, str, str]:
    return (_KIND_ORDER[identity.kind], identity.name.lower(), identity.source)


@dataclass
class IdentityInventory:
    """Every machine identity found in one project."""

    project: str
    identities: list[MachineIdentity] = field(default_factory=list)
    schema_version: str = IDENTITY_SCHEMA_VERSION
    generated_at: str = ""
    generator: str = ""

    def sorted_identities(self) -> list[MachineIdentity]:
        return sorted(self.identities, key=_identity_sort_key)

    def counts(self) -> dict[str, int]:
        result = {name: 0 for name in KINDS}
        for identity in self.identities:
            result[identity.kind] += 1
        return result

    def owners_missing(self) -> list[MachineIdentity]:
        """Identities with no declared owner, the review follow-up list."""
        return [item for item in self.sorted_identities() if not item.owner]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "project": self.project,
            "generated_at": self.generated_at,
            "generator": self.generator,
            "identities": [item.to_dict() for item in self.sorted_identities()],
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False) + "\n"

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> IdentityInventory:
        raw = data.get("identities", [])
        if not isinstance(raw, list):
            raise ValueError("inventory identities must be a list")
        return cls(
            project=str(data.get("project", "")),
            identities=[MachineIdentity.from_dict(item) for item in raw],
            schema_version=str(data.get("schema_version", IDENTITY_SCHEMA_VERSION)),
            generated_at=str(data.get("generated_at", "")),
            generator=str(data.get("generator", "")),
        )

    @classmethod
    def from_json(cls, text: str) -> IdentityInventory:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("inventory JSON must be an object")
        return cls.from_dict(data)


def render_identities_markdown(inventory: IdentityInventory) -> str:
    """A table a reviewer can paste into a ticket or a design doc."""
    counts = inventory.counts()
    lines = [
        f"# Machine identities: {inventory.project}",
        "",
        f"Generated: {inventory.generated_at} by {inventory.generator}",
        "",
        "| Name | Kind | Owner | Scopes | Source |",
        "|---|---|---|---|---|",
    ]
    for item in inventory.sorted_identities():
        owner = item.owner or "-"
        scopes = ", ".join(item.scopes) if item.scopes else "-"
        lines.append(f"| {item.name} | {item.kind} | {owner} | {scopes} | {item.source} |")
    lines += [
        "",
        f"Total: {sum(counts.values())} identities "
        f"(service_account {counts['service_account']}, "
        f"api_key {counts['api_key']}, mcp_server {counts['mcp_server']}, "
        f"other {counts['other']}).",
        "Credential values are never recorded in this inventory.",
        "",
    ]
    return "\n".join(lines)


class _Collector:
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], MachineIdentity] = {}

    def add(self, identity: MachineIdentity) -> None:
        self._by_key.setdefault(identity.key(), identity)

    def identities(self) -> list[MachineIdentity]:
        return list(self._by_key.values())


def _scopes_from(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return []


def _scan_declarations(root: Path, collector: _Collector) -> None:
    for filename in ("identities.json", "aibom.json", "ai-bom.json"):
        path = root / filename
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        if isinstance(data, list):
            entries = data
        elif isinstance(data, dict):
            entries = data.get("machine_identities")
            if not isinstance(entries, list):
                entries = data.get("identities") if filename == "identities.json" else None
            if not isinstance(entries, list):
                continue
        else:
            continue
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            kind = str(entry.get("kind", "other"))
            if kind not in KINDS:
                kind = "other"
            collector.add(
                MachineIdentity(
                    name=str(entry["name"]),
                    kind=kind,
                    source=filename,
                    owner=str(entry["owner"]) if entry.get("owner") else None,
                    scopes=_scopes_from(entry.get("scopes")),
                    detail=str(entry["detail"]) if entry.get("detail") else None,
                )
            )


def _scan_service_accounts(root: Path, files: list[Path], collector: _Collector) -> None:
    for path in files:
        if path.suffix != ".json":
            continue
        name_says_sa = "service-account" in path.name or "service_account" in path.name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("type") != "service_account" and not name_says_sa:
            continue
        email = data.get("client_email")
        name = str(email) if email else path.name
        project = data.get("project_id")
        collector.add(
            MachineIdentity(
                name=name,
                kind="service_account",
                source=_rel(root, path),
                detail=f"project {project}" if project else None,
            )
        )


def _scan_mcp_configs(root: Path, files: list[Path], collector: _Collector) -> None:
    for path in files:
        if path.suffix != ".json":
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            continue
        rel = _rel(root, path)
        for server_name in sorted(servers):
            config = servers[server_name]
            owner = None
            scopes: list[str] = []
            if isinstance(config, dict):
                if config.get("owner"):
                    owner = str(config["owner"])
                scopes = _scopes_from(config.get("scopes"))
            collector.add(
                MachineIdentity(
                    name=str(server_name), kind="mcp_server", source=rel, owner=owner, scopes=scopes
                )
            )


def _scan_env_keys(root: Path, files: list[Path], collector: _Collector) -> None:
    for path in files:
        if not path.name.startswith(".env"):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        rel = _rel(root, path)
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            name, sep, _value = line.partition("=")
            if not sep:
                continue
            name = name.strip()
            # The value is dropped here, on purpose, and never stored.
            if not _ENV_NAME_RE.match(name):
                continue
            if not any(name == suffix[1:] or name.endswith(suffix) for suffix in _ENV_SUFFIXES):
                continue
            collector.add(MachineIdentity(name=name, kind="api_key", source=rel))


def scan_identities(root: Path | str, generated_at: str | None = None) -> IdentityInventory:
    """Scan ``root`` and return its machine identity inventory."""
    from ai_bom import __version__

    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise NotADirectoryError(f"not a directory: {root_path}")
    files = _walk_files(root_path)
    collector = _Collector()
    _scan_declarations(root_path, collector)
    _scan_service_accounts(root_path, files, collector)
    _scan_mcp_configs(root_path, files, collector)
    _scan_env_keys(root_path, files, collector)
    return IdentityInventory(
        project=root_path.name,
        identities=collector.identities(),
        generated_at=generated_at if generated_at is not None else utc_now_iso(),
        generator=f"ai-bom {__version__}",
    )
