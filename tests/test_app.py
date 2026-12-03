import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from app import create_server


def multipart(fields: dict[str, str], filename: str, contents: bytes) -> tuple[str, bytes]:
    boundary = "----VideoShareBoundary" + uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode(),
                b"\r\n",
            ]
        )
    chunks.extend(
        [
            f"--{boundary}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="video"; filename="{filename}"\r\n'
                "Content-Type: video/mp4\r\n\r\n"
            ).encode(),
            contents,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    return f"multipart/form-data; boundary={boundary}", b"".join(chunks)


class VideoShareApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.server = create_server("127.0.0.1", 0, Path(self.temp_dir.name))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp_dir.cleanup()

    def upload(self, filename: str = "sample.mp4") -> tuple[dict, bytes]:
        contents = b"video-bytes-for-testing"
        content_type, body = multipart(
            {"title": "A test video", "description": "Hello", "category": "Science"},
            filename,
            contents,
        )
        request = urllib.request.Request(
            f"{self.base_url}/api/videos",
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            result = json.loads(response.read())
            self.assertEqual(response.status, 201)
        return result["video"], contents

    def test_upload_lists_video_and_streams_requested_range(self) -> None:
        video, contents = self.upload()
        with urllib.request.urlopen(f"{self.base_url}/api/videos?q=test") as response:
            listed = json.loads(response.read())["videos"]
        self.assertEqual([item["id"] for item in listed], [video["id"]])

        request = urllib.request.Request(
            f"{self.base_url}/media/{video['id']}", headers={"Range": "bytes=2-6"}
        )
        with urllib.request.urlopen(request) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.headers["Content-Range"], f"bytes 2-6/{len(contents)}")
            self.assertEqual(response.read(), contents[2:7])

    def test_rejects_unsupported_video_extension(self) -> None:
        content_type, body = multipart(
            {"title": "Not a video", "description": "", "category": "Other"},
            "notes.txt",
            b"plain text",
        )
        request = urllib.request.Request(
            f"{self.base_url}/api/videos",
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request)
        self.assertEqual(error.exception.code, 415)
        self.assertIn("video", json.loads(error.exception.read())["error"].lower())


if __name__ == "__main__":
    unittest.main()
