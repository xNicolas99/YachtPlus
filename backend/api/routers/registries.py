import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from api.db.database import get_db
from api.auth.jwt import get_auth_wrapper
from api.auth.auth import auth_check
from api.utils import registries as registry_utils
from api.utils.image_inspect import get_image_config
from api.utils.registry_helpers import get_registry_and_name

router = APIRouter()

@router.get("/")
async def get_registries(db: AsyncSession = Depends(get_db), Authorize: get_auth_wrapper = Depends(get_auth_wrapper)):
    # B18: auth_check also verifies the underlying account (is_active).
    await auth_check(Authorize)
    # Returns a list of supported registries.
    # This replaces the missing registry_utils.get_registries(db)
    return [
        {"name": "Docker Hub", "url": "https://hub.docker.com", "icon": "mdi-docker", "id": "dockerhub"},
        {"name": "GitHub (GHCR)", "url": "ghcr.io", "icon": "mdi-github", "id": "ghcr"},
        {"name": "LinuxServer.io", "url": "https://linuxserver.io", "icon": "mdi-linux", "id": "linuxserver"}
    ]

@router.get("/search")
async def search_registry(
    query: str,
    registry: str = Query("dockerhub", pattern="^(dockerhub|ghcr|linuxserver)$"),
    Authorize: get_auth_wrapper = Depends(get_auth_wrapper),
    db: AsyncSession = Depends(get_db),
):
    # B18: auth_check also verifies the underlying account (is_active).
    await auth_check(Authorize)
    # Swapped arguments to match utils definition: search_registry(registry, query)
    return await registry_utils.search_registry(registry, query)


# The Templates -> "Docker Hub Popular" tab in the frontend calls
# /registries/popular and /registries/tags. The util functions existed
# (get_popular_images, get_image_tags) but no router exposed them, so
# every load of the page produced a wall of 404s and the curated catalog
# never appeared. /inspect rounds it out for ApplicationsForm.vue which
# probes an image for its default ports/env before opening the deploy
# dialog.

@router.get("/popular")
async def popular_images(
    registry: str = Query("dockerhub", pattern="^(dockerhub|ghcr|linuxserver)$"),
    Authorize: get_auth_wrapper = Depends(get_auth_wrapper),
    db: AsyncSession = Depends(get_db),
):
    # B18: auth_check verifies token + account state.
    await auth_check(Authorize)
    return await registry_utils.get_popular_images(registry)


@router.get("/tags")
async def image_tags(
    image: str,
    registry: str = Query("dockerhub", pattern="^(dockerhub|ghcr|linuxserver)$"),
    Authorize: get_auth_wrapper = Depends(get_auth_wrapper),
    db: AsyncSession = Depends(get_db),
):
    # B18: auth_check verifies token + account state.
    await auth_check(Authorize)
    if not image or not image.strip():
        return []
    return await registry_utils.get_image_tags(registry, image.strip())


@router.get("/inspect")
async def inspect_image(
    image: str,
    include_config: bool = False,
    Authorize: get_auth_wrapper = Depends(get_auth_wrapper),
    db: AsyncSession = Depends(get_db),
):
    """Public Docker Hub metadata with optional tag-specific deployment hints."""
    # B18: auth_check verifies token + account state.
    await auth_check(Authorize)
    if not image or not image.strip():
        return {}
    registry, ref = get_registry_and_name(image.strip())
    if registry != "dockerhub" or len(ref) > 384:
        return {}
    repo, _, tag = ref.partition(":")
    if (len(repo.split("/")) > 2
            or any(not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", part) for part in repo.split("/"))
            or (tag and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag))):
        return {}
    if "/" not in repo:
        repo = "library/" + repo
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            info = await registry_utils.fetch_dockerhub_image_info(client, repo) or {}
    except Exception:
        info = {}
    if include_config:
        config = await get_image_config(ref) or {}
        for key in ("ExposedPorts", "Volumes"):
            if isinstance(config.get(key), dict):
                info[key] = {name: {} for name in list(config[key])[:128]}
    return info
