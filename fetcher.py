import time
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlparse

import requests

from config import (
    APIFY_FACEBOOK_ACTOR,
    APIFY_INSTAGRAM_ACTOR,
    APIFY_TIKTOK_ACTOR,
    APIFY_TOKEN,
)


def detect_platform(url: str) -> str:
    host = (urlparse(url.strip()).netloc or "").lower()
    if "tiktok.com" in host:
        return "tiktok"
    if "instagram.com" in host or "instagr.am" in host:
        return "instagram"
    if "facebook.com" in host or "fb.watch" in host or "fb.com" in host:
        return "facebook"
    return "tiktok"


def _to_iso(value: Any) -> str:
    if not value:
        return ""
    if isinstance(value, (int, float)) and value > 0:
        # Xử lý cả timestamp giây và mili-giây
        ts = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    text = str(value).strip()
    if text.isdigit():
        ts = int(text)
        ts = ts / 1000 if ts > 10_000_000_000 else ts
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except ValueError:
        return ""


def _safe_int(val: Any) -> int:
    try:
        return int(float(val or 0))
    except (TypeError, ValueError):
        return 0


def _call_apify_actor(actor_id: str, payload: Dict[str, Any], token: str) -> List[Dict[str, Any]]:
    url = (
        f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
        f"?token={token}"
    )
    resp = requests.post(url, json=payload, timeout=180)
    if resp.status_code >= 400:
        raise RuntimeError(f"Apify HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    if not isinstance(data, list):
        raise RuntimeError("Apify không trả về danh sách dữ liệu hợp lệ.")
    return data


def _normalize_tiktok(item: Dict[str, Any], fallback_url: str) -> Dict[str, Any]:
    author = item.get("authorMeta") or item.get("author") or {}
    return {
        "platform": "tiktok",
        "url": item.get("webVideoUrl") or fallback_url,
        "koc_name": str(author.get("nickName") or author.get("nickname") or "").strip(),
        "koc_handle": str(author.get("name") or author.get("uniqueId") or "").strip().lstrip("@"),
        "koc_followers": _safe_int(author.get("fans") or author.get("followerCount")),
        "caption": str(item.get("text") or item.get("desc") or "").strip()[:300],
        "published_at": _to_iso(item.get("createTimeISO") or item.get("createTime")),
        "views": _safe_int(item.get("playCount") or (item.get("stats") or {}).get("playCount")),
        "likes": _safe_int(item.get("diggCount") or (item.get("stats") or {}).get("diggCount")),
        "comments": _safe_int(item.get("commentCount") or (item.get("stats") or {}).get("commentCount")),
        "shares": _safe_int(item.get("shareCount") or (item.get("stats") or {}).get("shareCount")),
        "saves": _safe_int(item.get("collectCount") or (item.get("stats") or {}).get("collectCount")),
    }


def _normalize_instagram(item: Dict[str, Any], fallback_url: str) -> Dict[str, Any]:
    views = _safe_int(
        item.get("videoPlayCount")
        or item.get("videoViewCount")
        or item.get("playCount")
        or item.get("viewsCount")
    )
    likes = _safe_int(item.get("likesCount") or item.get("likes"))
    comments = _safe_int(item.get("commentsCount") or item.get("comments"))
    shares = _safe_int(item.get("sharesCount") or item.get("shares"))
    saves = _safe_int(item.get("savesCount") or item.get("saves"))

    return {
        "platform": "instagram",
        "url": item.get("url") or fallback_url,
        "koc_name": str(item.get("ownerFullName") or item.get("ownerUsername") or "").strip(),
        "koc_handle": str(item.get("ownerUsername") or "").strip().lstrip("@"),
        "koc_followers": _safe_int(item.get("ownerFollowersCount") or item.get("followersCount")),
        "caption": str(item.get("caption") or "").strip()[:300],
        "published_at": _to_iso(item.get("timestamp") or item.get("takenAt")),
        "views": views,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "saves": saves,
    }


def _normalize_facebook(item: Dict[str, Any], fallback_url: str) -> Dict[str, Any]:
    user_obj = item.get("user") or {}
    views = _safe_int(
        item.get("viewsCount")
        or item.get("videoViewsCount")
        or item.get("playCount")
        or item.get("views")
    )
    likes = _safe_int(item.get("likes") or item.get("likesCount") or item.get("reactionsCount"))
    comments = _safe_int(item.get("comments") or item.get("commentsCount"))
    shares = _safe_int(item.get("shares") or item.get("sharesCount"))

    return {
        "platform": "facebook",
        "url": item.get("url") or item.get("topLevelUrl") or fallback_url,
        "koc_name": str(item.get("pageName") or user_obj.get("name") or "").strip(),
        "koc_handle": str(item.get("pageName") or user_obj.get("id") or "").strip(),
        "koc_followers": _safe_int(item.get("pageFollowers") or item.get("followers")),
        "caption": str(item.get("text") or item.get("message") or "").strip()[:300],
        "published_at": _to_iso(item.get("time") or item.get("timestamp")),
        "views": views,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "saves": 0,
    }


def _parse_tikwm_video_data(d: Dict[str, Any], fallback_url: str) -> Dict[str, Any]:
    author = d.get("author") or {}
    handle = str(author.get("unique_id") or "").strip().lstrip("@")
    vid_id = str(d.get("video_id") or d.get("id") or "").strip()
    video_url = (
        f"https://www.tiktok.com/@{handle}/video/{vid_id}"
        if handle and vid_id and "/video/" not in fallback_url
        else fallback_url
    )
    return {
        "platform": "tiktok",
        "url": video_url,
        "koc_name": str(author.get("nickname") or "").strip(),
        "koc_handle": handle,
        "koc_followers": 0,
        "caption": str(d.get("title") or "").strip()[:300],
        "published_at": _to_iso(d.get("create_time")),
        "views": _safe_int(d.get("play_count")),
        "likes": _safe_int(d.get("digg_count")),
        "comments": _safe_int(d.get("comment_count")),
        "shares": _safe_int(d.get("share_count")),
        "saves": _safe_int(d.get("collect_count")),
    }


def _fetch_tiktok_free_tikwm(url: str) -> Dict[str, Any]:
    """
    Gọi Free Public API (tikwm.com) cho link video HOẶC link kênh TikTok — không cần API key.
    Tự động retry nếu dính giới hạn 1 request/giây.
    """
    is_video = (
        "/video/" in url
        or "/photo/" in url
        or "vt.tiktok.com" in url
        or "vm.tiktok.com" in url
    )

    for attempt in range(3):
        if is_video:
            resp = requests.get(
                "https://www.tikwm.com/api/",
                params={"url": url},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=30,
            )
        else:
            # Nếu dán link kênh (@username) -> lấy bài đăng mới nhất của kênh
            path_parts = [p for p in urlparse(url).path.split("/") if p]
            handle = path_parts[0].lstrip("@") if path_parts else ""
            if not handle:
                raise RuntimeError("Link TikTok không hợp lệ (hãy dán link video hoặc link kênh @username).")
            resp = requests.get(
                "https://www.tikwm.com/api/user/posts",
                params={"unique_id": handle, "count": 1},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=30,
            )

        if resp.status_code >= 400:
            raise RuntimeError(f"TikWM HTTP {resp.status_code}")

        payload = resp.json()
        msg = str(payload.get("msg") or "")
        if payload.get("code") != 0 and ("limit" in msg.lower() or "frequent" in msg.lower()) and attempt < 2:
            time.sleep(1.8)
            continue

        if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
            raise RuntimeError(msg or "Không lấy được dữ liệu từ TikWM (hãy kiểm tra link TikTok công khai).")

        data = payload["data"]
        if is_video:
            return _parse_tikwm_video_data(data, url)

        videos = data.get("videos") or []
        if not videos:
            raise RuntimeError("Kênh TikTok này chưa có video công khai nào.")
        return _parse_tikwm_video_data(videos[0], url)

    raise RuntimeError("TikWM đang giới hạn tốc độ (1 link/giây), vui lòng bấm Sync lại sau vài giây.")


def fetch_url_metrics(url: str, apify_token: str = "") -> Dict[str, Any]:
    """
    Lấy chỉ số bài đăng theo nền tảng:
    - Nếu có APIFY_TOKEN: dùng Apify cho cả TikTok, Instagram, Facebook.
    - Nếu chưa có APIFY_TOKEN: tự động dùng Free API (TikWM) cho link video TikTok.
    """
    token = (apify_token or APIFY_TOKEN).strip()
    platform = detect_platform(url)

    if not token:
        if platform == "tiktok":
            return _fetch_tiktok_free_tikwm(url)
        raise ValueError(
            f"Chưa có APIFY_TOKEN cho {platform.upper()}. "
            "TikTok hiện chạy được miễn phí (TikWM); với Facebook/Instagram hãy dán APIFY_TOKEN miễn phí ($5/tháng) vào .env."
        )

    if platform == "tiktok":
        is_video = "/video/" in url or "/photo/" in url or "vt.tiktok.com" in url or "vm.tiktok.com" in url
        if is_video:
            payload = {
                "postURLs": [url],
                "shouldDownloadVideos": False,
                "shouldDownloadCovers": False,
            }
        else:
            # Nếu dán link kênh TikTok -> lấy bài đăng mới nhất của kênh đó
            path_parts = [p for p in urlparse(url).path.split("/") if p]
            handle = path_parts[0].lstrip("@") if path_parts else ""
            payload = {
                "profiles": [handle] if handle else [url],
                "resultsPerPage": 1,
                "shouldDownloadVideos": False,
                "shouldDownloadCovers": False,
            }
        items = _call_apify_actor(APIFY_TIKTOK_ACTOR, payload, token)
        if not items:
            raise RuntimeError("Apify không tìm thấy dữ liệu cho link TikTok này.")
        return _normalize_tiktok(items[0], url)

    if platform == "instagram":
        payload = {
            "directUrls": [url],
            "resultsType": "posts",
            "resultsLimit": 1,
        }
        items = _call_apify_actor(APIFY_INSTAGRAM_ACTOR, payload, token)
        if not items:
            raise RuntimeError("Apify không tìm thấy dữ liệu cho link Instagram này.")
        return _normalize_instagram(items[0], url)

    if platform == "facebook":
        payload = {
            "startUrls": [{"url": url}],
            "resultsLimit": 1,
        }
        items = _call_apify_actor(APIFY_FACEBOOK_ACTOR, payload, token)
        if not items:
            raise RuntimeError("Apify không tìm thấy dữ liệu cho link Facebook này.")
        return _normalize_facebook(items[0], url)

    raise RuntimeError(f"Chưa hỗ trợ nền tảng cho link: {url}")
