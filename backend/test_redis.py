# backend/test_redis.py
import redis
import time
import threading

def listen_expirations():
    r_sub = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
    pubsub = r_sub.pubsub()
    pubsub.subscribe('__keyevent@0__:expired')
    print("[TestClient] Subscribed to __keyevent@0__:expired")
    
    for message in pubsub.listen():
        if message['type'] == 'message':
            print(f"[TestClient] Received expiry event: {message['data']}")
            break

def main():
    r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
    
    # 1. Test basic GET/SET
    print("[TestClient] Setting key 'foo' -> 'bar'")
    r.set('foo', 'bar')
    val = r.get('foo')
    print(f"[TestClient] Got key 'foo': {val} (Expected: bar)")
    assert val == 'bar'

    # 2. Test INCR
    print("[TestClient] Testing INCR key 'counter'")
    r.delete('counter')
    c1 = r.incr('counter')
    c2 = r.incr('counter')
    print(f"[TestClient] Counter value after 2 increments: {c2} (Expected: 2)")
    assert c2 == 2

    # 3. Test Pub/Sub Key Expiry Event
    # Start subscription listener thread
    t = threading.Thread(target=listen_expirations, daemon=True)
    t.start()
    time.sleep(0.5)

    print("[TestClient] Setting key 'temp_key' with 1s TTL")
    r.setex('temp_key', 1, 'expires_soon')
    
    # Wait for expiry event
    time.sleep(2.0)
    print("[TestClient] Test completed successfully!")

if __name__ == "__main__":
    main()
