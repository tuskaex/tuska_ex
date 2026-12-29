"""Banner Service — Active banner listing, click tracking, media serving."""
import logging
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.models import Banner
from packages.common.src.path_safety import PathTraversalError, safe_join_under_base


logger = logging.getLogger("gateway.banner_service")


def _upload_dir() -> Path:
    env = os.environ.get("BANNERS_UPLOAD_DIR", "").strip()
    if env:
        p = Path(env)
    else:
        p = Path(__file__).resolve().parents[4] / "uploads" / "banners"
    # Best-effort — must never raise. This module is imported at gateway
    # startup, so an EACCES here (uploads/ bind mount owned by the host
    # user vs the container's uid 1001) would stop the ENTIRE trader API
    # from booting — orders, positions, auth, everything — over a banner
    # image folder. This service only ever reads from the directory
    # anyway; the admin API is what writes to it.
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning(
            "Banner media dir %s is not usable (%s). Banner images will 404 "
            "until it is readable; the rest of the gateway is unaffected.",
            p, e,
        )
    return p


UPLOAD_DIR = _upload_dir()


async def list_banners(
    page: str, position: str | None, role: str, db: AsyncSession, user_id=None,
) -> dict:
    from packages.common.src.tenant_scope import client_owner_id, owned_by
    now = datetime.utcnow()
    # A sub-broker's clients see only that sub-broker's banners (never the
    # platform's TuskaEx-branded ones); platform clients see the platform's.
    owner = await client_owner_id(db, user_id)

    page_filter = or_(Banner.target_page == page, Banner.target_page == "all")

    filters = [
        Banner.is_active == True,
        owned_by(Banner.owner_admin_id, owner),
        page_filter,
        or_(Banner.starts_at == None, Banner.starts_at <= now),
        or_(Banner.ends_at == None, Banner.ends_at >= now),
        or_(
            Banner.target_audience == "all",
            Banner.target_audience == role,
        ),
    ]
    if position:
        filters.append(Banner.position == position)

    result = await db.execute(
        select(Banner)
        .where(*filters)
        .order_by(Banner.priority.desc(), Banner.created_at.desc())
    )
    banners = result.scalars().all()

    return {
        "banners": [
            {
                "id": str(b.id),
                "title": b.title,
                "image_url": b.image_url,
                "link_url": b.link_url,
                "position": b.position,
                "priority": b.priority,
            }
            for b in banners
        ],
        "total": len(banners),
    }


async def track_click(banner_id: UUID, db: AsyncSession, user_id=None) -> dict:
    from packages.common.src.tenant_scope import client_owner_id, owned_by
    owner = await client_owner_id(db, user_id)
    result = await db.execute(
        select(Banner).where(
            Banner.id == banner_id, Banner.is_active == True,
            owned_by(Banner.owner_admin_id, owner),
        )
    )
    banner = result.scalar_one_or_none()
    if not banner:
        raise HTTPException(status_code=404, detail="Banner not found")

    banner.click_count = (banner.click_count or 0) + 1
    await db.commit()

    return {"message": "Click tracked", "link_url": banner.link_url}


async def serve_banner_media(filename: str) -> FileResponse:
    name = Path(filename or "").name
    if not name or name != filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    try:
        path = safe_join_under_base(UPLOAD_DIR, name)
    except PathTraversalError:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path)
