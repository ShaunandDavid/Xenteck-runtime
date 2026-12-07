"""Deterministically assemble one inert, source-pinned test wheel as data."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile, ZipInfo

PROJECT = "xenteck-wheel-probe"
MODULE = "xenteck_wheel_probe"
VERSION = "0.0.1"
NAME = f"{MODULE}-{VERSION}-py3-none-any.whl"
DIST = f"{MODULE}-{VERSION}.dist-info"
VALUE = "xenteck offline dependency evidence"
SOURCE = b'VERSION = "0.0.1"\nVALUE = "xenteck offline dependency evidence"\n'
EXPECTED_SHA256 = "9e814e2c68652bf317a8903b50cb43af81d111019a4c0e2bba8e31999dca2410"


def assemble():
    return _assemble(PROJECT, MODULE, VERSION, SOURCE)


def _assemble(project, module, version, source, *, requirement=""):
    dist = f"{module}-{version}.dist-info"
    entries = {
        f"{module}/__init__.py": source,
        f"{dist}/METADATA": (
            f"Metadata-Version: 2.1\nName: {project}\nVersion: {version}\n"
            + (f"Requires-Dist: {requirement}\n" if requirement else "")
            + "Summary: Inert local pip installation fixture\n\n"
        ).encode("ascii"),
        f"{dist}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: xenteck-wheel-fixture\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    record = f"{dist}/RECORD"
    lines = []
    for name, data in sorted(entries.items()):
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")
        lines.append(f"{name},sha256={digest},{len(data)}\n")
    entries[record] = ("".join(lines) + f"{record},,\n").encode("ascii")
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(entries.items()):
            info = ZipInfo(name, (2024, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return output.getvalue()


def checked_wheel():
    wheel = assemble()
    if sha256(wheel).hexdigest() != EXPECTED_SHA256:
        raise ValueError("fixed wheel hash changed")
    return wheel
