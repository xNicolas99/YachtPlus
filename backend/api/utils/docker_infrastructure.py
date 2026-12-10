"""Names and Docker identities reserved for the YachtPlus control plane."""
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from docker.errors import NotFound
from fastapi import HTTPException

INFRASTRUCTURE_LABEL = "local.yachtplus.infrastructure"
UPDATE_WORKER_LABEL = "local.yachtplus.update-worker"
PROXY_NETWORK_LABEL = "local.yachtplus.docker-api"
RESERVED_LABELS = frozenset({INFRASTRUCTURE_LABEL, UPDATE_WORKER_LABEL})
PROTECTED_ROLES = frozenset({"application", "docker-proxy", "fail2ban"})
BUILTIN_NETWORKS = frozenset({"bridge", "default", "none", "host"})


@lru_cache(maxsize=1)
def read_self_id():
    hostname = os.environ.get("HOSTNAME", "")
    if re.fullmatch(r"[0-9a-f]{12,64}", hostname):
        return hostname
    try:
        with Path("/proc/self/cgroup").open() as cgroup:
            identity = cgroup.readline().strip().split("/")[-1]
    except OSError:
        return None
    return identity if re.fullmatch(r"[0-9a-f]{64}", identity) else None


def is_self(attrs, self_id):
    return bool(self_id and (attrs.get("Id") or "").startswith(self_id))


def infrastructure_role(attrs, endpoint=None, self_id=None):
    labels = (attrs.get("Config") or {}).get("Labels") or {}
    role = labels.get(INFRASTRUCTURE_LABEL)
    if labels.get(UPDATE_WORKER_LABEL) == "true":
        return "update-worker"
    if role in PROTECTED_ROLES:
        return role
    if is_self(attrs, self_id):
        return "application"
    hostname = urlsplit(endpoint or "").hostname
    if hostname:
        names = {(attrs.get("Name") or "").lstrip("/").lower()}
        for network in attached_networks(attrs).values():
            values = [network.get("IPAddress"), network.get("GlobalIPv6Address")]
            values.extend(network.get("Aliases") or [])
            values.extend(network.get("DNSNames") or [])
            names.update(value.lower() for value in values if isinstance(value, str))
        if hostname.lower() in names:
            return "docker-proxy"
    return None


def assert_workload_target(attrs, endpoint=None, self_id=None):
    if infrastructure_role(attrs, endpoint, self_id):
        raise HTTPException(409, "YachtPlus infrastructure must be managed through its deployment.")


def attached_networks(attrs):
    return (attrs.get("NetworkSettings") or {}).get("Networks") or {}


def assert_workload_network(client, identifier, *, creating=False):
    if not identifier or identifier in BUILTIN_NETWORKS:
        return
    if identifier.startswith(("container:", "service:")):
        raise HTTPException(422, "Workloads cannot share a container network namespace.")
    reserved = os.getenv("YACHT_DOCKER_PROXY_NETWORK")
    if identifier == reserved:
        raise HTTPException(403, "The YachtPlus management network is reserved.")
    try:
        network = client.networks.get(identifier)
    except NotFound:
        # Docker Compose may create an ordinary project network.
        if creating:
            return
        raise HTTPException(422, "The selected Docker network does not exist.") from None
    attrs = network.attrs
    if (reserved and attrs.get("Name") == reserved) or (attrs.get("Labels") or {}).get(PROXY_NETWORK_LABEL) == "true":
        raise HTTPException(403, "The YachtPlus management network is reserved.")


def assert_workload_networks(client, attrs):
    for name, endpoint in attached_networks(attrs).items():
        assert_workload_network(client, endpoint.get("NetworkID") or name)
