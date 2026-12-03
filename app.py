from __future__ import annotations

import json
import mimetypes
import os
import re
import sqlite3
import uuid
from contextlib import closing
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
ALLOWED_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".avi"}
CATEGORIES = {"Education", "Gaming", "Music", "Science", "Sports", "Travel", "Other"}
VIDEO_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class RequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def parse_multipart(
    content_type: str, body: bytes
) -> dict[str, tuple[str | None, str | bytes]]:
    headers = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
        + body
    )
    message = BytesParser(policy=policy.default).parsebytes(headers)
    if not message.is_multipart():
        raise RequestError(400, "Expected a multipart form upload.")

    fields: dict[str, tuple[str | None, str | bytes]] = {}
    for part in message.iter_parts():
        if part.get_content_disposition() != "form-data":
            continue
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        payload = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        try:
            value = payload.decode("utf-8") if filename is None else payload
        except UnicodeDecodeError as error:
            raise RequestError(400, f"Form field {name} must be UTF-8.") from error
        fields[name] = (filename, value)
    return fields


def init_database(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "videos").mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(data_dir / "videos.sqlite3")) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )
            """
        )


class VideoShareHandler(BaseHTTPRequestHandler):
    data_dir = ROOT / "data"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/videos":
            self.handle_list_videos(parse_qs(parsed.query))
        elif parsed.path.startswith("/media/"):
            self.handle_media(unquote(parsed.path.removeprefix("/media/")))
        else:
            self.handle_static(parsed.path)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/videos":
            self.send_error(404)
            return
        try:
            self.handle_upload()
        except RequestError as error:
            self.send_json(error.status, {"error": str(error)})
        except OSError:
            self.send_json(500, {"error": "The upload could not be saved."})

    def handle_list_videos(self, query: dict[str, list[str]]) -> None:
        search = query.get("q", [""])[0].strip()[:120]
        category = query.get("category", [""])[0]
        sql = (
            "SELECT id, title, description, category, original_filename, "
            "mime_type, size, created_at FROM videos"
        )
        conditions: list[str] = []
        values: list[str] = []
        if search:
            conditions.append("(title LIKE ? OR description LIKE ?)")
            values.extend((f"%{search}%", f"%{search}%"))
        if category in CATEGORIES:
            conditions.append("category = ?")
            values.append(category)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY created_at DESC, id DESC"

        with closing(sqlite3.connect(self.data_dir / "videos.sqlite3")) as connection:
            connection.row_factory = sqlite3.Row
            videos = [dict(row) for row in connection.execute(sql, values)]
        self.send_json(200, {"videos": videos})

    def handle_upload(self) -> None:
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise RequestError(411, "A valid Content-Length header is required.") from error
        if content_length < 1:
            raise RequestError(400, "The upload is empty.")
        if content_length > MAX_UPLOAD_BYTES + 1024 * 1024:
            raise RequestError(413, "Videos must be smaller than 500 MB.")

        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            raise RequestError(415, "Use a multipart form upload.")
        fields = parse_multipart(content_type, self.rfile.read(content_length))

        title = self.text_field(fields, "title").strip()
        description = self.text_field(fields, "description").strip()
        category = self.text_field(fields, "category").strip()
        filename, raw_video = fields.get("video", (None, ""))
        if not title or len(title) > 120:
            raise RequestError(400, "Add a title between 1 and 120 characters.")
        if len(description) > 1000:
            raise RequestError(400, "Descriptions must be 1,000 characters or fewer.")
        if category not in CATEGORIES:
            raise RequestError(400, "Choose a valid category.")
        if not filename or not isinstance(raw_video, bytes) or not raw_video:
            raise RequestError(400, "Choose a video file to upload.")

        extension = Path(filename).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise RequestError(415, "Use an MP4, WebM, MOV, M4V, or AVI video.")
        if len(raw_video) > MAX_UPLOAD_BYTES:
            raise RequestError(413, "Videos must be smaller than 500 MB.")

        video_id = uuid.uuid4().hex
        stored_filename = f"{video_id}{extension}"
        media_path = self.data_dir / "videos" / stored_filename
        media_path.write_bytes(raw_video)
        mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        try:
            with closing(sqlite3.connect(self.data_dir / "videos.sqlite3")) as connection:
                connection.execute(
                    """
                    INSERT INTO videos
                        (id, title, description, category, original_filename,
                         stored_filename, mime_type, size)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        video_id,
                        title,
                        description,
                        category,
                        Path(filename).name,
                        stored_filename,
                        mime_type,
                        len(raw_video),
                    ),
                )
                connection.commit()
        except sqlite3.Error as error:
            media_path.unlink(missing_ok=True)
            raise RequestError(500, "The video metadata could not be saved.") from error

        self.send_json(
            201,
            {
                "video": {
                    "id": video_id,
                    "title": title,
                    "description": description,
                    "category": category,
                    "original_filename": Path(filename).name,
                    "mime_type": mime_type,
                    "size": len(raw_video),
                }
            },
        )

    @staticmethod
    def text_field(
        fields: dict[str, tuple[str | None, str | bytes]], name: str
    ) -> str:
        value = fields.get(name, (None, ""))[1]
        if not isinstance(value, str):
            raise RequestError(400, f"Form field {name} must be text.")
        return value

    def handle_media(self, video_id: str) -> None:
        if not VIDEO_ID_PATTERN.fullmatch(video_id):
            self.send_error(404)
            return
        with closing(sqlite3.connect(self.data_dir / "videos.sqlite3")) as connection:
            row = connection.execute(
                "SELECT stored_filename, mime_type, size FROM videos WHERE id = ?",
                (video_id,),
            ).fetchone()
        if row is None:
            self.send_error(404)
            return
        media_path = self.data_dir / "videos" / row[0]
        try:
            file_handle = media_path.open("rb")
        except FileNotFoundError:
            self.send_error(404)
            return
        with file_handle:
            size = row[2]
            start, end = 0, size - 1
            status = 200
            range_header = self.headers.get("Range")
            if range_header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
                if not match or size == 0:
                    self.send_range_error(size)
                    return
                first, last = match.groups()
                if first:
                    start = int(first)
                    end = min(int(last), size - 1) if last else size - 1
                elif last:
                    suffix_size = int(last)
                    if suffix_size == 0:
                        self.send_range_error(size)
                        return
                    start = max(size - suffix_size, 0)
                else:
                    self.send_range_error(size)
                    return
                if start >= size or start > end:
                    self.send_range_error(size)
                    return
                status = 206
            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", row[1])
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            file_handle.seek(start)
            remaining = length
            while remaining:
                chunk = file_handle.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def send_range_error(self, size: int) -> None:
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def handle_static(self, request_path: str) -> None:
        relative_path = "index.html" if request_path == "/" else request_path.lstrip("/")
        requested = (STATIC_DIR / relative_path).resolve()
        if not requested.is_relative_to(STATIC_DIR.resolve()) or not requested.is_file():
            self.send_error(404)
            return
        content_type = mimetypes.guess_type(requested.name)[0] or "application/octet-stream"
        body = requested.read_bytes()
        self.send_response(200)
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def create_server(host: str, port: int, data_dir: Path) -> ThreadingHTTPServer:
    init_database(data_dir)
    handler = type("ConfiguredVideoShareHandler", (VideoShareHandler,), {"data_dir": data_dir})
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    host = os.environ.get("VIDEOSHARE_HOST", "127.0.0.1")
    port = int(os.environ.get("VIDEOSHARE_PORT", "8000"))
    data_dir = Path(os.environ.get("VIDEOSHARE_DATA_DIR", str(ROOT / "data"))).resolve()
    server = create_server(host, port, data_dir)
    print(f"VideoShare is running at http://{host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping VideoShare.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
