import asyncio as a
import hmac
import re
import secrets
import ssl
import struct

IMPORT = struct.pack("!HHI", 0x111, 0x8003, 0)

def invitation():
    return secrets.token_urlsafe(18)

def import_request(bus):
    if not re.fullmatch(r"[0-9]+-[0-9]+", bus) or len(bus) >= 32:
        raise ValueError("Invalid USB bus")
    return IMPORT + bus.encode().ljust(32, b"\0")

async def bridge(left, right):
    async def pump(reader, writer):
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    tasks = [a.create_task(pump(left[0], right[1])), a.create_task(pump(right[0], left[1]))]
    try:
        done, _ = await a.wait(tasks, return_when=a.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        for writer in (left[1], right[1]):
            writer.close()
        await a.gather(*tasks, return_exceptions=True)

async def share(bus, code, ctx, host, bind, release, report):
    claimed = False
    finished = a.Event()
    peers = set()
    async def accept(r, w):
        nonlocal claimed
        task = a.current_task()
        peers.add(task)
        owner = False
        try:
            token = await a.wait_for(r.readexactly(len(code)+1), 8)
            if claimed or not hmac.compare_digest(token, (code+"\n").encode()):
                return
            claimed = owner = True
            w.write(bus.encode()+b"\n")
            await w.drain()
            request = await a.wait_for(r.readexactly(40), 25)
            if request != import_request(bus):
                raise ValueError("Unexpected device request")
            bind()
            backend = await a.wait_for(a.open_connection("127.0.0.1",3240), 5)
            backend[1].write(request)
            report("متصل • يمكنك إيقاف المشاركة")
            await a.wait_for(bridge((r,w),backend), 3600)
        except Exception as exc:
            if owner:
                report(str(exc))
        finally:
            w.close()
            peers.discard(task)
            if owner:
                finished.set()
    options = {"ssl": ctx, "ssl_handshake_timeout": 8} if ctx else {}
    server = await a.start_server(accept,host,8324,limit=256,**options)
    try:
        report("رمز الجلسة: "+code)
        try:
            await a.wait_for(finished.wait(),300)
        except TimeoutError:
            if claimed:
                await finished.wait()
    finally:
        server.close()
        active = list(peers)
        for task in active:
            task.cancel()
        await a.gather(*active,return_exceptions=True)
        release()
        await server.wait_closed()

async def attach(host, code, ctx, executable, report):
    remote = await a.wait_for(a.open_connection(host,8324,ssl=ctx,limit=256),10)
    worker = None
    server = None
    done = a.Event()
    async def accept(r,w):
        nonlocal worker
        if worker:
            w.close()
            return
        worker = a.current_task()
        try:
            report("جارٍ توصيل الجهاز")
            await bridge((r,w),remote)
        finally:
            done.set()
    try:
        remote[1].write(code.encode()+b"\n")
        bus = (await a.wait_for(remote[0].readline(),10)).decode().strip()
        import_request(bus)
        server = await a.start_server(accept,"127.0.0.1",3240)
        proc = await a.create_subprocess_exec(executable,"attach","-r","127.0.0.1","-b",bus)
        try:
            if await a.wait_for(proc.wait(),30):
                raise RuntimeError("تعذّر تركيب الجهاز")
            report("الجهاز متصل")
            await done.wait()
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    finally:
        if server:
            server.close()
        remote[1].close()
        if worker:
            worker.cancel()
            await a.gather(worker,return_exceptions=True)
        if server:
            await server.wait_closed()
