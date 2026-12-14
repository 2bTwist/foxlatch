"""The upload tool's trust rule in mcp/server.py: only regular files named
directly in the upload folder are read (no paths, dotfiles, symlinks or
FIFOs), within the caps; and what is read reaches the add-on in parts under
the host's message limit that add up to the files exactly.
Run: python3 -m unittest tests/test_upload.py
"""

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mcp"))
import server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "host"))
import host  # noqa: E402


class ReadUploads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "uploads"
        self.root.mkdir()
        (self.root / "sofa-1.jpg").write_bytes(b"\xff\xd8one")
        (self.root / "notes.txt").write_bytes(b"two")
        self.secret = self.base / "id_rsa"
        self.secret.write_bytes(b"PRIVATE")

    def refused(self, names, pattern):
        with self.assertRaisesRegex(server.UploadError, pattern):
            server.read_uploads(names, self.root)

    def test_reads_named_files_with_their_type(self):
        got = server.read_uploads(["sofa-1.jpg", "notes.txt"], self.root)
        self.assertEqual([(f["name"], f["type"], f["data"]) for f in got],
                         [("sofa-1.jpg", "image/jpeg", b"\xff\xd8one"), ("notes.txt", "text/plain", b"two")])

    def test_nothing_outside_the_folder_is_read(self):
        for name in ["../id_rsa", str(self.secret), "sub/x", "..", ".", ".hidden", "", "a\0b"]:
            with self.subTest(name=name):
                self.refused([name], "not a path or a dotfile")
        self.refused([None], "not a path or a dotfile")
        self.refused([["sofa-1.jpg"]], "not a path or a dotfile")

    def test_a_symlink_in_the_folder_is_refused(self):
        (self.root / "innocent.jpg").symlink_to(self.secret)
        self.refused(["innocent.jpg"], "symlink is refused")

    def test_a_folder_that_is_itself_a_symlink_is_followed_once(self):
        # The user may keep the folder anywhere; files inside still may not link out.
        link = self.base / "linked"
        link.symlink_to(self.root)
        got = server.read_uploads(["notes.txt"], link)
        self.assertEqual(got[0]["data"], b"two")

    def test_only_regular_files(self):
        os.mkfifo(self.root / "pipe")
        (self.root / "dir").mkdir()
        self.refused(["pipe"], "not a regular file")
        self.refused(["dir"], "not a regular file")

    def test_missing_folder_or_file(self):
        self.refused(["nope.jpg"], "no file nope.jpg")
        with self.assertRaisesRegex(server.UploadError, "does not exist"):
            server.read_uploads(["sofa-1.jpg"], self.base / "absent")

    def test_a_folder_others_can_write_is_refused(self):
        self.root.chmod(0o777)
        self.refused(["notes.txt"], "writable by no one else")
        self.root.chmod(0o755)
        self.assertEqual(server.read_uploads(["notes.txt"], self.root)[0]["data"], b"two")

    def test_caps(self):
        self.refused([], "one or more")
        self.refused(["sofa-1.jpg", "sofa-1.jpg"], "named twice")
        self.refused([f"f{i}.jpg" for i in range(server.UPLOAD_MAX_FILES + 1)], "at most")
        with mock.patch.object(server, "UPLOAD_MAX_FILE_BYTES", 4):
            self.refused(["sofa-1.jpg"], "is over")
        with mock.patch.object(server, "UPLOAD_MAX_TOTAL_BYTES", 6):
            self.refused(["sofa-1.jpg", "notes.txt"], "together")


class SendsInParts(unittest.TestCase):
    def test_only_empty_files_still_send_one_part(self):
        # Without a part the add-on knows no upload by that id, and refuses it.
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "empty.txt").write_bytes(b"")
            sent = []
            session = server.Session.__new__(server.Session)
            session.tool = lambda method, args, timeout_s=60: sent.append((method, args)) or "ok"
            with mock.patch.object(server.paths, "uploads_dir", return_value=Path(d)):
                session.upload({"tabId": 1, "ref": "ae1", "files": ["empty.txt"]}, 60)
        self.assertEqual([m for m, _ in sent], ["upload_part", "upload"])
        self.assertEqual(sent[0][1]["data"], "")
        self.assertEqual(sent[1][1]["files"], [{"name": "empty.txt", "type": "text/plain", "size": 0, "chars": 0}])

    def test_parts_fit_the_host_limit_and_add_up(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sizes = {"a.jpg": 1_000_000, "b.png": 10, "c.bin": 450_000}
            blobs = {n: os.urandom(s) for n, s in sizes.items()}
            for n, b in blobs.items():
                (root / n).write_bytes(b)
            sent = []
            session = server.Session.__new__(server.Session)
            session.tool = lambda method, args, timeout_s=60: sent.append((method, args)) or "ok"
            with mock.patch.object(server.paths, "uploads_dir", return_value=root):
                out = session.upload({"tabId": 3, "ref": "ae15", "files": list(sizes)}, 60)
        self.assertEqual(out, "ok")
        parts = [a for m, a in sent if m == "upload_part"]
        method, final = sent[-1]
        self.assertEqual(method, "upload")
        self.assertEqual({k: final[k] for k in ("tabId", "ref")}, {"tabId": 3, "ref": "ae15"})
        self.assertTrue(all(p["upload"] == final["upload"] for p in parts))
        for p in parts:  # each part as the host would frame it to Firefox
            framed = {"id": 1, "sessionId": "s" * 32, "method": "upload_part", "params": p}
            self.assertLess(len(server.json.dumps(framed).encode()), host.MAX_TO_FIREFOX_BYTES)
        joined, at = "".join(p["data"] for p in parts), 0
        for meta in final["files"]:
            got = base64.b64decode(joined[at:at + meta["chars"]])
            at += meta["chars"]
            self.assertEqual((got, meta["size"]), (blobs[meta["name"]], sizes[meta["name"]]))
        self.assertEqual(at, len(joined))


if __name__ == "__main__":
    unittest.main()
