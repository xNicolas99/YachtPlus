"""Regression coverage for list, edit, update and live statistics."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import docker
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.actions import apps
from api.db.schemas.apps import DeployForm, PortsSchema
from api.routers import apps as routes
from api.services import operations
from api.utils.apps import conv_cpus2data, conv_ports2data, conv_volumes2data
from api.utils.container_edit import _reuse_volume_names


@pytest.mark.asyncio
async def test_container_list_projects_only_public_metadata(monkeypatch):
    client = MagicMock()
    client.containers.list = AsyncMock(return_value=[{
        "Names": ["/web"], "State": "running", "Command": "private",
        "Mounts": [{"Source": "private"}], "Labels": {"custom": "private", "local.yacht.port.80": "UI"},
        "Ports": [{"Type": "tcp", "PublicPort": 80, "PrivatePort": 8080}],
    }])
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = client
    monkeypatch.setattr(apps.aiodocker, "Docker", factory)
    monkeypatch.setattr(routes, "auth_check", AsyncMock())
    [row] = await routes.index(SimpleNamespace(is_superuser=False))
    assert "private" not in json.dumps(row)
    assert row["State"]["Status"] == "running"
    assert row["Labels"] == {"local.yacht.port.80": "UI"}
    assert row["ports"]["8080/tcp"][0]["HostPort"] == "80"


def test_edit_preserves_bindings_memory_and_read_only_mounts(monkeypatch):
    monkeypatch.setenv("VOLUME_WHITELIST", "/config")
    form = DeployForm(ports=[
        {"cport": "80", "proto": "tcp", "host_ip": ip, "hport": "8080"}
        for ip in ("127.0.0.1", "::1")
    ] + [{"cport": "53", "proto": "udp", "hport": ""}],
        volumes=[{"bind": "/config/data", "container": "/data", "read_only": True}])
    options = {"volumes": conv_volumes2data(form.volumes, [])}
    _reuse_volume_names(options, {"Mounts": [
        {"Type": "volume", "Name": "db", "Destination": "/db", "RW": False},
    ]})
    config = docker.types.HostConfig(
        version="1.45", binds=options["volumes"], mem_limit="1536m",
        port_bindings=conv_ports2data(form.ports, None, None),
    )
    assert config["PortBindings"] == {
        "80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}, {"HostIp": "::1", "HostPort": "8080"}],
        "53/udp": [{"HostIp": "", "HostPort": ""}],
    }
    assert config["Binds"] == ["/config/data:/data:ro", "db:/db:ro"]
    assert config["Memory"] == 1536 * 1024**2
    assert docker.utils.parse_bytes("1073741825b") == 1073741825
    with pytest.raises(ValidationError):
        PortsSchema(host_ip="invalid")
    assert apps._addresses_overlap("127.0.0.1", "0.0.0.0")
    assert not apps._addresses_overlap("127.0.0.1", "127.0.0.2")
    assert apps._addresses_overlap("::1", "::")


@pytest.mark.parametrize("cores", [0.5, 2.0])
def test_sdk_accepts_integer_nano_cpus(cores):
    config = docker.types.HostConfig(version="1.45", nano_cpus=conv_cpus2data(cores))
    assert config["NanoCpus"] == cores * 10**9


@pytest.mark.parametrize("cores", [-1, 1e-12, 1e15, float("inf"), float("nan")])
def test_invalid_cpu_limit_rejected(cores):
    with pytest.raises(HTTPException) as error:
        conv_cpus2data(cores)
    assert error.value.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("start,restart", [(False, False), (True, False), (False, True), (True, True)])
async def test_direct_and_queued_update_permissions(monkeypatch, start, restart):
    actor = SimpleNamespace(is_active=True, is_superuser=False, perm_start=start, perm_restart=restart)
    monkeypatch.setattr(operations, "resolve_actor", AsyncMock(return_value=actor))
    update = AsyncMock()
    monkeypatch.setattr(apps, "app_update", update)
    if start and restart:
        operations.check_operation_permission(actor, "container.action", "update")
        await routes.update_container("web", MagicMock(), MagicMock())
        update.assert_awaited_once_with("web")
    else:
        with pytest.raises(HTTPException) as queued:
            operations.check_operation_permission(actor, "container.action", "update")
        with pytest.raises(HTTPException) as direct:
            await routes.update_container("web", MagicMock(), MagicMock())
        assert queued.value.status_code == direct.value.status_code == 403
        update.assert_not_awaited()


@pytest.mark.asyncio
async def test_stats_survive_incomplete_memory_and_invalid_frames():
    client = MagicMock()
    container = MagicMock()
    client.containers.get = AsyncMock(return_value=container)
    container.show = AsyncMock(return_value={"State": {"Status": "running"}})
    container.stats.return_value.__aiter__.return_value = [
        {"read": "1", "memory_stats": {"limit": 100, "usage": 10}},
        {"read": "2"}, {"read": "3", "memory_stats": {"limit": 0, "usage": 30}},
        None, {"read": "4", "memory_stats": {"limit": 100, "usage": 40}},
    ]
    request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))
    frames = [json.loads(e["data"]) async for e in apps._stat_generator(client, request, "demo")]
    assert [f["mem_percent"] for f in frames] == [10, None, None, 40]
    assert frames[1]["mem_current"] is None and frames[2]["mem_total"] is None


def test_stats_name_has_separate_json_and_stream_routes(monkeypatch):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_auth_wrapper] = lambda: MagicMock()
    app.dependency_overrides[routes.get_db] = lambda: None
    monkeypatch.setattr(routes, "auth_check", AsyncMock())
    monkeypatch.setattr(routes, "check_permission", AsyncMock())
    monkeypatch.setattr(apps, "get_app", AsyncMock(return_value={"name": "stats"}))

    async def empty_stream(*args):
        if False:
            yield

    monkeypatch.setattr("api.utils.protected_stream._authorized_events", empty_stream)
    with TestClient(app) as client:
        detail = client.get("/by-name/stats/details")
        assert detail.json()["name"] == "stats"
        assert detail.headers["content-type"].startswith("application/json")
        assert client.get("/stats").headers["content-type"].startswith("text/event-stream")
