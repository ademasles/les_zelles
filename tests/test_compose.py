"""The Compose file keeps the container locked down; a later edit must not loosen it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

yaml = pytest.importorskip("yaml")

COMPOSE = Path(__file__).resolve().parent.parent / "compose.yaml"


@pytest.fixture(scope="module")
def services() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    return loaded


def test_the_app_can_write_only_to_its_data_and_scratch_folders(services: dict[str, Any]) -> None:
    app = services["app"]
    assert app["read_only"] is True
    assert set(app["tmpfs"]) == {"/tmp", "/home/zelles"}
    assert app["volumes"] == ["zelles-data:/data"]


def test_the_app_holds_no_privilege_and_has_limits(services: dict[str, Any]) -> None:
    app = services["app"]
    assert app["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in app["security_opt"]
    assert "privileged" not in app
    assert not any("docker.sock" in str(volume) for volume in app["volumes"])
    for limit in ("mem_limit", "cpus", "pids_limit"):
        assert app[limit]


def test_only_the_app_publishes_a_port_and_on_this_machine_only(services: dict[str, Any]) -> None:
    assert all(port.startswith("127.0.0.1:") for port in services["app"]["ports"])
    for name, service in services.items():
        if name != "app":
            assert "ports" not in service, name


def test_no_image_floats_on_a_tag(services: dict[str, Any]) -> None:
    for name, service in services.items():
        if "build" not in service:
            assert "@sha256:" in service["image"], name


def test_every_workflow_action_is_pinned_by_commit() -> None:
    uses = [
        line.split("uses:", 1)[1].split("#")[0].strip()
        for workflow in (COMPOSE.parent / ".github" / "workflows").glob("*.yml")
        for line in workflow.read_text(encoding="utf-8").splitlines()
        if "uses:" in line
    ]
    assert uses
    for action in uses:
        commit = action.rpartition("@")[2]
        assert len(commit) == 40 and set(commit) <= set("0123456789abcdef"), action
