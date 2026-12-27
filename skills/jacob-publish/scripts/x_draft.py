"""X API v2. No post, schedule or delete endpoint is available here."""
import base64
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import project as pr


def probe(path):
    info = subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-of", "json",
        "-show_entries", "format=duration:stream=width,height,codec_name,codec_type,avg_frame_rate",
        str(path)], timeout=30)
    return json.loads(info)


def convert(source, directory):
    if float(probe(source)["format"]["duration"]) > 140:
        raise ValueError("超过 X 默认 140 秒限制，请另备短版，保留完整母版")
    dest = directory / "X-720x1280.mp4"
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        out = Path(tmp) / dest.name
        subprocess.run([
            "ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
            "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
            "-vf", "scale=720:1280:flags=lanczos,setsar=1,fps=30", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)], check=True)
        info = probe(out)
        video = info["streams"][0]
        if ((video["width"], video["height"], video["codec_name"], video["avg_frame_rate"])
                != (720, 1280, "h264", "30/1") or float(info["format"]["duration"]) > 140
                or out.stat().st_size > 512 * 1024**2
                or any(s["codec_name"] != "aac" for s in info["streams"][1:])):
            raise ValueError("X 上传副本编码、时长或大小不合格")
        os.replace(out, dest)
    return dest


def request(route, body=None):
    if not re.fullmatch(r"users/me|posts/drafts|media/upload/(initialize|[0-9]+/(append|finalize))"
                        r"|media/upload\?media_id=[0-9_]+", route):
        raise ValueError("X 路径不在草稿白名单")
    conn = http.client.HTTPSConnection("api.x.com", timeout=90)
    try:
        conn.request("GET" if body is None else "POST", "/2/" + route,
                     None if body is None else json.dumps(body).encode(),
                     {"Authorization": "Bearer " + os.environ["X_ACCESS_TOKEN"],
                      "Content-Type": "application/json"})
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            raise ValueError(f"X HTTP {response.status}，核对权限、额度和素材")
        obj = json.loads(response.read() or b"{}")
        if obj.get("errors"):
            raise ValueError("X 返回部分错误，请在账号内复核")
        return obj.get("data")
    finally:
        conn.close()


def upload(path):
    media = request("media/upload/initialize", {
        "media_type": "video/mp4", "media_category": "tweet_video", "total_bytes": path.stat().st_size})
    mid = str(media["id"])
    if not re.fullmatch("[0-9]+", mid):
        raise ValueError("X 未返回视频 ID")
    with path.open("rb") as file:
        for index, chunk in enumerate(iter(lambda: file.read(3 * 1024**2), b"")):
            request(f"media/upload/{mid}/append",
                    {"media": base64.b64encode(chunk).decode(), "segment_index": index})
    result = request(f"media/upload/{mid}/finalize", {})
    deadline = time.monotonic() + 600
    while True:
        if not result or str(result.get("id")) != mid:
            raise ValueError("X 媒体回执不匹配")
        progress = result.get("processing_info")
        if progress is None or progress.get("state") == "succeeded":
            return mid
        if progress.get("state") not in ("pending", "in_progress") or time.monotonic() > deadline:
            raise ValueError("X 处理失败或超时，未建草稿")
        time.sleep(max(1, min(60, int(progress.get("check_after_secs", 3)))))
        result = request(f"media/upload?media_id={mid}")


def prepare(directory, package, inspect=False):
    if not os.getenv("X_ACCESS_TOKEN") or not os.getenv("X_USER_ID"):
        raise ValueError("缺少 X_ACCESS_TOKEN 或 X_USER_ID，需本人 OAuth 用户授权")
    receipt = directory / "x-receipt.json"
    if inspect and not receipt.exists():
        raise ValueError("暂无 X 草稿回执")
    uid = str(request("users/me")["id"])
    if uid != os.environ["X_USER_ID"]:
        raise ValueError("X 登录账号不匹配")
    if receipt.exists():
        state = json.loads(receipt.read_text())
        if state["uid"] != uid:
            raise ValueError("X 草稿属于其他账号")
    else:
        # Check draft read permission before transferring media.
        request("posts/drafts")
        mid = upload(Path(package["videoPath"]))
        state = {"uid": uid, "media": mid}
        # Persist intent before POST. Lost responses are reconciled by reading drafts.
        pr.write(receipt, pr.json_text(state))
        created = request("posts/drafts", {"text": package["text"], "media": {"media_ids": [mid]}})
        state["id"] = str(created["id"])
        pr.write(receipt, pr.json_text(state))
    matches = [d for d in (request("posts/drafts") or [])
               if d.get("id") and (not state.get("id") or str(d["id"]) == state["id"])
               and not d.get("unsupported_content") and not d.get("thread")
               and d.get("text") == package["text"]
               and (d.get("media") or {}).get("media_ids") == [state["media"]]]
    if len(matches) != 1:
        raise ValueError("X 草稿列表未唯一匹配本次文案和媒体，请人工核对，禁止重复创建")
    state["id"] = str(matches[0]["id"])
    pr.write(receipt, pr.json_text(state))
    return {"status": "READY", "draftId": state["id"], "handoff": "在 X 草稿中检查后自行发布"}
