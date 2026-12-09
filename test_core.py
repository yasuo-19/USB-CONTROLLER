import asyncio as a
import unittest
from unittest.mock import patch
from core import share, invitation, import_request

class Sessions(unittest.IsolatedAsyncioTestCase):
    async def test_authorization_and_revoke(self):
        changes = []
        ready = a.Event()
        code = invitation()
        async def echo(r,w):
            self.assertEqual(await r.readexactly(40),import_request("1-2"))
            w.write(await r.readexactly(4))
            await w.drain()
            await r.read()
            w.close()
        backend = await a.start_server(echo,"127.0.0.1",3240)
        session = a.create_task(share("1-2",code,None,"127.0.0.1",lambda:changes.append("bind"),lambda:changes.append("release"),lambda _:ready.set()))
        try:
            await a.wait_for(ready.wait(),2)
            async def connect(token):
                r,w = await a.open_connection("127.0.0.1",8324)
                w.write(token.encode()+b"\n")
                return r,w
            r,w = await connect("x"*len(code))
            self.assertEqual(await r.read(),b"")
            w.close()
            self.assertFalse(changes)
            r,w = await connect(code)
            self.assertEqual(await r.readline(),b"1-2\n")
            w.write(import_request("1-2")+b"ping")
            self.assertEqual(await r.readexactly(4),b"ping")
            other,out = await connect(code)
            self.assertEqual(await other.read(),b"")
            out.close()
            await a.sleep(0.05)
            session.cancel()
            await a.gather(session,return_exceptions=True)
            self.assertEqual(await r.read(),b"")
            w.close()
            self.assertEqual(changes,["bind","release"])
        finally:
            session.cancel()
            backend.close()
            await backend.wait_closed()

    def test_device_validation(self):
        for bus in ["", "1-2\0", "--help", "1-"+"0"*33]:
            with self.assertRaises(ValueError):
                import_request(bus)
