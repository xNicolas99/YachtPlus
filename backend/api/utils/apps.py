from api.utils.container_stats import memory_sample
import api.db.models.containers as models
from api.db.database import SessionLocal
from api.settings import get_settings
_settings = get_settings()
import api.db.schemas.apps as schemas

import aiodocker
import docker
from docker.errors import APIError
from docker.utils import parse_repository_tag
import json
from fastapi import HTTPException
import logging
import os
import posixpath

logger = logging.getLogger(__name__)

# ... (Existing code kept as is) ...

# Input Format:
# [
#     {
#         'cport': '53',
#         'hport': '53',
#         'proto': 'tcp',
#     },
#     ...
# ]
# Result Format:
# {
#     '53/tcp': ('0.0.0.0', 53),
# }


def conv_ports2data(data, network, network_mode):
    grouped = {}
    for port in data or ():
        key = f"{port.cport}/{port.proto or 'tcp'}"
        host_ip = getattr(port, "host_ip", None)
        binding = (str(host_ip), port.hport or None) if host_ip else port.hport or None
        grouped.setdefault(key, []).append(binding)
    return {key: values[0] if len(values) == 1 else values for key, values in grouped.items()}


def conv_portlabels2data(data):
    labels = {}
    if not data:
        return labels
    for d in data:
        if d.label and d.hport:
            labels.update({"local.yacht.port." + d.hport: d.label})
        elif d.label:
            logger.warning("in order to have a label the hostport must be set")
            return None
    return labels


# Input Format:
# [
#     {
#         'container': '/mnt/vol2',
#         'bind': '/home/user1'
#     }
#     ...
# ]
# Result Format:
# {
#     '/home/user1/': {'bind': '/mnt/vol2', 'mode': 'rw'},
#     '/var/www': {'bind': '/mnt/vol1', 'mode': 'ro'}
# }


def _load_template_variables():
    # Note: this is a synchronous fallback used by pure-sync call sites and
    # tests. In async context use load_template_variables_async() instead.
    db = SessionLocal()
    try:
        return db.query(models.TemplateVariables).all()
    finally:
        db.close()


async def load_template_variables_async():
    """Async template-variable loader. Uses the AsyncSession (never blocks
    the event loop). Prefer this over the sync fallback in async callers.
    """
    from sqlalchemy import select
    async with SessionLocal() as db:
        result = await db.execute(select(models.TemplateVariables))
        return result.scalars().all()


def conv_volumes2data(data, t_variables=None):
    if not data:
        return {}
    if t_variables is None:
        t_variables = _load_template_variables()

    # Determine whitelist
    # Default to /config only
    whitelist_str = os.environ.get("VOLUME_WHITELIST", "/config")
    # Parse into a list of allowed prefixes
    allowed_paths = [posixpath.normpath(p.strip()) for p in whitelist_str.split(",") if p.strip()]

    # Always allow docker socket if explicitly requested and whitelisted?
    # Actually, if the user puts /var/run/docker.sock in VOLUME_WHITELIST env, it is allowed.
    # If not, it is blocked.
    # Strict by default means only /config is in there.

    for volume in data:
        if volume.bind:
            # Substitute template variables
            for t_var in t_variables:
                if t_var.variable in volume.bind:
                    new_path = volume.bind.replace(t_var.variable, t_var.replacement)
                    volume.bind = new_path

            # Normalize AFTER variable substitution. A textual '/config/'
            # prefix accepted '/config/../../etc' and escaped the allowlist.
            if not volume.bind.startswith("/") or "\\" in volume.bind or "\x00" in volume.bind:
                raise HTTPException(403, "Volume bind paths must be absolute Linux paths.")
            volume.bind = posixpath.normpath("/" + volume.bind.lstrip("/"))
            sensitive = ("/var/run/docker.sock", "/run/docker.sock", "/proc", "/sys", "/etc", "/root", "/boot", "/dev")
            if any(volume.bind == p or volume.bind.startswith(p + "/") for p in sensitive):
                raise HTTPException(403, "Volume bind path is restricted.")
            # Whitelist Check
            # Check if the bind path starts with any of the allowed paths
            is_allowed = False
            for allowed in allowed_paths:
                # Ensure we match directories correctly (e.g. /conf vs /config)
                # If allowed is /config, we match /config, /config/, /config/subdir
                # But not /conf

                # Check for exact match or subdirectory
                if volume.bind == allowed or volume.bind.startswith(allowed.rstrip('/') + '/'):
                    is_allowed = True
                    break

            if not is_allowed:
                raise HTTPException(
                    status_code=403,
                    detail=f"Volume mount prohibited: {volume.bind}. Allowed paths: {allowed_paths}"
                )

    volume_data = {}
    for volume in data:
        if volume.bind in volume_data:
            raise HTTPException(422, "Duplicate bind source. Use distinct host paths.")
        volume_data[volume.bind] = {
            "bind": volume.container,
            "mode": "ro" if getattr(volume, "read_only", False) else "rw",
        }

    return volume_data


