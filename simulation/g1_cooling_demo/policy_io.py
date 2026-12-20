"""One JSON line per observation and reply on a Linux policy's private pipes."""
import base64
import json
import math
import os
import selectors
import time

import numpy as np


MAX_REPLY = 64 * 1024


def encode_array(array):
    """Preserve dtype byte order and shape, with samples in C order."""
    a = np.asarray(array)
    if a.dtype.hasobject or a.dtype.fields is not None:
        raise TypeError("Policy arrays require a plain, non-object dtype")
    return dict(dtype=a.dtype.str, shape=list(a.shape),
                data=base64.b64encode(np.ascontiguousarray(a)).decode("ascii"))


def _invalid_constant(token):
    raise ValueError(f"Invalid JSON number: {token}")


def exchange(process, packet, timeout_s):
    """Own the binary pipes exclusively. A failed turn terminates the protocol.

    Both pipes stay nonblocking. The caller manages stderr and process cleanup.
    """
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("A positive finite policy timeout is required")
    deadline = time.monotonic() + timeout_s
    pending = memoryview((json.dumps(packet, separators=(",", ":"), allow_nan=False)
                          + "\n").encode("utf-8"))
    tx, rx = process.stdin.fileno(), process.stdout.fileno()
    os.set_blocking(tx, False)
    os.set_blocking(rx, False)
    reply = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(tx, selectors.EVENT_WRITE)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError("Policy request write timed out" if pending else
                                   "Policy reply timed out before newline")
            try:
                if pending:
                    pending = pending[os.write(tx, pending):]
                    if not pending:
                        selector.unregister(tx)
                        selector.register(rx, selectors.EVENT_READ)
                    continue
                chunk = os.read(rx, MAX_REPLY + 1 - len(reply))
            except BlockingIOError:
                continue
            except BrokenPipeError as exc:
                raise EOFError("Policy closed its input pipe") from exc
            if not chunk:
                raise EOFError("Policy stdout closed before a complete reply")
            reply.extend(chunk)
            if len(reply) > MAX_REPLY:
                raise ValueError("Policy reply exceeds 64 KiB")
            if b"\n" in chunk:
                if chunk.index(b"\n") != len(chunk) - 1:
                    raise ValueError("Expected one policy reply line")
                break
    result = json.loads(reply.decode("utf-8"), parse_constant=_invalid_constant)
    if not isinstance(result, dict):
        raise ValueError("Policy reply must be a JSON object")
    return result
