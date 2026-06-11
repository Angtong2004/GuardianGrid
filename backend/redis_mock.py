# backend/redis_mock.py
"""
Lightweight Redis RESP mock server on port 6379.
Enables running GuardianGrid locally without a real Redis instance.
Supports:
  - Basic key operations: GET, SET, SETEX, DEL, TTL, EXPIRE, INCR, INCRBY, DECR, DECRBY, EXISTS, KEYS
  - Pub/Sub: SUBSCRIBE, UNSUBSCRIBE, PUBLISH
  - Transactions: MULTI, EXEC, DISCARD
  - Key Expiration + Expiry Events (__keyevent@0__:expired keyspace notification)
"""

import asyncio
import time

# Global keyspace and expirations
# key -> (value, expiry_timestamp)  (expiry_timestamp=None means no expiration)
db = {}
subscribers = {}  # channel -> set of client handlers

# Helper to format RESP responses
def encode_resp(val):
    if val is None:
        return b"$-1\r\n"
    elif isinstance(val, str):
        b_val = val.encode('utf-8')
        return f"${len(b_val)}\r\n".encode('utf-8') + b_val + b"\r\n"
    elif isinstance(val, bytes):
        return f"${len(val)}\r\n".encode('utf-8') + val + b"\r\n"
    elif isinstance(val, int):
        return f":{val}\r\n".encode('utf-8')
    elif isinstance(val, float):
        return encode_resp(str(val))
    elif isinstance(val, list):
        parts = [f"*{len(val)}\r\n".encode('utf-8')]
        for item in val:
            parts.append(encode_resp(item))
        return b"".join(parts)
    elif isinstance(val, Exception):
        return f"-ERR {str(val)}\r\n".encode('utf-8')
    else:
        return f"+{str(val)}\r\n".encode('utf-8')


async def publish_message(channel, message):
    """Publish a pub/sub message to all subscribers of a channel."""
    if channel in subscribers:
        dead_subs = []
        payload = encode_resp(["message", channel, message])
        for writer in subscribers[channel]:
            try:
                writer.write(payload)
                await writer.drain()
            except Exception:
                dead_subs.append(writer)
        for dead in dead_subs:
            subscribers[channel].discard(dead)


async def expire_keys_loop():
    """Background task to delete expired keys and publish keyevent expiry notifications."""
    while True:
        await asyncio.sleep(0.1)
        now = time.time()
        expired_keys = []
        
        # Identify expired keys
        for key, (val, expiry) in list(db.items()):
            if expiry is not None and now >= expiry:
                expired_keys.append(key)
                if key in db:
                    del db[key]
        
        # Publish notifications for expired keys
        for key in expired_keys:
            print(f"[RedisMock] Key expired: {key}")
            await publish_message("__keyevent@0__:expired", key)


class ClientSession:
    def __init__(self, writer):
        self.writer = writer
        self.subscribed_channels = set()
        self.in_transaction = False
        self.transaction_queue = []

    def close(self):
        for channel in list(self.subscribed_channels):
            if channel in subscribers:
                subscribers[channel].discard(self.writer)


async def handle_client(reader, writer):
    session = ClientSession(writer)
    addr = writer.get_extra_info('peername')
    print(f"[RedisMock] Connection from {addr}")

    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            
            line = line.strip()
            if not line.startswith(b'*'):
                if line.upper() == b'PING':
                    writer.write(b"+PONG\r\n")
                    await writer.drain()
                continue

            try:
                num_args = int(line[1:])
            except ValueError:
                writer.write(encode_resp(ValueError("Invalid RESP array length")))
                await writer.drain()
                continue

            args = []
            for _ in range(num_args):
                len_line = await reader.readline()
                if not len_line or not len_line.startswith(b'$'):
                    break
                try:
                    arg_len = int(len_line.strip()[1:])
                except ValueError:
                    break
                data = await reader.readexactly(arg_len + 2)
                args.append(data[:-2])

            if len(args) == 0:
                continue

            cmd = args[0].decode('utf-8').upper()
            cmd_args = args[1:]

            if session.in_transaction and cmd not in ("EXEC", "DISCARD", "MULTI"):
                session.transaction_queue.append((cmd, cmd_args))
                writer.write(b"+QUEUED\r\n")
                await writer.drain()
                continue

            response = await execute_command(cmd, cmd_args, session)
            if response is not None:
                writer.write(response)
                await writer.drain()

    except asyncio.IncompleteReadError:
        pass
    except Exception as e:
        print(f"[RedisMock] Error handling client {addr}: {e}")
    finally:
        session.close()
        writer.close()
        await writer.wait_closed()
        print(f"[RedisMock] Disconnected: {addr}")