# Input Format:
# [
#     {
#         'name': 'SOMEVARIABLE',
#         'default': '1000'
#     }
#     ...
# ]
# Result Format:
# [
#     "SOMEVARIABLE=xxx", "OTHERVARIABLE=yyy"
# ]
def conv_env2data(data, t_variables=None):
    if not data:
        return []
    if t_variables is None:
        t_variables = _load_template_variables()

    for variable in data:
        if variable.default and not variable.name:
            raise HTTPException(422, "Environment variable name is required")
        substituted = False
        for t_var in t_variables:
            if variable.default and t_var.variable in variable.default:
                variable.default = variable.default.replace(t_var.variable, t_var.replacement)
                substituted = True
        if not substituted and variable.default and variable.default.startswith("!"):
            raise HTTPException(
                400, "Unset template variable used: " + variable.default
            )
    delim = "="
    return [delim.join((d.name, d.default)) for d in data if d.name and d.default is not None]


def conv_sysctls2data(data):
    if data:
        return dict((d.name, d.value) for d in data)
    else:
        sysctls = None
        return sysctls


def conv_devices2data(data):
    if data:
        devicelist = []
        for d in data:
            devicelist.append(d.host + ":" + d.container + ":rwm")
        return devicelist
    else:
        devices = None
        return devices


def conv_labels2data(data, t_variables=None):
    # if we have nothing return an empty dictionary
    if not data:
        return {}

    # grab template variables (load once if caller didn't provide)
    if t_variables is None:
        t_variables = _load_template_variables()

    # iterate over template variables and labels and replace templated fields
    for label in data:
        for t_var in t_variables:
            if t_var.variable in label.label:
                label.label = label.label.replace(t_var.variable, t_var.replacement)
            if t_var.variable in label.value:
                label.value = label.value.replace(t_var.variable, t_var.replacement)

    # generate dictionary from de-templated local data
    return dict((d.label, d.value) for d in data)


def conv_caps2data(data):
    if data:
        return data
    else:
        caps = None
        return caps


def conv_image2data(data):
    if data:
        if ":" in data:
            return data
        else:
            image = data + ":latest"
            return image
    else:
        image = None
        return image


def conv_restart2data(data):
    if data and data != "none":
        return {"name": data}
    else:
        restart = None
        return restart


async def calculate_cpu_percent(d):
    try:
        cpu_count = len(d["cpu_stats"]["cpu_usage"]["percpu_usage"])
    except KeyError as exc:
        pass
    cpu_percent = 0.0
    cpu_delta = float(d["cpu_stats"]["cpu_usage"]["total_usage"]) - float(
        d["precpu_stats"]["cpu_usage"]["total_usage"]
    )
    system_delta = float(d["cpu_stats"]["system_cpu_usage"]) - float(
        d["precpu_stats"]["system_cpu_usage"]
    )
    if system_delta > 0.0:
        cpu_percent = cpu_delta / system_delta * 100.0 * cpu_count
    return cpu_percent


async def calculate_cpu_percent2(d, previous_cpu, previous_system):
    cpu_percent = 0.0
    try:
        cpu_stats = d.get("cpu_stats", {})
        precpu_stats = d.get("precpu_stats", {})

        cpu_usage = float(cpu_stats.get("cpu_usage", {}).get("total_usage", 0))
        precpu_usage = float(precpu_stats.get("cpu_usage", {}).get("total_usage", 0))

        system_cpu_usage = float(cpu_stats.get("system_cpu_usage", 0))
        presystem_cpu_usage = float(precpu_stats.get("system_cpu_usage", 0))

        # Check for online CPUs
        online_cpus = cpu_stats.get("online_cpus")
        if not online_cpus:
            percpu_usage = cpu_stats.get("cpu_usage", {}).get("percpu_usage", [])
            online_cpus = len(percpu_usage) if percpu_usage else 1

        # Use previous values if passed (this function signature suggests we are calculating delta from persisted state
        # but the logic inside process_app_stats calls this with prev_cpu accumulators.
        # However, typically docker stats have precpu_stats inside the json.
        # If we use the arguments passed:
        cpu_total = cpu_usage
        cpu_system = system_cpu_usage

        cpu_delta = cpu_total - previous_cpu
        system_delta = cpu_system - previous_system

        # If previous_cpu is 0 (first run), we might fallback to precpu_stats from the payload if available
        if previous_cpu == 0 and previous_system == 0:
            cpu_delta = cpu_usage - precpu_usage
            system_delta = system_cpu_usage - presystem_cpu_usage

        if system_delta > 0.0 and cpu_delta > 0.0:
            cpu_percent = (cpu_delta / system_delta) * float(online_cpus) * 100.0

        # Sanity check
        cpu_percent = max(0.0, min(cpu_percent, 100.0 * float(online_cpus)))

    except Exception as e:
        logger.error(f"Error calculating CPU: {e}")
        cpu_total = 0.0
        cpu_system = 0.0

    return cpu_percent, cpu_system, cpu_total


