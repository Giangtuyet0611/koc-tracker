import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DATA_DIR, DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_dt(iso_str: str) -> Optional[datetime]:
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def enrich_post_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    """Tính toán thêm Total Engagement, ER%, CPM, D+3/D+7 growth và trạng thái mốc ngày."""
    views = int(row.get("views") or 0)
    likes = int(row.get("likes") or 0)
    comments = int(row.get("comments") or 0)
    shares = int(row.get("shares") or 0)
    saves = int(row.get("saves") or 0)
    cost = float(row.get("cost_vnd") or 0)

    total_eng = likes + comments + shares + saves
    er_pct = round((total_eng / views) * 100, 2) if views > 0 else 0.0
    cpm = round((cost / views) * 1000, 0) if views > 0 and cost > 0 else 0.0

    d3_views = row.get("d3_views")
    d7_views = row.get("d7_views")
    d3_eng = (
        int(row.get("d3_likes") or 0)
        + int(row.get("d3_comments") or 0)
        + int(row.get("d3_shares") or 0)
        + int(row.get("d3_saves") or 0)
        if d3_views is not None
        else None
    )
    d7_eng = (
        int(row.get("d7_likes") or 0)
        + int(row.get("d7_comments") or 0)
        + int(row.get("d7_shares") or 0)
        + int(row.get("d7_saves") or 0)
        if d7_views is not None
        else None
    )

    d3_cpm = round((cost / d3_views) * 1000, 0) if (d3_views and d3_views > 0 and cost > 0) else None
    d7_cpm = round((cost / d7_views) * 1000, 0) if (d7_views and d7_views > 0 and cost > 0) else None

    growth_views_pct = None
    if d3_views is not None and d7_views is not None and d3_views > 0:
        growth_views_pct = round(((d7_views - d3_views) / d3_views) * 100, 1)

    pub_dt = _parse_dt(row.get("published_at") or "")
    now = datetime.now(timezone.utc)
    age_days = round((now - pub_dt).total_seconds() / 86400, 1) if pub_dt else None
    d3_due_at = (pub_dt + timedelta(days=3)).isoformat() if pub_dt else ""
    d7_due_at = (pub_dt + timedelta(days=7)).isoformat() if pub_dt else ""

    row.update(
        {
            "total_engagement": total_eng,
            "er_percent": er_pct,
            "cpm_vnd": cpm,
            "d3_engagement": d3_eng,
            "d7_engagement": d7_eng,
            "d3_cpm_vnd": d3_cpm,
            "d7_cpm_vnd": d7_cpm,
            "growth_views_pct": growth_views_pct,
            "age_days": age_days,
            "d3_due_at": d3_due_at,
            "d7_due_at": d7_due_at,
        }
    )
    return row


