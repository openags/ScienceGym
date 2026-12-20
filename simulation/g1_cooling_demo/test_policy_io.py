import base64
import json
import subprocess
import sys
import unittest

import numpy as np

from policy_io import encode_array, exchange


class ArrayPacket(unittest.TestCase):
    def test_strided_big_endian_depth(self):
        a = np.arange(120, dtype=">u2").reshape(10, 12)[:, ::-2]
        wire = json.loads(json.dumps(encode_array(a)))
        b = np.frombuffer(base64.b64decode(wire["data"]), dtype=wire["dtype"])
        np.testing.assert_array_equal(b.reshape(wire["shape"]), a)
        with self.assertRaises(TypeError):
            encode_array(np.array([object()]))


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux pipe selectors")
class PolicyPipes(unittest.TestCase):
    def start(self, code):
        p = subprocess.Popen([sys.executable, "-B", "-u", "-c", "import sys,time,json\n" + code],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, bufsize=0)
        self.addCleanup(p.__exit__, None, None, None)
        self.addCleanup(p.kill)
        return p

    def test_two_large_packets_and_split_response(self):
        p = self.start("for line in sys.stdin:\n"
                       " a=json.loads(line)['rgb']\n"
                       " sys.stdout.write('{\"size\":'); time.sleep(.01)\n"
                       " print(len(a['data']), '}')")
        for width in (640, 320):
            image = np.zeros((480, width, 3), dtype=np.uint8)
            result = exchange(p, {"rgb": encode_array(image)}, 3)
            self.assertEqual(result, {"size": image.size * 4 // 3})

    def test_partial_reply_timeout(self):
        p = self.start("sys.stdin.readline(); sys.stdout.write('{}'); time.sleep(10)")
        with self.assertRaisesRegex(TimeoutError, "reply"):
            exchange(p, {}, .3)

    def test_blocked_write_timeout(self):
        p = self.start("time.sleep(10)")
        with self.assertRaisesRegex(TimeoutError, "write"):
            exchange(p, {"image": "X" * 2_000_000}, .3)

    def test_eof(self):
        p = self.start("sys.stdin.readline(); sys.stdout.write('{')")
        with self.assertRaises(EOFError):
            exchange(p, {}, 3)

    def test_invalid_replies(self):
        for line in ("not JSON", "[]", '{"v":NaN}', "X" * 65536):
            with self.subTest(reply=line[:16]):
                p = self.start(f"sys.stdin.readline(); print({line!r})")
                with self.assertRaises(ValueError):
                    exchange(p, {}, 3)