async def calculate_blkio_bytes(d):
    bytes_stats = graceful_chain_get(d, "blkio_stats", "io_service_bytes_recursive")
    if not bytes_stats:
        return 0, 0
    r = 0
    w = 0
    for s in bytes_stats:
        if s["op"] == "Read":
            r += s["value"]
        elif s["op"] == "Write":
            w += s["value"]
    return r, w


async def calculate_network_bytes(d):
    networks = graceful_chain_get(d, "networks")
    if not networks:
        return 0, 0
    r = 0
    t = 0
    for if_name, data in networks.items():
        r += data["rx_bytes"]
        t += data["tx_bytes"]
    return r, t


def graceful_chain_get(d, *args, default=None):
    t = d
    for a in args:
        try:
            t = t[a]
        except (KeyError, ValueError, TypeError, AttributeError):
            logger.error("can't get %r from %s", a, t)
            return default
    return t


async def get_app_stats(app_name):
    async with aiodocker.Docker(url=get_settings().DOCKER_HOST) as docker:
        cpu_total = 0.0
        cpu_system = 0.0
        cpu_percent = 0.0

        container = await docker.containers.get(app_name)
        stats = container.stats(stream=True)
        async for line in stats:
            mem_current, mem_total, mem_percent = memory_sample(line.get("memory_stats"))

            try:
                cpu_percent, cpu_system, cpu_total = await calculate_cpu_percent2(
                    line, cpu_total, cpu_system
                )
            except KeyError as e:
                logger.error(f"error while getting new CPU stats: {e}, falling back")
                cpu_percent = await calculate_cpu_percent(line)

            full_stats = {
                "name": line.get("name", app_name),
                "time": line.get("read"),
                "cpu_percent": cpu_percent,
                "mem_current": mem_current,
                "mem_total": mem_total,
                "mem_percent": mem_percent,
            }
            yield json.dumps(full_stats)


def get_update_ports(ports):
    if ports:
        portdir = {}
        for hport in ports:
            for d in ports[hport]:
                portdir.update({str(hport): d.get("HostPort")})
        return portdir
    else:
        return None


def _check_updates(tag):
    if tag:
        from api.utils.docker_client import sync_docker_client
        with sync_docker_client() as dclient:
            try:
                current = dclient.images.get(tag)
            except APIError as err:
                if err.status_code == 404:
                    return False
                else:
                    raise HTTPException(
                        status_code=err.response.status_code,
                        detail="Docker registry operation failed. Check server logs for details.",
                    )
            try:
                new = dclient.images.get_registry_data(tag)
            except APIError:
                return False

            # Helper function to extract digest hash from a RepoDigest string
            # Format is usually: repo@sha256:<hash>
            def extract_hash(digest_str):
                if "@" in digest_str:
                    return digest_str.split("@")[-1]
                return digest_str

            registry_digest = new.attrs["Descriptor"]["digest"]

            # Safely get RepoDigests, defaulting to empty list if missing
            repo_digests = current.attrs.get("RepoDigests") or []

            # Parse the repo name from the tag to filter relevant digests
            try:
                repo_name, _ = parse_repository_tag(tag)
            except Exception:
                repo_name = tag.split(":")[0]

            # Filter RepoDigests to only those matching the current repo
            relevant_digests = [d for d in repo_digests if d.startswith(repo_name + "@")]

            # Check if the registry digest matches any of the local digests exactly
            if any(
                registry_digest == extract_hash(i) for i in relevant_digests
            ):
                return False
            else:
                return True

    else:
        return False


def format_bytes(size):
    power = 2 ** 10
    n = 0
    power_labels = {0: "B", 1: "KB", 2: "MB", 3: "GB", 4: "TB", 5: "PB"}
    while abs(size) >= power and n < len(power_labels) - 1:
        size /= power
        n += 1
    return str(round(size)) + " " + str(power_labels[n])


def conv_cpus2data(cpus):
    if cpus is None or cpus == 0:
        return None
    if not 0 < cpus < 2**63 / 10**9:
        raise HTTPException(422, "CPU limit is out of range.")
    nano_cpus = round(cpus * 10**9)
    if nano_cpus < 1:
        raise HTTPException(422, "CPU limit is below one nano-CPU.")
    return nano_cpus


