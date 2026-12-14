"""Docker CLI compatible memory accounting for cgroup v1 and v2."""
import math


def memory_usage(memory):
    usage = memory.get("usage", 0) or 0
    cache = memory.get("stats", {}) or {}
    inactive = cache.get("total_inactive_file", cache.get("inactive_file", 0)) or 0
    return max(0, usage - inactive) if inactive < usage else usage


def memory_sample(memory):
    """Return usage, limit and percentage, keeping unavailable measurements null."""
    if not isinstance(memory, dict):
        return None, None, None
    limit = memory.get("limit")
    usage = memory.get("usage")
    if not isinstance(limit, (float, int)) or not math.isfinite(limit) or limit <= 0:
        limit = None
    if isinstance(usage, (float, int)) and math.isfinite(usage) and usage >= 0:
        usage = memory_usage(memory)
    else:
        usage = None
    percent = usage / limit * 100 if usage is not None and limit is not None else None
    return usage, limit, percent