class Database:
    def __init__(self, db_path: Path = DB_PATH):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    budget_vnd REAL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id INTEGER NOT NULL,
                    platform TEXT NOT NULL,
                    url TEXT NOT NULL,
                    koc_name TEXT DEFAULT '',
                    koc_handle TEXT DEFAULT '',
                    koc_followers INTEGER DEFAULT 0,
                    caption TEXT DEFAULT '',
                    cost_vnd REAL DEFAULT 0,
                    published_at TEXT DEFAULT '',
                    views INTEGER DEFAULT 0,
                    likes INTEGER DEFAULT 0,
                    comments INTEGER DEFAULT 0,
                    shares INTEGER DEFAULT 0,
                    saves INTEGER DEFAULT 0,
                    d3_views INTEGER,
                    d3_likes INTEGER,
                    d3_comments INTEGER,
                    d3_shares INTEGER,
                    d3_saves INTEGER,
                    d3_captured_at TEXT DEFAULT '',
                    d7_views INTEGER,
                    d7_likes INTEGER,
                    d7_comments INTEGER,
                    d7_shares INTEGER,
                    d7_saves INTEGER,
                    d7_captured_at TEXT DEFAULT '',
                    last_synced_at TEXT DEFAULT '',
                    sync_status TEXT DEFAULT 'pending',
                    sync_error TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                )
                """
            )
            conn.commit()

    # ---------- Campaigns ----------
    def list_campaigns(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*,
                       COUNT(p.id) AS post_count,
                       COALESCE(SUM(p.views), 0) AS total_views,
                       COALESCE(SUM(p.cost_vnd), 0) AS total_cost
                FROM campaigns c
                LEFT JOIN posts p ON p.campaign_id = c.id
                GROUP BY c.id
                ORDER BY c.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def create_campaign(self, name: str, description: str = "", budget_vnd: float = 0) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO campaigns (name, description, budget_vnd, created_at) VALUES (?, ?, ?, ?)",
                (name.strip(), description.strip(), float(budget_vnd or 0), now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def get_campaign(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            return dict(row) if row else None

    def delete_campaign(self, campaign_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
            conn.commit()

    # ---------- Posts ----------
    def list_posts(self, campaign_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM posts WHERE campaign_id = ? ORDER BY id DESC",
                (campaign_id,),
            ).fetchall()
            return [enrich_post_dict(dict(r)) for r in rows]

    def get_post(self, post_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
            return enrich_post_dict(dict(row)) if row else None

    def create_post(
        self,
        campaign_id: int,
        platform: str,
        url: str,
        cost_vnd: float = 0,
        koc_name: str = "",
        koc_handle: str = "",
        koc_followers: int = 0,
        caption: str = "",
        published_at: str = "",
        views: int = 0,
        likes: int = 0,
        comments: int = 0,
        shares: int = 0,
        saves: int = 0,
        sync_status: str = "pending",
        sync_error: str = "",
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO posts (
                    campaign_id, platform, url, koc_name, koc_handle, koc_followers,
                    caption, cost_vnd, published_at, views, likes, comments, shares, saves,
                    last_synced_at, sync_status, sync_error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    campaign_id,
                    platform,
                    url.strip(),
                    koc_name,
                    koc_handle,
                    int(koc_followers or 0),
                    caption,
                    float(cost_vnd or 0),
                    published_at,
                    int(views or 0),
                    int(likes or 0),
                    int(comments or 0),
                    int(shares or 0),
                    int(saves or 0),
                    now if sync_status == "ok" else "",
                    sync_status,
                    sync_error,
                    now,
                ),
            )
            conn.commit()
            post_id = cur.lastrowid

        # Kiểm tra tự động chốt D+3 / D+7 nếu bài đã qua mốc ngay lúc thêm
        if sync_status == "ok":
            self.auto_lock_due_snapshots(post_id)

        return self.get_post(post_id)

    def update_post_metrics(
        self,
        post_id: int,
        koc_name: str = "",
        koc_handle: str = "",
        koc_followers: int = 0,
        caption: str = "",
        published_at: str = "",
        views: int = 0,
        likes: int = 0,
        comments: int = 0,
        shares: int = 0,
        saves: int = 0,
        sync_status: str = "ok",
        sync_error: str = "",
    ) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE posts
                SET koc_name = CASE WHEN ? != '' THEN ? ELSE koc_name END,
                    koc_handle = CASE WHEN ? != '' THEN ? ELSE koc_handle END,
                    koc_followers = CASE WHEN ? > 0 THEN ? ELSE koc_followers END,
                    caption = CASE WHEN ? != '' THEN ? ELSE caption END,
                    published_at = CASE WHEN ? != '' THEN ? ELSE published_at END,
                    views = ?,
                    likes = ?,
                    comments = ?,
                    shares = ?,
                    saves = ?,
                    last_synced_at = ?,
                    sync_status = ?,
                    sync_error = ?
                WHERE id = ?
                """,
                (
                    koc_name,
                    koc_name,
                    koc_handle,
                    koc_handle,
                    int(koc_followers or 0),
                    int(koc_followers or 0),
                    caption,
                    caption,
                    published_at,
                    published_at,
                    int(views or 0),
                    int(likes or 0),
                    int(comments or 0),
                    int(shares or 0),
                    int(saves or 0),
                    now,
                    sync_status,
                    sync_error[:500],
                    post_id,
                ),
            )
            conn.commit()

        if sync_status == "ok":
            self.auto_lock_due_snapshots(post_id)

        return self.get_post(post_id)

    def update_post_manual(self, post_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "koc_name",
            "koc_handle",
            "koc_followers",
            "cost_vnd",
            "published_at",
            "views",
            "likes",
            "comments",
            "shares",
            "saves",
            "d3_views",
            "d3_likes",
            "d3_comments",
            "d3_shares",
            "d3_saves",
            "d7_views",
            "d7_likes",
            "d7_comments",
            "d7_shares",
            "d7_saves",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_post(post_id)

        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        values = list(updates.values()) + [post_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE posts SET {set_clause} WHERE id = ?", values)
            conn.commit()
        return self.get_post(post_id)

    def lock_snapshot(self, post_id: int, milestone: str) -> Optional[Dict[str, Any]]:
        """Chốt cứng chỉ số hiện tại vào mốc D+3 hoặc D+7."""
        post = self.get_post(post_id)
        if not post:
            return None
        now = utc_now_iso()
        prefix = "d3" if milestone == "d3" else "d7"
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE posts
                SET {prefix}_views = views,
                    {prefix}_likes = likes,
                    {prefix}_comments = comments,
                    {prefix}_shares = shares,
                    {prefix}_saves = saves,
                    {prefix}_captured_at = ?
                WHERE id = ?
                """,
                (now, post_id),
            )
            conn.commit()
        return self.get_post(post_id)

    def auto_lock_due_snapshots(self, post_id: int) -> None:
        """Tự động chốt D+3 nếu bài đã qua >= 3 ngày và chưa chốt; tương tự cho D+7."""
        post = self.get_post(post_id)
        if not post:
            return
        pub_dt = _parse_dt(post.get("published_at") or "")
        if not pub_dt:
            return
        now = datetime.now(timezone.utc)
        age_days = (now - pub_dt).total_seconds() / 86400
        if age_days >= 3 and not post.get("d3_captured_at"):
            self.lock_snapshot(post_id, "d3")
        if age_days >= 7 and not post.get("d7_captured_at"):
            self.lock_snapshot(post_id, "d7")

    def get_posts_due_for_snapshot(self) -> List[Dict[str, Any]]:
        """Tìm các bài đã đến hạn D+3 hoặc D+7 nhưng chưa chốt snapshot."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM posts WHERE d3_captured_at = '' OR d7_captured_at = ''"
            ).fetchall()

        now = datetime.now(timezone.utc)
        due: List[Dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            pub_dt = _parse_dt(item.get("published_at") or "")
            if not pub_dt:
                continue
            age_days = (now - pub_dt).total_seconds() / 86400
            if (age_days >= 3 and not item.get("d3_captured_at")) or (
                age_days >= 7 and not item.get("d7_captured_at")
            ):
                due.append(item)
        return due

    def delete_post(self, post_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM posts WHERE id = ?", (post_id,))
            conn.commit()

    def get_campaign_summary(self, campaign_id: int) -> Dict[str, Any]:
        posts = self.list_posts(campaign_id)
        total_views = sum(p["views"] for p in posts)
        total_likes = sum(p["likes"] for p in posts)
        total_comments = sum(p["comments"] for p in posts)
        total_shares = sum(p["shares"] for p in posts)
        total_saves = sum(p["saves"] for p in posts)
        total_eng = total_likes + total_comments + total_shares + total_saves
        total_cost = sum(float(p["cost_vnd"] or 0) for p in posts)

        blended_cpm = round((total_cost / total_views) * 1000, 0) if total_views > 0 and total_cost > 0 else 0.0
        avg_er = round((total_eng / total_views) * 100, 2) if total_views > 0 else 0.0

        d3_views_total = sum(p["d3_views"] or 0 for p in posts if p["d3_views"] is not None)
        d3_eng_total = sum(p["d3_engagement"] or 0 for p in posts if p["d3_engagement"] is not None)
        d3_count = sum(1 for p in posts if p["d3_views"] is not None)

        d7_views_total = sum(p["d7_views"] or 0 for p in posts if p["d7_views"] is not None)
        d7_eng_total = sum(p["d7_engagement"] or 0 for p in posts if p["d7_engagement"] is not None)
        d7_count = sum(1 for p in posts if p["d7_views"] is not None)

        by_platform: Dict[str, Dict[str, Any]] = {}
        for plat in ("tiktok", "facebook", "instagram"):
            plat_posts = [p for p in posts if p["platform"] == plat]
            p_views = sum(p["views"] for p in plat_posts)
            p_eng = sum(p["total_engagement"] for p in plat_posts)
            p_cost = sum(float(p["cost_vnd"] or 0) for p in plat_posts)
            by_platform[plat] = {
                "posts": len(plat_posts),
                "views": p_views,
                "engagement": p_eng,
                "cost_vnd": p_cost,
                "cpm_vnd": round((p_cost / p_views) * 1000, 0) if p_views > 0 and p_cost > 0 else 0.0,
            }

        return {
            "post_count": len(posts),
            "total_views": total_views,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_shares": total_shares,
            "total_saves": total_saves,
            "total_engagement": total_eng,
            "total_cost_vnd": total_cost,
            "blended_cpm_vnd": blended_cpm,
            "avg_er_percent": avg_er,
            "d3_views_total": d3_views_total,
            "d3_eng_total": d3_eng_total,
            "d3_locked_count": d3_count,
            "d7_views_total": d7_views_total,
            "d7_eng_total": d7_eng_total,
            "d7_locked_count": d7_count,
            "by_platform": by_platform,
        }