def merge_template(form: schemas.DeployForm, template_item) -> schemas.DeployForm:
    """
    Merges template defaults into the form if fields are missing or empty.
    Prioritizes the form (user overrides).
    """
    # Simple fields: if missing/empty in form, take from template
    if not form.name and template_item.name:
        form.name = template_item.name
    # Fallback to title if name is missing in template (unlikely but safe)
    if not form.name and template_item.title:
        form.name = template_item.title.lower().replace(" ", "-")

    if not form.image and template_item.image:
        form.image = template_item.image

    # Restart Policy: form -> template -> default
    if not form.restart_policy:
        if template_item.restart_policy:
            form.restart_policy = template_item.restart_policy
        else:
             form.restart_policy = "unless-stopped"

    if not form.network_mode and template_item.network_mode:
        form.network_mode = template_item.network_mode

    if not form.network and template_item.network:
        form.network = template_item.network

    if form.cpus is None and template_item.cpus:
        # Template cpus might be stored differently, assuming int/float compatibility
        # If float (0.5), we keep it as float.
        # If int (nano), we might need conversion, but DeployForm now accepts float.
        # Docker API expects NanoCPUs, so if the template stores "0.5" (cores),
        # we pass it as float to form, and then `conv_cpus2data` converts it to NanoCPUs later.
        try:
            form.cpus = float(template_item.cpus)
        except (TypeError, ValueError):
            # Template stored cpus as a non-numeric string -> leave form.cpus
            # untouched so the deploy flow falls back to its own default.
            pass

    if not form.mem_limit and template_item.mem_limit:
        form.mem_limit = str(template_item.mem_limit)

    # Complex fields (Lists)
    # Strategy: If form list is EMPTY, use template list.
    # If form list is populated, assume user intention (replace/override).

    def transform_db_ports(db_ports):
        # Transform DB JSON ports back to List[PortsSchema]
        # Example DB: {'80/tcp': [{'HostPort': '8080'}]}
        res = []
        if isinstance(db_ports, dict):
            for cport_proto, bindings in db_ports.items():
                cport, proto = cport_proto.split('/')
                if bindings:
                     for bind in bindings:
                         hport = bind.get('HostPort', '')
                         res.append(schemas.PortsSchema(
                             cport=cport,
                             proto=proto,
                             hport=hport,
                             host_ip=bind.get("HostIp") or None,
                             label=""
                         ))
                else:
                    # No host binding
                    res.append(schemas.PortsSchema(
                             cport=cport,
                             proto=proto,
                             hport=None,
                             label=""
                         ))
        elif isinstance(db_ports, list):
             # Maybe it's a list of strings "80:80"
             for p in db_ports:
                 if isinstance(p, str):
                     parts = p.split(':')
                     if len(parts) == 2:
                         res.append(schemas.PortsSchema(hport=parts[0], cport=parts[1].split('/')[0], proto='tcp', label=""))
        return res

    if not form.ports and template_item.ports:
        form.ports = transform_db_ports(template_item.ports)

    # Volumes
    # DB: [{'container': '/data', 'bind': '/mnt/data'}] (List of dicts)
    if not form.volumes and template_item.volumes:
        # Assuming simple mapping
        v_list = []
        for v in template_item.volumes:
            if isinstance(v, dict):
                v_list.append(schemas.VolumesSchema(
                    container=v.get('container', ''),
                    bind=v.get('bind', ''),
                    read_only=v.get('read_only', False)
                ))
        form.volumes = v_list

    # Env
    # DB: [{'name': 'VAR', 'default': 'val', 'label': '...'}]
    if not form.env and template_item.env:
        e_list = []
        for e in template_item.env:
             if isinstance(e, dict):
                 e_list.append(schemas.EnvSchema(
                     name=e.get('name', ''),
                     default=e.get('default', '') or e.get('set', ''), # 'set' is used in some templates
                     label=e.get('label', ''),
                     description=e.get('description', '')
                 ))
        form.env = e_list

    # Labels, Sysctls, CapAdd, Devices, Command -> similar logic
    if not form.labels and template_item.labels:
        if isinstance(template_item.labels, dict):
            form.labels = [
                schemas.LabelSchema(label=k, value=v)
                for k, v in template_item.labels.items()
            ]
        elif isinstance(template_item.labels, list):
            form.labels = [
                schemas.LabelSchema(label=item.get('label', ''), value=item.get('value', ''))
                for item in template_item.labels
                if isinstance(item, dict)
            ]
        else:
            form.labels = []

    # Sysctls
    if not form.sysctls and template_item.sysctls:
        s_list = []
        if isinstance(template_item.sysctls, dict):
            for k, v in template_item.sysctls.items():
                s_list.append(schemas.SysctlsSchema(name=k, value=v))
        form.sysctls = s_list

    # Cap Add
    if not form.cap_add and template_item.cap_add:
        form.cap_add = template_item.cap_add

    return form