async def execute_command(cmd, args, session):
    global db
    now = time.time()

    def check_expiry(key):
        if key in db:
            val, expiry = db[key]
            if expiry is not None and now >= expiry:
                del db[key]
                asyncio.create_task(publish_message("__keyevent@0__:expired", key))

    if cmd == "PING":
        if args:
            return encode_resp(args[0].decode('utf-8'))
        return b"+PONG\r\n"

    elif cmd == "GET":
        if not args:
            return encode_resp(ValueError("wrong number of arguments for 'get' command"))
        key = args[0].decode('utf-8')
        check_expiry(key)
        if key in db:
            return encode_resp(db[key][0])
        return encode_resp(None)

    elif cmd == "SET":
        if len(args) < 2:
            return encode_resp(ValueError("wrong number of arguments for 'set' command"))
        key = args[0].decode('utf-8')
        val = args[1].decode('utf-8')
        db[key] = (val, None)
        return b"+OK\r\n"

    elif cmd == "SETEX":
        if len(args) < 3:
            return encode_resp(ValueError("wrong number of arguments for 'setex' command"))
        key = args[0].decode('utf-8')
        seconds = int(args[1].decode('utf-8'))
        val = args[2].decode('utf-8')
        db[key] = (val, now + seconds)
        return b"+OK\r\n"

    elif cmd == "DEL":
        if not args:
            return encode_resp(ValueError("wrong number of arguments for 'del' command"))
        count = 0
        for arg in args:
            key = arg.decode('utf-8')
            check_expiry(key)
            if key in db:
                del db[key]
                count += 1
        return encode_resp(count)

    elif cmd == "EXPIRE":
        if len(args) < 2:
            return encode_resp(ValueError("wrong number of arguments for 'expire' command"))
        key = args[0].decode('utf-8')
        seconds = int(args[1].decode('utf-8'))
        check_expiry(key)
        if key in db:
            val, _ = db[key]
            db[key] = (val, now + seconds)
            return encode_resp(1)
        return encode_resp(0)

    elif cmd == "TTL":
        if not args:
            return encode_resp(ValueError("wrong number of arguments for 'ttl' command"))
        key = args[0].decode('utf-8')
        check_expiry(key)
        if key not in db:
            return encode_resp(-2)
        _, expiry = db[key]
        if expiry is None:
            return encode_resp(-1)
        remaining = int(round(expiry - now))
        return encode_resp(max(0, remaining))

    elif cmd in ("INCR", "INCRBY"):
        if not args:
            return encode_resp(ValueError("wrong number of arguments for command"))
        key = args[0].decode('utf-8')
        by = 1
        if cmd == "INCRBY" and len(args) > 1:
            try:
                by = int(args[1].decode('utf-8'))
            except ValueError:
                return encode_resp(ValueError("value is not an integer or out of range"))
        check_expiry(key)
        val = 0
        if key in db:
            try:
                val = int(db[key][0])
            except ValueError:
                return encode_resp(ValueError("value is not an integer or out of range"))
        val += by
        db[key] = (str(val), None)
        return encode_resp(val)

    elif cmd in ("DECR", "DECRBY"):
        if not args:
            return encode_resp(ValueError("wrong number of arguments for command"))
        key = args[0].decode('utf-8')
        by = 1
        if cmd == "DECRBY" and len(args) > 1:
            try:
                by = int(args[1].decode('utf-8'))
            except ValueError:
                return encode_resp(ValueError("value is not an integer or out of range"))
        check_expiry(key)
        val = 0
        if key in db:
            try:
                val = int(db[key][0])
            except ValueError:
                return encode_resp(ValueError("value is not an integer or out of range"))
        val -= by
        db[key] = (str(val), None)
        return encode_resp(val)

    elif cmd == "EXISTS":
        if not args:
            return encode_resp(0)
        count = 0
        for arg in args:
            key = arg.decode('utf-8')
            check_expiry(key)
            if key in db:
                count += 1
        return encode_resp(count)

    elif cmd == "KEYS":
        keys = []
        for key in db.keys():
            check_expiry(key)
            if key in db:
                keys.append(key)
        return encode_resp(keys)

    elif cmd == "SUBSCRIBE":
        if not args:
            return encode_resp(ValueError("wrong number of arguments for 'subscribe' command"))
        responses = []
        for arg in args:
            channel = arg.decode('utf-8')
            session.subscribed_channels.add(channel)
            if channel not in subscribers:
                subscribers[channel] = set()
            subscribers[channel].add(session.writer)
            responses.append(encode_resp(["subscribe", channel, len(session.subscribed_channels)]))
        return b"".join(responses)

    elif cmd == "UNSUBSCRIBE":
        channels_to_unsub = [arg.decode('utf-8') for arg in args] if args else list(session.subscribed_channels)
        responses = []
        for channel in channels_to_unsub:
            session.subscribed_channels.discard(channel)
            if channel in subscribers:
                subscribers[channel].discard(session.writer)
            responses.append(encode_resp(["unsubscribe", channel, len(session.subscribed_channels)]))
        return b"".join(responses)

    elif cmd == "PUBLISH":
        if len(args) < 2:
            return encode_resp(ValueError("wrong number of arguments for 'publish' command"))
        channel = args[0].decode('utf-8')
        message = args[1].decode('utf-8')
        count = len(subscribers.get(channel, []))
        await publish_message(channel, message)
        return encode_resp(count)

    elif cmd == "MULTI":
        session.in_transaction = True
        session.transaction_queue = []
        return b"+OK\r\n"

    elif cmd == "EXEC":
        if not session.in_transaction:
            return encode_resp(ValueError("ERR EXEC without MULTI"))
        session.in_transaction = False
        queue = session.transaction_queue
        session.transaction_queue = []
        
        results = []
        for q_cmd, q_args in queue:
            obj = await execute_command_obj(q_cmd, q_args, session)
            results.append(obj)
        return encode_resp(results)

    elif cmd == "DISCARD":
        if not session.in_transaction:
            return encode_resp(ValueError("ERR DISCARD without MULTI"))
        session.in_transaction = False
        session.transaction_queue = []
        return b"+OK\r\n"

    elif cmd == "INFO":
        info_str = "# Server\r\nredis_version:7.0.0\r\nredis_mode:standalone\r\nrole:master\r\n"
        return encode_resp(info_str)

    elif cmd in ("CONFIG", "CLIENT"):
        return b"+OK\r\n"

    else:
        return b"+OK\r\n"


