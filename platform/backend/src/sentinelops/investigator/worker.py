import asyncio
import logging
import signal

from sentinelops.database import SessionLocal, engine
from sentinelops.investigations.jobs import LeaseLost, RunStore, claim_run
from sentinelops.investigator.service import investigate

logger = logging.getLogger(__name__)


async def process_one(sessions=SessionLocal, runner=investigate):
    run = await claim_run(sessions)
    if run is None:
        return False
    store = RunStore(sessions, run.id, run.worker_token)

    async def keep_alive():
        while True:
            await asyncio.sleep(15)
            await store.heartbeat()

    heartbeat = asyncio.create_task(keep_alive())
    work = asyncio.create_task(runner(run.input_snapshot, store))
    try:
        done, _ = await asyncio.wait(
            [work, heartbeat], return_when=asyncio.FIRST_COMPLETED
        )
        if heartbeat in done:
            await heartbeat
        result = await work
        await store.finish(**result)
    except LeaseLost:
        logger.warning("Investigation lease expired: %s", run.id)
    except asyncio.CancelledError:
        try:
            await store.finish(
                error={
                    "type": "worker_interrupted",
                    "message": "Worker stopped; start another run to retry.",
                }
            )
        except LeaseLost:
            pass
        raise
    except Exception as exc:
        logger.error("Investigation %s failed (%s)", run.id, type(exc).__name__)
        try:
            await store.finish(
                error={
                    "type": type(exc).__name__,
                    "message": "Investigation failed; collected evidence has been retained.",
                }
            )
        except LeaseLost:
            pass
    finally:
        work.cancel()
        heartbeat.cancel()
        await asyncio.gather(work, heartbeat, return_exceptions=True)
    return True


async def main():
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)
    try:
        while not stopping.is_set():
            job = asyncio.create_task(process_one())
            stop = asyncio.create_task(stopping.wait())
            try:
                done, _ = await asyncio.wait(
                    [job, stop], return_when=asyncio.FIRST_COMPLETED
                )
                if stop in done:
                    job.cancel()
                worked = await job
                if not worked:
                    try:
                        await asyncio.wait_for(stopping.wait(), timeout=2)
                    except TimeoutError:
                        pass
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Worker database operation failed")
                try:
                    await asyncio.wait_for(stopping.wait(), timeout=2)
                except TimeoutError:
                    pass
            finally:
                stop.cancel()
                await asyncio.gather(stop, return_exceptions=True)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
