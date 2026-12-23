"""Measure local examples, or vote on recent YouTube title signals."""
import json
import math
import os
import re
import statistics
import subprocess
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

STYLES = {
    "phonk": (1, 2, 1, 4),
    "cinematic": (4, 4, 2, 4),
    "pov": (4, 6, 4, 2),
}
WORDS = {"phonk": r"phonk|funk|montagem|velocity|beat.?sync",
         "cinematic": r"cinematic|film look|letterbox|slow.?mo",
         "pov": r"\bpov|helmet.?cam|onboard|first.?person"}


def youtube(resource, **params):
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        raise ValueError("Set YOUTUBE_API_KEY for --live or use --reference offline")
    url = "https://www.googleapis.com/youtube/v3/" + resource + "?" + urlencode(params)
    with urlopen(Request(url, headers={"X-Goog-Api-Key": key}), timeout=15) as response:
        return json.load(response)["items"]


def live(query, region, fetch=youtube, now=None):
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=14)
    matches = fetch("search", part="snippet", q=query, regionCode=region,
                    type="video", videoDuration="short", order="viewCount",
                    publishedAfter=since.isoformat(), maxResults=50)
    ids = [m["id"]["videoId"] for m in matches]
    if not ids:
        raise ValueError("No recent results. Try another query or a local reference.")
    videos = fetch("videos", id=",".join(ids), part="snippet,statistics,contentDetails")
    # One vote per channel prevents bulk uploads dominating a style.
    best = {}
    for video in videos:
        s = video["snippet"]
        age = (now - datetime.fromisoformat(s["publishedAt"])).total_seconds()/86400
        duration = re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+)S)?", video["contentDetails"]["duration"])
        if not duration or not 0 <= age <= 14:
            continue
        seconds = 60*int(duration[1] or 0) + int(duration[2] or 0)
        if not 6 <= seconds <= 90:
            continue
        hits = [k for k, pattern in WORDS.items() if re.search(pattern, s["title"], re.I)]
        views = int(video.get("statistics", {}).get("viewCount", 0))
        if not hits or not views:
            continue
        weight = math.log1p(views/max(age, 1)) * 2**(-age/7)
        channel = s["channelId"]
        if channel not in best or weight > best[channel]["weight"]:
            best[channel] = dict(video=video["id"], styles=hits, weight=round(weight, 4))
    scores = {name: sum(v["weight"]/len(v["styles"]) for v in best.values()
                        if name in v["styles"]) for name in STYLES}
    winner = max(scores, key=scores.get)
    reliable = len(best) >= 3 and scores[winner] > sum(scores.values()) * .45
    return dict(source="youtube-titles", sampled=now.isoformat(), query=query, region=region,
                style=winner if reliable else "phonk", fallback=not reliable,
                scores=scores, evidence=list(best.values()))


def frames(path, fps, seconds):
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "3", "-i", str(path.resolve()),
           "-t", str(seconds), "-an", "-vf", f"fps={fps},scale=48:48,format=gray",
           "-f", "rawvideo", "-"]
    raw = subprocess.check_output(cmd)
    if len(raw) < 2304 * 2:
        raise ValueError(f"Too few frames in {path.name}")
    return [raw[i:i+2304] for i in range(0, len(raw), 2304)]


def difference(a, b):
    return sum(abs(x-y) for x, y in zip(a, b))/len(a)


def reference(path):
    samples = frames(path, 10, 90)
    edges = [0]
    bars = 0
    for i, frame in enumerate(samples):
        if max(frame[:480]+frame[-480:]) < 22 and max(frame[960:1344]) > 60:
            bars += 1
        if bars > i*.65:
            region = slice(720, 1584)
        else:
            region = slice(None)
        if i-edges[-1] >= 4 and difference(samples[i-1][region], frame[region]) > 37:
            edges.append(i)
    edges.append(len(samples))
    lengths = [(b-a)/10 for a, b in zip(edges, edges[1:])]
    wide = bars > len(samples)*.65
    median = statistics.median(lengths)
    style = "cinematic" if wide else ("phonk" if median < 1.4 else "pov")
    return dict(source="local-reference", style=style, wide=wide,
                median_seconds=median, shots=lengths)
