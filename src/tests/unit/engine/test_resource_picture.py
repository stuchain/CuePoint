"""The engine's threads and memory for a report (PYTHON-1Q)."""

from types import SimpleNamespace

from cuepoint.engine import resource_picture as rp


def _threads(*names):
    return [SimpleNamespace(name=name) for name in names]


def test_request_threads_count_as_one_group_largest_first():
    picture = rp.thread_picture(
        _threads(
            "MainThread",
            "Thread-12 (process_request_thread)",
            "Thread-13 (process_request_thread)",
            "Thread-14 (process_request_thread)",
            "job-worker-1",
            "job-worker-2",
        )
    )
    assert picture["thread_count"] == 6
    assert (
        picture["thread_groups"]
        == "process_request_thread x3, job-worker x2, MainThread x1"
    )


def test_memory_is_given_in_mb_and_left_out_when_unknown():
    full = rp.resource_picture(
        threads=_threads("MainThread"), memory=lambda: (16 * rp.MB * 1024, 300 * rp.MB)
    )
    assert full["system_total_mb"] == 16384
    assert full["system_free_mb"] == 300
    bare = rp.resource_picture(threads=_threads("MainThread"), memory=lambda: None)
    assert "system_free_mb" not in bare


def test_never_raises():
    def broken():
        raise OSError("no")

    picture = rp.resource_picture(threads=_threads("MainThread"), memory=broken)
    assert picture["thread_count"] == 1


def test_reads_this_computers_memory_on_linux_and_windows():
    import sys

    found = rp.system_memory()
    if sys.platform == "win32" or sys.platform.startswith("linux"):
        assert found is not None and found[0] >= found[1] > 0
