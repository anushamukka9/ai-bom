"""Tests for the machine identity inventory.

The promise under test, above everything else: credential values
never appear in the output. Names, kinds, owners, and scopes only.
"""

import json
from pathlib import Path

from ai_bom import scan_identities, scan_project
from ai_bom.cli import main
from ai_bom.fixture import (
    EXPECTED_IDENTITY_COUNTS,
    build_fixture_project,
)
from ai_bom.identities import (
    IdentityInventory,
    MachineIdentity,
    render_identities_markdown,
)

ROOT = Path(__file__).resolve().parent.parent
TS = "2026-01-01T00:00:00Z"
SECRET = "sk-live-EXAMPLE-VALUE-THAT-MUST-NOT-LEAK-12345"
SA_PRIVATE_KEY = "-----BEGIN PRIVATE KEY----- EXAMPLE-MUST-NOT-LEAK"


def _by_key(inventory):
    return {(i.kind, i.name): i for i in inventory.identities}


def test_fixture_identity_counts(tmp_path):
    project = build_fixture_project(tmp_path / "fixture")
    inventory = scan_identities(project, generated_at=TS)
    assert inventory.counts() == EXPECTED_IDENTITY_COUNTS
    assert len(inventory.identities) == 6


def test_example_project_identity_counts():
    inventory = scan_identities(ROOT / "examples" / "example_project", generated_at=TS)
    assert inventory.counts() == EXPECTED_IDENTITY_COUNTS


def test_example_project_manifest_counts_unchanged():
    manifest = scan_project(ROOT / "examples" / "example_project", generated_at=TS)
    assert len(manifest.components) == 13


def test_declared_identity_owner_and_scopes(make_project):
    project = make_project(
        {
            "identities.json": json.dumps(
                {
                    "machine_identities": [
                        {
                            "name": "deployer",
                            "kind": "service_account",
                            "owner": "release team",
                            "scopes": ["deploy:write", "deploy:read", "deploy:read"],
                        }
                    ]
                }
            )
        }
    )
    found = _by_key(scan_identities(project, generated_at=TS))
    item = found[("service_account", "deployer")]
    assert item.owner == "release team"
    assert item.scopes == ["deploy:read", "deploy:write"]
    assert item.source == "identities.json"


def test_declared_identity_in_aibom_json(make_project):
    project = make_project(
        {"aibom.json": '{"machine_identities": [{"name": "bot", "kind": "other"}]}'}
    )
    found = _by_key(scan_identities(project, generated_at=TS))
    assert ("other", "bot") in found


def test_declared_unknown_kind_becomes_other(make_project):
    project = make_project(
        {"identities.json": '{"machine_identities": [{"name": "x", "kind": "wizard"}]}'}
    )
    found = _by_key(scan_identities(project, generated_at=TS))
    assert ("other", "x") in found


def test_env_key_name_recorded_and_value_never_recorded(make_project):
    project = make_project({".env": f"OPENAI_API_KEY={SECRET}\nPLAIN_SETTING=hello\n"})
    inventory = scan_identities(project, generated_at=TS)
    found = _by_key(inventory)
    assert ("api_key", "OPENAI_API_KEY") in found
    assert ("api_key", "PLAIN_SETTING") not in found
    assert SECRET not in inventory.to_json()
    assert SECRET not in render_identities_markdown(inventory)


def test_env_suffix_variants_and_export_prefix(make_project):
    project = make_project(
        {
            ".env.local": (
                "export GITHUB_TOKEN=abc\nDB_PASSWORD=hunter2\n"
                "AWS_SECRET_ACCESS_KEY=xyz\nSESSION_SECRET=s3\n"
            )
        }
    )
    found = _by_key(scan_identities(project, generated_at=TS))
    assert ("api_key", "GITHUB_TOKEN") in found
    assert ("api_key", "AWS_SECRET_ACCESS_KEY") in found
    assert ("api_key", "SESSION_SECRET") in found
    assert ("api_key", "DB_PASSWORD") not in found


