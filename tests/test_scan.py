import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import main
from src.parser import ExportError, scan_exports


def saved_post(href, timestamp=1700000000):
    return {"timestamp": timestamp, "label_values": [{"label": "URL", "href": href}]}


def collection(name, hrefs):
    groups = [{"dict": [{"href": href}, {"dict": [{"href": "https://instagram.com/p/NestedMetadata/"}]}]}
              for href in hrefs]
    return {"label_values": [{"label": "Name", "value": name}, {"title": "Media", "dict": groups}]}


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def export(self, name, rows):
        path = self.root / name
        path.write_text(json.dumps(rows), encoding="utf-8")
        return path

    def test_merges_layouts_and_preserves_collection_memberships(self):
        posts = self.export("first.json", [saved_post("https://instagram.com/p/DemoA/?tracking=1"),
                                           saved_post("https://instagram.com/p/demoa/")])
        collections = self.export("second.json", [
            collection("Same name", ["https://m.instagram.com/reels/DemoA/", "https://instagram.com/reel/DemoA/"]),
            collection("Same name", ["https://instagram.com/reel/DemoA/", "https://instagram.com/reels/DemoB"]),
        ])
        manifest = scan_exports([posts, collections])
        self.assertEqual(manifest["summary"]["unique_posts"], 3)
        self.assertEqual(manifest["summary"]["duplicate_links"], 3)
        self.assertEqual(manifest["summary"]["routes"], {"p": 2, "reel": 1})
        self.assertEqual(manifest["collections"], [{"id": 1, "name": "Same name"}, {"id": 2, "name": "Same name"}])
        self.assertEqual(manifest["posts"][0], {
            "shortcode": "DemoA", "url": "https://www.instagram.com/p/DemoA/",
            "saved_timestamp": 1700000000, "collection_ids": [1, 2],
        })
        self.assertEqual(manifest["posts"][-1], {
            "shortcode": "DemoB", "url": "https://www.instagram.com/reel/DemoB/",
            "saved_timestamp": None, "collection_ids": [2],
        })

    def test_counts_invalid_and_missing_links(self):
        export = self.export("bad-links.json", [
            saved_post("https://www.instagram.com.example/p/DemoA"),
            saved_post("https://www.instagram.com@host.example/p/DemoB"),
            saved_post("https://www.instagram.com/stories/account/123/"),
            saved_post(None),
            {"label_values": [{"label": "Title", "value": "Synthetic title"}]},
        ])
        summary = scan_exports([export])["summary"]
        self.assertEqual(summary["unique_posts"], 0)
        self.assertEqual(summary["invalid_links"], 5)

    def test_handles_empty_export_and_rejects_unrecognized_layout(self):
        empty = self.export("empty.json", [])
        unknown = self.export("unknown.json", [{"label_values": [{"label": "Title"}]}])
        self.assertEqual(scan_exports([empty])["summary"]["unique_posts"], 0)
        with self.assertRaises(ExportError):
            scan_exports([unknown])

    def test_cli_default_scan_is_private_and_preserves_last_manifest_on_error(self):
        source = self.export("saved_posts.json", [saved_post("https://instagram.com/reel/PrivateExample/")])
        source_before = source.read_bytes()
        manifest = self.root / "processed" / "reel_manifest.json"
        with patch.multiple(main, RAW=self.root, MANIFEST=manifest), redirect_stdout(StringIO()) as output:
            self.assertEqual(main.main(["scan"]), 0)
            manifest_before = manifest.read_bytes()
            malformed = self.root / "malformed.json"
            malformed.write_text("{", encoding="utf-8")
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main.main(["scan", str(source), str(malformed)])

        self.assertIn("Unique posts: 1", output.getvalue())
        self.assertNotIn("PrivateExample", output.getvalue())
        self.assertEqual(source.read_bytes(), source_before)
        self.assertEqual(manifest.read_bytes(), manifest_before)
        self.assertEqual(sorted(manifest.parent.iterdir()), [manifest])


if __name__ == "__main__":
    unittest.main()
