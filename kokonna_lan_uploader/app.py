import json
import os
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout, FormData, web

OPTIONS = Path("/data/options.json")
PAGE = Path(__file__).with_name("index.html")


def settings():
    try:
        value = json.loads(OPTIONS.read_text())
    except (OSError, json.JSONDecodeError):
        value = {}
    url = value.get("frame_url", "").strip().rstrip("/")
    token = value.get("token", "")
    if not url or not token:
        raise web.HTTPServiceUnavailable(text="请先在插件配置中填写相框地址和 Local API token")
    return url, token, min(16, max(1, int(value.get("max_upload_mb", 16))))


async def index(_request):
    return web.FileResponse(PAGE)


async def upload(request):
    frame_url, token, max_mb = settings()
    reader = await request.multipart()
    field = await reader.next()
    if field is None or field.name != "image" or not field.filename:
        raise web.HTTPBadRequest(text="请选择图片文件")
    filename = Path(field.filename).name
    if not filename.lower().endswith((".jpg", ".jpeg")):
        raise web.HTTPUnsupportedMediaType(text="Local API 仅接受 JPEG 图片，请先转换格式")
    content = bytearray()
    while chunk := await field.read_chunk(64 * 1024):
        content.extend(chunk)
        if len(content) > max_mb * 1024 * 1024:
            raise web.HTTPRequestEntityTooLarge(max_size=max_mb * 1024 * 1024, actual_size=len(content))
    if not content.startswith(b"\xff\xd8\xff"):
        raise web.HTTPUnsupportedMediaType(text="文件内容不是有效的 JPEG 图片")

    form = FormData()
    form.add_field("image", bytes(content), filename=filename, content_type="image/jpeg")
    show = "1" if request.query.get("show", "1") == "1" else "0"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with ClientSession(timeout=ClientTimeout(total=30)) as session:
            async with session.post(f"{frame_url}/api/v1/upload", params={"show": show}, headers=headers, data=form) as response:
                body = await response.text()
                if response.status >= 400:
                    return web.json_response({"error": f"相框返回 HTTP {response.status}", "detail": body}, status=502)
                try:
                    result = json.loads(body)
                except json.JSONDecodeError:
                    result = {"response": body}
                return web.json_response({"success": True, "filename": filename, "result": result})
    except Exception as err:
        return web.json_response({"error": f"无法连接相框：{err}"}, status=502)


async def health(_request):
    return web.json_response({"status": "ok"})


app = web.Application(client_max_size=16 * 1024 * 1024 + 1024 * 1024)
app.router.add_get("/", index)
app.router.add_get("/health", health)
app.router.add_post("/upload", upload)
web.run_app(app, host="0.0.0.0", port=8099)
