"""Regressions for stage semantics and immutable native camera replay."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

from verify_tool_grasp import recorded_camera_class, retained_tool_loaded


class RecordedToolVerification(unittest.TestCase):
    def test_lowering_a_loaded_tool_at_another_station_is_still_retention(self):
        # The observed old failure lowered a three-finger held tool to 15 mm
        # above its source pose after a valid pickup and cross-station route.
        self.assertTrue(retained_tool_loaded(True, 0., .015, .03, True))
        self.assertFalse(retained_tool_loaded(True, 0., .015, .03, False))
        self.assertTrue(retained_tool_loaded(True, 0., .04, .03, False))
        self.assertFalse(retained_tool_loaded(False, 0., .04, .03, True))
        self.assertFalse(retained_tool_loaded(True, .02, .04, .03, True))

    def test_camera_uses_frozen_helper_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/'source_snapshot'; source.mkdir()
            helper = source/'sensor_rendering.py'; helper.write_text('capture_version = 17\n')
            camera = source/'tool_cameras.py'
            camera.write_text('from sensor_rendering import capture_version\nclass ToolCameras:\n    version = capture_version\n')
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            contract = {'camera_contract': {'depth_helper_sha256': digest(helper), 'renderer_sha256': digest(camera)}}
            before = sys.modules.get('sensor_rendering')
            self.assertEqual(recorded_camera_class(root, contract).version, 17)
            self.assertIs(sys.modules.get('sensor_rendering'), before)
            helper.write_text('capture_version = 18\n')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                recorded_camera_class(root, contract)


if __name__ == '__main__': unittest.main()