async def execute_command_obj(cmd, args, session):
    global db
    now = time.time()
    
    def check_expiry(key):
        if key in db:
            val, expiry = db[key]
            if expiry is not None and now >= expiry:
                del db[key]
                asyncio.create_task(publish_message("__keyevent@0__:expired", key))

    if cmd == "PING":
        return "PONG"
    elif cmd == "GET":
        key = args[0].decode('utf-8') if args else ""
        check_expiry(key)
        return db[key][0] if key in db else None
    elif cmd == "SET":
        key = args[0].decode('utf-8') if args else ""
        val = args[1].decode('utf-8') if len(args) > 1 else ""
        db[key] = (val, None)
        return "OK"
    elif cmd == "SETEX":
        key = args[0].decode('utf-8') if args else ""
        seconds = int(args[1].decode('utf-8')) if len(args) > 1 else 0
        val = args[2].decode('utf-8') if len(args) > 2 else ""
        db[key] = (val, now + seconds)
        return "OK"
    elif cmd == "DEL":
        count = 0
        for arg in args:
            key = arg.decode('utf-8')
            check_expiry(key)
            if key in db:
                del db[key]
                count += 1
        return count
    elif cmd == "EXPIRE":
        key = args[0].decode('utf-8') if args else ""
        seconds = int(args[1].decode('utf-8')) if len(args) > 1 else 0
        check_expiry(key)
        if key in db:
            val, _ = db[key]
            db[key] = (val, now + seconds)
            return 1
        return 0
    elif cmd == "TTL":
        key = args[0].decode('utf-8') if args else ""
        check_expiry(key)
        if key not in db:
            return -2
        _, expiry = db[key]
        if expiry is None:
            return -1
        remaining = int(round(expiry - now))
        return max(0, remaining)
    elif cmd in ("INCR", "INCRBY"):
        key = args[0].decode('utf-8') if args else ""
        by = 1
        if cmd == "INCRBY" and len(args) > 1:
            by = int(args[1].decode('utf-8'))
        check_expiry(key)
        val = 0
        if key in db:
            try:
                val = int(db[key][0])
            except ValueError:
                return ValueError("value is not an integer or out of range")
        val += by
        db[key] = (str(val), None)
        return val
    elif cmd in ("DECR", "DECRBY"):
        key = args[0].decode('utf-8') if args else ""
        by = 1
        if cmd == "DECRBY" and len(args) > 1:
            by = int(args[1].decode('utf-8'))
        check_expiry(key)
        val = 0
        if key in db:
            try:
                val = int(db[key][0])
            except ValueError:
                return ValueError("value is not an integer or out of range")
        val -= by
        db[key] = (str(val), None)
        return val
    elif cmd == "EXISTS":
        count = 0
        for arg in args:
            key = arg.decode('utf-8')
            check_expiry(key)
            if key in db:
                count += 1
        return count
    else:
        return "OK"


async def main():
    asyncio.create_task(expire_keys_loop())
    server = await asyncio.start_server(handle_client, '127.0.0.1', 6379)
    addr = server.sockets[0].getsockname()
    print(f"[RedisMock] Server running on {addr}")

    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("[RedisMock] Shutting down...")
