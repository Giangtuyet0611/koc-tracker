import asyncio
import io
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import APIFY_TOKEN, AUTO_SYNC_INTERVAL_HOURS, PORT, STATIC_DIR
from database import Database
from fetcher import detect_platform, fetch_url_metrics

db = Database()


async def _background_snapshot_loop() -> None:
    """Chạy ngầm định kỳ: tự động đồng bộ và chốt số D+3 / D+7 cho các bài đến hạn."""
    if AUTO_SYNC_INTERVAL_HOURS <= 0:
        return
    interval_sec = max(300, int(AUTO_SYNC_INTERVAL_HOURS * 3600))
    while True:
        await asyncio.sleep(interval_sec)
        if not APIFY_TOKEN:
            continue
        due_posts = db.get_posts_due_for_snapshot()
        for post in due_posts:
            try:
                metrics = await asyncio.to_thread(fetch_url_metrics, post["url"])
                db.update_post_metrics(
                    post_id=post["id"],
                    koc_name=metrics["koc_name"],
                    koc_handle=metrics["koc_handle"],
                    koc_followers=metrics["koc_followers"],
                    caption=metrics["caption"],
                    published_at=metrics["published_at"],
                    views=metrics["views"],
                    likes=metrics["likes"],
                    comments=metrics["comments"],
                    shares=metrics["shares"],
                    saves=metrics["saves"],
                    sync_status="ok",
                )
            except Exception as exc:
                db.update_post_metrics(
                    post_id=post["id"],
                    views=post["views"],
                    likes=post["likes"],
                    comments=post["comments"],
                    shares=post["shares"],
                    saves=post["saves"],
                    sync_status="error",
                    sync_error=str(exc),
                )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_background_snapshot_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="KOC Campaign & Engagement Tracker", lifespan=lifespan)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------- Request Schemas ----------
class CampaignCreate(BaseModel):
    name: str
    description: str = ""
    budget_vnd: float = 0


class PostAddItem(BaseModel):
    url: str
    cost_vnd: float = 0


class PostBatchAdd(BaseModel):
    items: List[PostAddItem]
    fetch_now: bool = True


class PostManualUpdate(BaseModel):
    koc_name: Optional[str] = None
    koc_handle: Optional[str] = None
    koc_followers: Optional[int] = None
    cost_vnd: Optional[float] = None
    published_at: Optional[str] = None
    views: Optional[int] = None
    likes: Optional[int] = None
    comments: Optional[int] = None
    shares: Optional[int] = None
    saves: Optional[int] = None


# ---------- Routes ----------
@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/config")
def get_config():
    return {
        "has_apify_token": bool(APIFY_TOKEN),
        "auto_sync_interval_hours": AUTO_SYNC_INTERVAL_HOURS,
        "is_persistent_db": db.is_postgres,
    }


@app.get("/api/campaigns")
def list_campaigns():
    return {"campaigns": db.list_campaigns()}


@app.post("/api/campaigns")
def create_campaign(payload: CampaignCreate):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Tên dự án không được để trống.")
    campaign = db.create_campaign(payload.name, payload.description, payload.budget_vnd)
    return {"campaign": campaign}


