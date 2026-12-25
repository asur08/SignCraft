"""Heavy artwork work runs in its own short-lived process, with a time limit and a memory limit.

One very large or hostile file then fails on its own, instead of stopping the shop's app."""
import logging
import multiprocessing as mp
import threading

from ..errors import AppError

log = logging.getLogger(__name__)
SECONDS = 90
MEMORY = 2 * 1024 ** 3  # address space, so well above what a real job uses
_slots = threading.BoundedSemaphore(2)
_ctx = mp.get_context("forkserver") if "forkserver" in mp.get_all_start_methods() else None
if _ctx:
    _ctx.set_forkserver_preload(["app.engines.merge", "app.engines.proof", "app.engines.vectorize"])
TOO_HEAVY = "This file is too big or too complex to process. Make it simpler, or send fewer names at a time."


def _child(pipe, memory, func, args):
    try:
        if memory:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        pipe.send(("ok", func(*args)))
    except AppError as e:
        pipe.send(("refused", (e.message, e.status, e.code, e.data)))
    except MemoryError:
        pipe.send(("refused", (TOO_HEAVY, 413, "TOO_HEAVY", None)))
    except BaseException:
        log.exception("Artwork processing failed")
        pipe.send(("failed", None))


def heavy(func, *args):
    """func(*args) in a child process. func must be a module-level function, args and result picklable."""
    if not _ctx:  # Windows, used for development only
        return func(*args)
    if not _slots.acquire(timeout=SECONDS):
        raise AppError("The app is busy with other artwork. Try again in a minute.", 503, "BUSY")
    try:
        here, there = _ctx.Pipe(duplex=False)
        child = _ctx.Process(target=_child, args=(there, MEMORY, func, args), daemon=True)
        child.start()
        there.close()
        try:
            if not here.poll(SECONDS):
                raise AppError(TOO_HEAVY, 413, "TOO_HEAVY")
            kind, value = here.recv()
        except EOFError:  # the child was killed, most likely for using too much memory
            raise AppError(TOO_HEAVY, 413, "TOO_HEAVY")
        finally:
            if child.is_alive():
                child.join(1)
                if child.is_alive():
                    child.kill()
                    child.join()
            here.close()
    finally:
        _slots.release()
    if kind == "ok":
        return value
    if kind == "refused":
        raise AppError(*value)
    raise RuntimeError("Artwork processing failed; see the log above")
