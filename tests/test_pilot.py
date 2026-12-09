import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.media import MediaError, fingerprint, validate_mp4
from src.pilot import PilotError, archive_one, extract_archived_audio, open_catalog


class SimulatedDrive:
    def __init__(self, remote):
        self.remote = remote
        self.uploads = 0

    def reserve_id(self):
        return "synthetic-drive-id"

    def metadata(self, file_id):
        if self.remote.is_file():
            size, checksum = fingerprint(self.remote)
            return {"id": file_id, "size": str(size), "md5Checksum": checksum,
                    "mimeType": "video/mp4", "trashed": False}
        return None

    def upload(self, file_id, shortcode, path):
        self.uploads += 1
        shutil.copyfile(path, self.remote)
        raise ConnectionError("Synthetic failure after Drive commits an upload")

    def download(self, file_id, path):
        shutil.copyfile(self.remote, path)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required")
class PilotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.work = self.root / "pilot"
        self.work.mkdir()

    def make_video(self, path, audio):
        args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:rate=10"]
        if audio:
            args.extend(["-f", "lavfi", "-i", "sine=frequency=440", "-c:a", "aac"])
        subprocess.run([*args, "-t", "0.5", "-c:v", "mpeg4", str(path)], check=True, capture_output=True)

    def test_retry_recovers_upload_and_fetches_verified_audio(self):
        source = self.root / "source.mp4"
        self.make_video(source, audio=True)
        validate_mp4(source, decode=True)
        drive = SimulatedDrive(self.root / "remote.mp4")
        shortcode = "SampleReel"
        url = "https://www.instagram.com/reel/SampleReel/"
        with patch("src.pilot.download_mp4", side_effect=lambda url, path, cookies: shutil.copyfile(source, path)) as download:
            with open_catalog(self.work) as db, self.assertRaises(ConnectionError):
                archive_one(db, drive, shortcode, url, self.work)
            self.assertTrue((self.work / f"{shortcode}.mp4").is_file())
            with open_catalog(self.work) as db:
                archive_one(db, drive, shortcode, url, self.work)
                extract_archived_audio(db, drive, shortcode, self.work)
                drive.remote.write_bytes(b"changed after upload")
                with self.assertRaisesRegex(PilotError, "checksum"):
                    extract_archived_audio(db, drive, shortcode, self.work)
            download.assert_called_once()

        self.assertEqual(drive.uploads, 1)
        self.assertFalse((self.work / f"{shortcode}.mp4").exists())
        audio = self.work / "audio" / f"{shortcode}.m4a"
        streams = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                                           "-of", "json", str(audio)], text=True)
        self.assertEqual(json.loads(streams)["streams"], [{"codec_type": "audio"}])
        self.assertEqual({p.name for p in self.work.iterdir()}, {"audio", "archive.sqlite3", "pilot.lock"})

    def test_rejects_silent_mp4(self):
        source = self.root / "silent.mp4"
        self.make_video(source, audio=False)
        with self.assertRaisesRegex(MediaError, "no audio"):
            validate_mp4(source)


if __name__ == "__main__":
    unittest.main()
