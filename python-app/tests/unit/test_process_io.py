import os
import sys
from types import SimpleNamespace

import psutil
import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS process counters")
def test_macos_disk_counters_include_process_writes(tmp_path) -> None:
    from sportsneurd.application.process_io import read_process_disk_io

    process = psutil.Process()
    before = read_process_disk_io(process)
    with (tmp_path / "io-test").open("wb") as file:
        file.write(b"x" * (1024 * 1024))
        file.flush()
        os.fsync(file.fileno())
    after = read_process_disk_io(process)

    assert before is not None
    assert after is not None
    assert after[1] > before[1]


def test_other_platforms_use_process_counters(monkeypatch) -> None:
    from sportsneurd.application.process_io import read_process_disk_io

    monkeypatch.setattr(sys, "platform", "linux")
    process = SimpleNamespace(
        io_counters=lambda: SimpleNamespace(read_bytes=120, write_bytes=340)
    )

    assert read_process_disk_io(process) == (120, 340)


def test_unsupported_platform_reports_unavailable(monkeypatch) -> None:
    from sportsneurd.application.process_io import read_process_disk_io

    monkeypatch.setattr(sys, "platform", "unsupported")
    assert read_process_disk_io(SimpleNamespace()) is None
