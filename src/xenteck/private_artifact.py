"""Publish complete private bytes without overwriting an existing path."""
import os
import tempfile


def publish(target, data):
    fd, temp = tempfile.mkstemp(prefix=".xenteck-artifact-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, target, follow_symlinks=False)
    finally:
        os.unlink(temp)
