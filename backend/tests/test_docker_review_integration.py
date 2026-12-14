"""Opt-in local daemon checks. Uses only labelled ephemeral objects and a local Alpine image."""
from types import SimpleNamespace
from uuid import uuid4

import docker
import os
import pytest

from api.services import backups
from api.actions import apps
from api.utils import docker_client
from api.utils.apps import conv_restart2data
from fastapi import HTTPException

pytestmark = pytest.mark.skipif(os.getenv("YACHT_TEST_DOCKER") != "1", reason="requires isolated Docker daemon")
IMAGE = "alpine:3.22"


@pytest.fixture
def local_daemon(tmp_path, monkeypatch):
    client = docker.from_env()
    client.images.get(IMAGE)
    token = "yptest" + uuid4().hex
    settings = SimpleNamespace(BACKUP_HELPER_IMAGE=IMAGE, BACKUP_DIR=str(tmp_path), BACKUP_MAX_BYTES=1048576,
                               DOCKER_HOST=os.getenv("DOCKER_HOST"))
    monkeypatch.setattr(backups, "get_settings", lambda: settings)
    monkeypatch.setattr(docker_client, "get_sync_docker_client", docker.from_env)
    labels = {"yachtplus.test": token}
    volume = client.volumes.create(name=token, labels=labels)
    try:
        yield client, volume, labels
    finally:
        for obj in client.containers.list(all=True, filters={"label": "yachtplus.test=" + token}):
            obj.remove(force=True, v=False)
        volume.remove()
        client.close()


@pytest.mark.parametrize("with_file", [True, False])
def test_restore_root_writable_by_same_user(local_daemon, with_file):
    client, volume, labels = local_daemon

    def execute(name, command, user):
        return client.containers.run(IMAGE, ["sh", "-ec", command], user=user, labels=labels, remove=True,
                                     network_mode="none", volumes={name: {"bind": "/data", "mode": "rw"}})

    execute(volume.name, "chown 1234:2345 /data && chmod 750 /data", "0")
    if with_file:
        execute(volume.name, "echo original > /data/test", "1234:2345")
    identifier = str(uuid4())
    info = backups.create_backup_sync(identifier, volume.name)
    target = volume.name + "copy"
    backups.restore_backup_sync(identifier, info["sha256"], target)
    try:
        assert execute(target, "stat -c '%u:%g %a' /data && touch /data/ok", "1234:2345") == b"1234:2345 750\n"
        if with_file:
            assert execute(target, "cat /data/test", "1234:2345") == b"original\n"
    finally:
        client.volumes.get(target).remove()


def test_stopped_edit_and_stale_id(local_daemon, monkeypatch):
    client, volume, labels = local_daemon
    original = client.containers.create(
        IMAGE, ["sleep", "90"], network_mode="none", entrypoint=["/usr/bin/env"],
        extra_hosts={"example.invalid": "192.0.2.1"}, working_dir="/demo", name=volume.name,
        labels=labels, restart_policy={"Name": "on-failure", "MaximumRetryCount": 3},
        volumes={volume.name: {"bind": "/volume", "mode": "ro"}},
    )
    monkeypatch.setattr(type(client.images), "pull", lambda self, tag: client.images.get(tag))

    def edit():
        return apps._launch_app_sync(volume.name, IMAGE, conv_restart2data("on-failure"), ["sleep", "90"],
                                     {}, {}, "none", None, {}, [], None, dict(labels), {}, None, None,
                                     None, True, original.id).container

    replacement = edit()
    replacement.reload()
    assert replacement.status == "created"
    for section, keys in (("HostConfig", ["ExtraHosts", "RestartPolicy"]), ("Config", ["Entrypoint", "WorkingDir"])):
        for key in keys:
            assert replacement.attrs[section][key] == original.attrs[section][key]
    assert replacement.attrs["Mounts"][0]["Name"] == volume.name
    replacement.remove()
    with pytest.raises(HTTPException) as exc:
        edit()
    assert exc.value.status_code == 409
    with pytest.raises(docker.errors.NotFound):
        client.containers.get(volume.name)