def test_service_account_file_email_only_private_key_never_recorded(make_project):
    project = make_project(
        {
            "keys/runner.json": json.dumps(
                {
                    "type": "service_account",
                    "project_id": "demo-project",
                    "private_key": SA_PRIVATE_KEY,
                    "client_email": "runner@demo-project.iam.example.com",
                }
            )
        }
    )
    inventory = scan_identities(project, generated_at=TS)
    found = _by_key(inventory)
    item = found[("service_account", "runner@demo-project.iam.example.com")]
    assert item.detail == "project demo-project"
    assert "MUST-NOT-LEAK" not in inventory.to_json()
    assert SA_PRIVATE_KEY not in render_identities_markdown(inventory)


def test_mcp_servers_listed_with_declared_owner_and_scopes(make_project):
    project = make_project(
        {
            "mcp.json": json.dumps(
                {
                    "mcpServers": {
                        "files": {"command": "npx", "owner": "platform team"},
                        "db": {"command": "python", "scopes": ["db:read"]},
                    }
                }
            )
        }
    )
    found = _by_key(scan_identities(project, generated_at=TS))
    assert found[("mcp_server", "files")].owner == "platform team"
    assert found[("mcp_server", "db")].scopes == ["db:read"]


def test_declaration_wins_over_env_for_same_identity(make_project):
    project = make_project(
        {
            "identities.json": (
                '{"machine_identities": [{"name": "OPENAI_API_KEY",'
                ' "kind": "api_key", "owner": "ai team", "scopes": ["models:call"]}]}'
            ),
            ".env": "OPENAI_API_KEY=whatever\n",
        }
    )
    inventory = scan_identities(project, generated_at=TS)
    matches = [i for i in inventory.identities if i.name == "OPENAI_API_KEY"]
    assert len(matches) == 1
    assert matches[0].owner == "ai team"
    assert matches[0].source == "identities.json"


def test_owners_missing_is_the_follow_up_list(make_project):
    project = make_project(
        {
            "identities.json": (
                '{"machine_identities": ['
                '{"name": "owned", "kind": "other", "owner": "team a"},'
                ' {"name": "orphan", "kind": "other"}]}'
            )
        }
    )
    inventory = scan_identities(project, generated_at=TS)
    assert [i.name for i in inventory.owners_missing()] == ["orphan"]


def test_inventory_json_round_trip(make_project):
    project = build_fixture_project(make_project({}, name="ignored") / "fx")
    inventory = scan_identities(project, generated_at=TS)
    restored = IdentityInventory.from_json(inventory.to_json())
    assert restored.counts() == inventory.counts()
    assert restored.to_dict() == inventory.to_dict()


def test_identity_rejects_unknown_kind_directly():
    import pytest

    with pytest.raises(ValueError):
        MachineIdentity(name="x", kind="wizard", source="test")


def test_markdown_render_is_a_review_table(make_project):
    project = build_fixture_project(make_project({}, name="ignored") / "fx")
    text = render_identities_markdown(scan_identities(project, generated_at=TS))
    assert "| support-agent-runner | service_account | platform team |" in text
    assert "tickets:read, tickets:write" in text
    assert "Credential values are never recorded" in text


def test_cli_identities_json_and_markdown(make_project, tmp_path, capsys):
    project = build_fixture_project(make_project({}, name="ignored") / "fx")
    out = tmp_path / "identities.json"
    assert main(["identities", str(project), "--output", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["identities"]) == 6
    assert main(["identities", str(project), "--format", "markdown"]) == 0
    printed = capsys.readouterr().out
    assert "# Machine identities:" in printed


def test_cli_identities_missing_directory(capsys):
    assert main(["identities", "/no/such/dir/at/all"]) == 2
    assert "not a directory" in capsys.readouterr().err
