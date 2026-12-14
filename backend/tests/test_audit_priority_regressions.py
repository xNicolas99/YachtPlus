import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.actions import apps, compose
from api.routers import apps as apps_router
from api.utils import docker_infrastructure, protected_stream


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["application", "docker-proxy", "fail2ban"])
@pytest.mark.parametrize("operation", ["start", "stop", "restart", "remove"])
async def test_app_actions_keep_infrastructure_untouched(monkeypatch, role, operation):
    target = MagicMock()
    target.show = AsyncMock(return_value={
        "Id": "fixture",
        "Config": {"Labels": {docker_infrastructure.INFRASTRUCTURE_LABEL: role}},
    })
    client = MagicMock()
    client.__aenter__.return_value = client
    client.containers.get = AsyncMock(return_value=target)
    monkeypatch.setattr(apps.aiodocker, "Docker", lambda **kwargs: client)

    with pytest.raises(HTTPException, match="infrastructure"):
        await apps.app_action("fixture", operation)
    target.start.assert_not_called()
    target.stop.assert_not_called()
    target.restart.assert_not_called()
    target.delete.assert_not_called()


def test_deploy_reserves_network_titles_and_ids(monkeypatch):
    from api.utils import docker_client

    monkeypatch.setenv("YACHT_DOCKER_PROXY_NETWORK", "reserved-net")
    client = MagicMock()
    client.networks.get.return_value.attrs = {"Name": "reserved-net"}
    cm = MagicMock()
    cm.__enter__.return_value = client
    monkeypatch.setattr(docker_client, "sync_docker_client", lambda: cm)

    for network in ("reserved-net", "resolved-network-id"):
        with pytest.raises(HTTPException, match="reserved"):
            apps._launch_app_sync(
                "ordinary", "alpine", None, None, None, None, "", network,
                None, None, None, None, None, None, None, None, False, None,
            )
    client.containers.run.assert_not_called()


def test_compose_uses_resolved_policy_before_launch(tmp_path, monkeypatch):
    from api.utils import docker_client

    (tmp_path / "compose.yaml").write_text("services: {web: {image: alpine}}")
    monkeypatch.setenv("YACHT_DOCKER_PROXY_NETWORK", "reserved-net")
    client = MagicMock()
    client.networks.get.return_value.attrs = {"Name": "isolated-network"}
    cm = MagicMock()
    cm.__enter__.return_value = client
    monkeypatch.setattr(docker_client, "sync_docker_client", lambda: cm)

    config = {"name": "ordinary", "services": {"web": {"image": "alpine", "command": ["echo", "$literal"]}},
              "networks": {"by_alias": {"name": "reserved-net"}}}
    execute = MagicMock(side_effect=lambda cmd, **kwargs: SimpleNamespace(stdout=json.dumps(config), stderr=""))
    monkeypatch.setattr(compose.subprocess, "run", execute)
    with pytest.raises(HTTPException, match="reserved"):
        compose._run_compose_command(["up", "-d"], tmp_path, {})
    assert execute.call_count == 1

    config["networks"]["by_alias"]["name"] = "isolated-network"
    compose._run_compose_command(["up", "-d"], tmp_path, {})
    cmd, = execute.call_args.args
    assert cmd[-4:] == ["-f", "-", "up", "-d"]
    assert json.loads(execute.call_args.kwargs["input"])["services"]["web"]["command"] == ["echo", "$$literal"]


@pytest.mark.asyncio
async def test_container_inspect_default_projects_only_public_metadata(monkeypatch):
    fixture = {
        "name": "ordinary", "Args": ["argument-sentinel"],
        "Config": {"Image": "test", "Env": ["FIXTURE=environment-sentinel"], "Labels": {"example": "label-sentinel"}},
        "State": {"Status": "running", "Health": {"Status": "healthy", "Log": ["health-sentinel"]}},
    }
    monkeypatch.setattr(apps_router, "auth_check", AsyncMock())
    monkeypatch.setattr(apps_router, "check_permission", AsyncMock())
    monkeypatch.setattr(apps, "get_app", AsyncMock(return_value=fixture))

    result = await apps_router.get_container_details("ordinary", MagicMock(), MagicMock())
    assert result["State"]["Health"] == {"Status": "healthy"}
    assert result["Config"] == {"Image": "test", "Labels": {}}
    assert "sentinel" not in json.dumps(result)


@pytest.mark.asyncio
async def test_idle_stream_closes_and_drains_source_after_revocation(monkeypatch):
    closed = asyncio.Event()
    revoked = AsyncMock(return_value=False)
    monkeypatch.setattr(protected_stream, "_recheck", revoked)
    monkeypatch.setattr(protected_stream, "CHECK_INTERVAL", 0.01)

    async def idle_source():
        try:
            yield {"data": "normal fixture"}
            await asyncio.Event().wait()
        finally:
            closed.set()

    result = [item async for item in protected_stream._authorized_events(MagicMock(), idle_source(), True)]
    assert result[0] == {"data": "normal fixture"}
    assert result[1]["event"] == "end"
    assert closed.is_set()
    revoked.assert_awaited_once()
