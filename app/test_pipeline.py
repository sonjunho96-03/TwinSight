"""Offline regression tests for the live capture path. No MQTT broker, boards or models."""
import base64
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from aig_verify import parse_count
from hub import FRAME_FRESH
from v3 import Twin, create_schema, today


def topic(camera, kind):
    return f"test/{camera}/{kind}"


# Distinct JPEG markers let the stub check routing without decoding an image.
FRAMES = {"cam1": b"\xff\xd8one", "cam2": b"\xff\xd8two"}


class CaptureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hub = Twin(Path(directory.name) / "test.sqlite3", False, "fake_verifier")
        with closing(self.hub.connect()) as db, db:
            create_schema(db)
            db.execute("INSERT INTO users(name) VALUES ('테스트')")
            db.executemany("INSERT INTO equipment(label,name,total) VALUES (?,?,2)",
                           [("pi", "Pi"), ("web_camera", "웹캠")])
        self.hub.setup()
        self.hub.topic = topic
        self.hub.mqtt = Mock()
        self.hub.mqtt.is_connected.return_value = True
        self.hub.mqtt.publish.side_effect = self.publish
        self.pending = {}
        self.counts = {"cam1": {"pi": 1}, "cam2": {"web_camera": 1}}
        self.images = FRAMES.copy()
        for camera, frame in FRAMES.items():
            self.hub.on_message(topic(camera, "frame"), frame)

        self.verified = []
        stub = patch("hub.subprocess.run", side_effect=self.inference)
        self.run = stub.start()
        self.addCleanup(stub.stop)

    def publish(self, destination, payload, qos):
        _, camera, kind = destination.split("/")
        self.assertEqual((kind, qos), ("cmd", 0))
        self.pending[camera] = json.loads(payload)["capture"]
        if len(self.pending) < len(self.counts):
            return
        # A stale reply must not satisfy a new request. Deliver valid replies out of order.
        for cam, key in reversed(list(self.pending.items())):
            response = dict(id=key, counts=self.counts[cam],
                            image=base64.b64encode(self.images[cam]).decode("ascii"))
            self.hub.on_message(topic(cam, "capture"), b'{"id":"stale"}')
            self.hub.on_message(topic(cam, "capture"), json.dumps(response).encode())
        self.pending.clear()

    def inference(self, command, **options):
        self.verified.append(Path(command[-1]).read_bytes())
        return SimpleNamespace(stdout=b'{"detected":1}')

    def check(self):
        return self.hub.verify(1, "session", {"action": "rent"})

    def test_reverse_order_captures_verified_and_committed(self):
        result = self.check()
        self.assertEqual(self.hub.mqtt.publish.call_count, 2)
        self.assertEqual(self.verified, [FRAMES["cam1"], FRAMES["cam2"]])
        self.assertEqual(result["items"], {1: 1, 2: 1})
        self.assertFalse(self.hub.requests)
        self.hub.finish(1, "session", dict(tokens=[result["token"]], action="rent", due=str(today())))
        self.assertEqual(len(self.hub.personal(1)["loans"]), 2)

    def test_identical_equipment_adds_two(self):
        self.counts["cam2"] = {"pi": 1}
        self.assertEqual(self.check()["items"], {1: 2})

    def test_stale_camera_skipped(self):
        timestamp, frame = self.hub.frames["cam1"]
        self.hub.frames["cam1"] = (timestamp - FRAME_FRESH - 1, frame)
        del self.counts["cam1"]
        result = self.check()
        self.assertEqual(self.hub.mqtt.publish.call_count, 1)
        self.assertEqual(self.verified, [FRAMES["cam2"]])
        self.assertEqual(result["items"], {2: 1})
        self.assertIn("카메라 1 연결 안 됨", result["message"])

    def test_empty_view_does_not_trigger_second_pass(self):
        self.counts["cam2"] = {}
        self.assertEqual(self.check()["items"], {1: 1})
        self.assertEqual(self.verified, [FRAMES["cam1"]])

    def test_crowded_view_rejects_whole_batch(self):
        self.counts["cam2"] = {"pi": 1, "web_camera": 1}
        self.assertIsNone(self.check()["token"])
        self.run.assert_not_called()

    def test_bad_capture_is_rejected_and_next_request_succeeds(self):
        self.images["cam1"] = b"invalid"
        with self.assertRaisesRegex(ValueError, "촬영 이미지"):
            self.check()
        self.assertFalse(self.hub.requests)
        self.run.assert_not_called()
        self.images["cam1"] = FRAMES["cam1"]
        self.assertTrue(self.check()["token"])

    def test_ai_count_mismatch_rejects_whole_batch(self):
        self.run.side_effect = [SimpleNamespace(stdout=b'{"detected":1}'),
                                SimpleNamespace(stdout=b'{"detected":2}')]
        self.assertIsNone(self.check()["token"])
        self.assertFalse(self.hub.tokens)

    def test_broken_verifier_output_releases_lock(self):
        self.run.side_effect = [SimpleNamespace(stdout=b"invalid")]
        with self.assertRaisesRegex(ValueError, "검증 결과"):
            self.check()
        self.assertFalse(self.hub.verify_lock.locked())
        self.assertFalse(self.hub.tokens)


class AIGLogTests(unittest.TestCase):
    box = "x1 y1 x2 y2 = 5 10 30 60 class: 0 score: 0.91\n"

    def test_only_last_report_counts(self):
        first = "1 object is detected\n" + self.box
        self.assertEqual(parse_count(first + "0 objects are detected\n"), 0)
        self.assertEqual(parse_count(first + "2 objects are detected\n" + self.box * 2), 2)

    def test_missing_or_incomplete_reports_do_not_count_as_zero(self):
        for log in ("", "2 objects are detected\n" + self.box, "0 objects are detected\n" + self.box):
            with self.subTest(log=log), self.assertRaises(ValueError):
                parse_count(log)


if __name__ == "__main__":
    unittest.main()