@app.delete("/api/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int):
    db.delete_campaign(campaign_id)
    return {"ok": True}


@app.get("/api/campaigns/{campaign_id}/dashboard")
def get_campaign_dashboard(campaign_id: int):
    campaign = db.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
    posts = db.list_posts(campaign_id)
    summary = db.get_campaign_summary(campaign_id)
    return {"campaign": campaign, "summary": summary, "posts": posts}


@app.post("/api/campaigns/{campaign_id}/posts")
async def add_posts(campaign_id: int, payload: PostBatchAdd):
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    created = []
    for idx, item in enumerate(payload.items):
        url = item.url.strip()
        if not url:
            continue
        platform = detect_platform(url)

        if payload.fetch_now and (APIFY_TOKEN or platform == "tiktok"):
            if idx > 0 and not APIFY_TOKEN and platform == "tiktok":
                await asyncio.sleep(1.5)  # Tránh vượt giới hạn 1 req/giây của TikWM Free API
            try:
                metrics = await asyncio.to_thread(fetch_url_metrics, url)
                post = db.create_post(
                    campaign_id=campaign_id,
                    platform=metrics["platform"],
                    url=metrics["url"],
                    cost_vnd=item.cost_vnd,
                    koc_name=metrics["koc_name"],
                    koc_handle=metrics["koc_handle"],
                    koc_followers=metrics["koc_followers"],
                    caption=metrics["caption"],
                    published_at=metrics["published_at"],
                    views=metrics["views"],
                    likes=metrics["likes"],
                    comments=metrics["comments"],
                    shares=metrics["shares"],
                    saves=metrics["saves"],
                    sync_status="ok",
                )
            except Exception as exc:
                post = db.create_post(
                    campaign_id=campaign_id,
                    platform=platform,
                    url=url,
                    cost_vnd=item.cost_vnd,
                    sync_status="error",
                    sync_error=str(exc),
                )
        else:
            err_msg = f"Chưa có APIFY_TOKEN cho {platform.upper()} (dán token miễn phí vào .env hoặc bấm Sửa nhập tay)"
            post = db.create_post(
                campaign_id=campaign_id,
                platform=platform,
                url=url,
                cost_vnd=item.cost_vnd,
                sync_status="pending",
                sync_error=err_msg,
            )
        created.append(post)

    return {"created": created}


@app.post("/api/posts/{post_id}/sync")
async def sync_single_post(post_id: int):
    post = db.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài đăng.")
    try:
        metrics = await asyncio.to_thread(fetch_url_metrics, post["url"])
        updated = db.update_post_metrics(
            post_id=post_id,
            koc_name=metrics["koc_name"],
            koc_handle=metrics["koc_handle"],
            koc_followers=metrics["koc_followers"],
            caption=metrics["caption"],
            published_at=metrics["published_at"],
            views=metrics["views"],
            likes=metrics["likes"],
            comments=metrics["comments"],
            shares=metrics["shares"],
            saves=metrics["saves"],
            sync_status="ok",
        )
        return {"post": updated}
    except Exception as exc:
        db.update_post_metrics(
            post_id=post_id,
            views=post["views"],
            likes=post["likes"],
            comments=post["comments"],
            shares=post["shares"],
            saves=post["saves"],
            sync_status="error",
            sync_error=str(exc),
        )
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/campaigns/{campaign_id}/sync")
async def sync_campaign_posts(campaign_id: int):
    if not db.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    posts = db.list_posts(campaign_id)
    ok_count = 0
    err_count = 0
    for p in posts:
        try:
            metrics = await asyncio.to_thread(fetch_url_metrics, p["url"])
            if not APIFY_TOKEN and p["platform"] == "tiktok":
                await asyncio.sleep(1.2)  # Giữ nhịp nhẹ 1 req/giây cho TikWM Free API
            db.update_post_metrics(
                post_id=p["id"],
                koc_name=metrics["koc_name"],
                koc_handle=metrics["koc_handle"],
                koc_followers=metrics["koc_followers"],
                caption=metrics["caption"],
                published_at=metrics["published_at"],
                views=metrics["views"],
                likes=metrics["likes"],
                comments=metrics["comments"],
                shares=metrics["shares"],
                saves=metrics["saves"],
                sync_status="ok",
            )
            ok_count += 1
        except Exception as exc:
            db.update_post_metrics(
                post_id=p["id"],
                views=p["views"],
                likes=p["likes"],
                comments=p["comments"],
                shares=p["shares"],
                saves=p["saves"],
                sync_status="error",
                sync_error=str(exc),
            )
            err_count += 1

    return {"synced": ok_count, "errors": err_count}


@app.patch("/api/posts/{post_id}")
def update_post_manual(post_id: int, payload: PostManualUpdate):
    if not db.get_post(post_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy bài đăng.")
    fields = {k: v for k, v in payload.model_dump().items() if v is not None}
    updated = db.update_post_manual(post_id, fields)
    return {"post": updated}


@app.post("/api/posts/{post_id}/snapshot/{milestone}")
def lock_post_snapshot(post_id: int, milestone: str):
    if milestone not in ("d3", "d7"):
        raise HTTPException(status_code=400, detail="Mốc snapshot phải là d3 hoặc d7.")
    updated = db.lock_snapshot(post_id, milestone)
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài đăng.")
    return {"post": updated}


@app.delete("/api/posts/{post_id}")
def delete_post(post_id: int):
    db.delete_post(post_id)
    return {"ok": True}


@app.get("/api/campaigns/{campaign_id}/export")
def export_campaign_excel(campaign_id: int):
    campaign = db.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    summary = db.get_campaign_summary(campaign_id)
    posts = db.list_posts(campaign_id)

    summary_rows = [
        {"Chỉ số": "Tên dự án", "Giá trị": campaign["name"]},
        {"Chỉ số": "Tổng số bài đăng", "Giá trị": summary["post_count"]},
        {"Chỉ số": "Total Views", "Giá trị": summary["total_views"]},
        {"Chỉ số": "Total Engagement (Like+Cmt+Share+Save)", "Giá trị": summary["total_engagement"]},
        {"Chỉ số": "Avg ER (%)", "Giá trị": summary["avg_er_percent"]},
        {"Chỉ số": "Tổng chi phí Booking (VNĐ)", "Giá trị": summary["total_cost_vnd"]},
        {"Chỉ số": "Blended CPM (VNĐ / 1.000 views)", "Giá trị": summary["blended_cpm_vnd"]},
        {"Chỉ số": "Tổng Views mốc D+3", "Giá trị": summary["d3_views_total"]},
        {"Chỉ số": "Tổng Views mốc D+7", "Giá trị": summary["d7_views_total"]},
    ]

    post_rows = []
    for p in posts:
        post_rows.append(
            {
                "Nền tảng": p["platform"].upper(),
                "KOC": p["koc_name"] or p["koc_handle"],
                "Handle": p["koc_handle"],
                "Followers": p["koc_followers"],
                "Link bài đăng": p["url"],
                "Ngày đăng": (p["published_at"] or "")[:10],
                "Chi phí (VNĐ)": p["cost_vnd"],
                "Views (Hiện tại)": p["views"],
                "Likes": p["likes"],
                "Comments": p["comments"],
                "Shares": p["shares"],
                "Saves": p["saves"],
                "Tổng tương tác": p["total_engagement"],
                "ER (%)": p["er_percent"],
                "CPM (VNĐ)": p["cpm_vnd"],
                "D+3 Views": p["d3_views"],
                "D+3 Engagement": p["d3_engagement"],
                "D+3 CPM": p["d3_cpm_vnd"],
                "D+7 Views": p["d7_views"],
                "D+7 Engagement": p["d7_engagement"],
                "D+7 CPM": p["d7_cpm_vnd"],
                "Tăng trưởng Views D3->D7 (%)": p["growth_views_pct"],
            }
        )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(summary_rows).to_excel(writer, sheet_name="TongQuan", index=False)
        pd.DataFrame(post_rows).to_excel(writer, sheet_name="ChiTietBaiDang", index=False)
    buf.seek(0)

    filename = f"koc_report_campaign_{campaign_id}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/demo")
def seed_demo_campaign():
    """Tạo 1 dự án mẫu (TikTok + Facebook + Instagram) có sẵn D+3, D+7 và CPM để trải nghiệm ngay."""
    camp = db.create_campaign(
        name="Chiến dịch KOC Mùa Cưới T12 (Demo)",
        description="Theo dõi hiệu quả bài đăng KOC đa nền tảng TikTok, Facebook, Instagram",
        budget_vnd=25_000_000,
    )
    now = datetime.now(timezone.utc)
    samples = [
        {
            "platform": "tiktok",
            "url": "https://www.tiktok.com/@minhanh.bride/video/7441000000000000001",
            "koc_name": "Minh Anh Nhật Ký Cưới",
            "koc_handle": "minhanh.bride",
            "koc_followers": 42500,
            "cost_vnd": 3_500_000,
            "published_at": (now - timedelta(days=9)).isoformat(),
            "views": 185000, "likes": 12400, "comments": 410, "shares": 620, "saves": 1890,
            "d3": (92000, 6100, 210, 290, 880),
            "d7": (164000, 11000, 370, 540, 1650),
        },
        {
            "platform": "instagram",
            "url": "https://www.instagram.com/reel/DC9xDemoReel01/",
            "koc_name": "Linh Chi Lifestyle",
            "koc_handle": "linhchi.daily",
            "koc_followers": 28000,
            "cost_vnd": 2_800_000,
            "published_at": (now - timedelta(days=8)).isoformat(),
            "views": 76000, "likes": 5300, "comments": 185, "shares": 310, "saves": 940,
            "d3": (48000, 3400, 120, 190, 560),
            "d7": (71500, 4950, 170, 285, 890),
        },
        {
            "platform": "facebook",
            "url": "https://www.facebook.com/reel/998877665544332",
            "koc_name": "Hội Cô Dâu Sắp Cưới",
            "koc_handle": "hoicodausapcuoi",
            "koc_followers": 95000,
            "cost_vnd": 4_000_000,
            "published_at": (now - timedelta(days=5)).isoformat(),
            "views": 112000, "likes": 4200, "comments": 530, "shares": 780, "saves": 0,
            "d3": (84000, 3100, 390, 580, 0),
            "d7": None,
        },
        {
            "platform": "tiktok",
            "url": "https://www.tiktok.com/@thao.wedding/video/7441000000000000004",
            "koc_name": "Thảo Review Váy Cưới",
            "koc_handle": "thao.wedding",
            "koc_followers": 19800,
            "cost_vnd": 2_000_000,
            "published_at": (now - timedelta(days=2)).isoformat(),
            "views": 43200, "likes": 2850, "comments": 95, "shares": 140, "saves": 410,
            "d3": None,
            "d7": None,
        },
    ]

    for s in samples:
        p = db.create_post(
            campaign_id=camp["id"],
            platform=s["platform"],
            url=s["url"],
            cost_vnd=s["cost_vnd"],
            koc_name=s["koc_name"],
            koc_handle=s["koc_handle"],
            koc_followers=s["koc_followers"],
            published_at=s["published_at"],
            views=s["views"],
            likes=s["likes"],
            comments=s["comments"],
            shares=s["shares"],
            saves=s["saves"],
            sync_status="manual",
        )
        updates: Dict[str, Any] = {}
        if s["d3"]:
            updates.update(
                {
                    "d3_views": s["d3"][0],
                    "d3_likes": s["d3"][1],
                    "d3_comments": s["d3"][2],
                    "d3_shares": s["d3"][3],
                    "d3_saves": s["d3"][4],
                }
            )
        if s["d7"]:
            updates.update(
                {
                    "d7_views": s["d7"][0],
                    "d7_likes": s["d7"][1],
                    "d7_comments": s["d7"][2],
                    "d7_shares": s["d7"][3],
                    "d7_saves": s["d7"][4],
                }
            )
        if updates:
            db.update_post_manual(p["id"], updates)

    return {"campaign": camp}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=PORT, reload=False)
