"""The program's own use of the computer (user rule, 2026-12-14): every thread but two cores' worth, and long jobs slow
down while processor, memory or card memory is past 85% in use."""
import os

import pytest

from rcsrange import gpu, limits


def test_two_whole_cores_are_left_free(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 28)
    monkeypatch.setattr(limits, "physical_cores", lambda: 20)            # this machine: two threads on some cores
    assert limits.max_workers() == 24
    monkeypatch.setattr(limits, "physical_cores", lambda: 28)
    assert limits.max_workers() == 26
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(limits, "physical_cores", lambda: 2)
    assert limits.max_workers() == 1


def test_thread_pools_are_sized_unless_already_set():
    env = limits.set_thread_env({"OMP_NUM_THREADS": "3"})
    assert env["OMP_NUM_THREADS"] == "3"
    assert env["RAYON_NUM_THREADS"] == env["MKL_NUM_THREADS"] == str(limits.max_workers())


def test_loads_can_be_read():
    limits.cpu()
    assert 0 < limits.ram_used() < 1
    c = limits.cpu()
    assert c is None or 0 <= c <= 1
    d = gpu.device()
    if d is not None and os.name == "nt":
        v = limits.vram_used(d.global_mem_size)
        assert v is not None and 0 < v < 1


def test_a_long_job_waits_while_the_computer_is_too_busy(monkeypatch):
    loads = iter([("processor", .95), ("processor", .9), ("memory", .5)])
    monkeypatch.setattr(limits, "busiest", lambda card_memory=None: next(loads))
    monkeypatch.setattr(limits.time, "sleep", lambda s: None)
    limits._last_breath[0] = -1e9
    assert limits.breathe(None) == .5                                    # no stop button (None) is allowed; two waits of a quarter second, then on
    monkeypatch.setattr(limits, "busiest", lambda card_memory=None: ("memory", .5))
    assert limits.breathe() == 0                                         # checked at most once a second
    limits._last_breath[0] = -1e9
    assert limits.breathe() == 0
    limits._last_breath[0] = -1e9
    monkeypatch.setattr(limits, "busiest", lambda card_memory=None: ("memory", .99))
    assert limits.breathe(stop=lambda: True) == 0                       # a stopped job does not wait


def test_work_is_shared_out_while_there_is_room():
    import threading
    import time
    from rcsrange.const import Cancelled
    made, most, live, lock = [], [0], [0], threading.Lock()

    def work(state, i):
        with lock:
            live[0] += 1
            most[0] = max(most[0], live[0])
        time.sleep(.01)
        with lock:
            live[0] -= 1
        return i * i
    go = lambda **k: limits.share_out(work, 200, lambda: made.append(1), every=.05, **k)
    assert go(most=6, load=lambda: .1) == [i * i for i in range(200)]
    assert 2 <= most[0] <= 6 and len(made) >= most[0]            # more at once while the computer has room, each with its own state
    most[0] = 0
    go(most=6, load=lambda: .95)
    assert most[0] == 1                                          # none added to a busy computer

    def cancel(x):
        if x > .1:
            raise Cancelled
    with pytest.raises(Cancelled):
        go(most=6, load=lambda: .1, progress=cancel)
    assert live[0] == 0                                          # nothing left running
    with pytest.raises(ZeroDivisionError):
        limits.share_out(lambda s, i: 1 / (i - 5), 20)
    assert limits.share_out(work, 0) == []
