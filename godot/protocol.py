import collections
import json
import queue
import socket
import threading


class Connection:
    def __init__(self, port, protocol):
        self.protocol = protocol
        self.peer = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.peer.settimeout(None)
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.pending = {}
        self.events = collections.deque(maxlen=1000)
        self.dropped = 0
        self.sequence = 0
        self.closed = False
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def send(self, message):
        body = json.dumps(message).encode()
        frame = f"Content-Length: {len(body)}\r\n\r\n".encode() + body
        with self.write_lock:
            self.peer.sendall(frame)

    def read(self):
        buffer = bytearray()
        try:
            while True:
                boundary = buffer.find(b"\r\n\r\n")
                if boundary < 0:
                    chunk = self.peer.recv(65536)
                    if not chunk:
                        raise EOFError("Native protocol disconnected")
                    buffer.extend(chunk)
                    if len(buffer) > 32000000:
                        raise ValueError("Native protocol frame is too large")
                    continue
                headers = buffer[:boundary].decode("ascii")
                sizes = [int(line.split(":", 1)[1].strip()) for line in headers.split("\r\n") if line.lower().startswith("content-length:")]
                if len(sizes) != 1 or not 0 <= sizes[0] <= 30000000:
                    raise ValueError("Invalid native protocol length")
                length = sizes[0]
                end = boundary + 4 + length
                if len(buffer) < end:
                    chunk = self.peer.recv(min(65536, end - len(buffer)))
                    if not chunk:
                        raise EOFError("Native protocol disconnected mid-frame")
                    buffer.extend(chunk)
                    continue
                message = json.loads(buffer[boundary + 4:end])
                del buffer[:end]
                request_id = message.get("request_seq") if self.protocol == "dap" and message.get("type") == "response" else message.get("id") if "method" not in message else None
                with self.state_lock:
                    pending = self.pending.get(request_id)
                    if pending is not None:
                        pending.put(message)
                    else:
                        if len(self.events) == self.events.maxlen:
                            self.dropped += 1
                        self.events.append(message)
                if message.get("type") == "request":
                    self.send({"seq": 0, "type": "response", "request_seq": message["seq"], "command": message["command"], "success": False, "message": "Reverse requests are not supported"})
                elif "method" in message and "id" in message:
                    self.send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Client method not supported"}})
        except (OSError, EOFError, ValueError, KeyError) as error:
            with self.state_lock:
                self.closed = True
                for pending in self.pending.values():
                    pending.put(RuntimeError(str(error)))

    def start(self, method, arguments):
        with self.state_lock:
            if self.closed:
                raise RuntimeError("Native protocol connection is closed")
            if len(self.pending) >= 128:
                raise ValueError("Read pending native responses before sending more requests")
            self.sequence += 1
            request_id = self.sequence
            self.pending[request_id] = queue.Queue()
        if self.protocol == "dap":
            self.send({"seq": request_id, "type": "request", "command": method, "arguments": arguments})
        else:
            self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": arguments})
        return request_id

    def response(self, request_id, timeout=0):
        with self.state_lock:
            responses = self.pending.get(request_id)
        if responses is None:
            raise ValueError("Unknown pending native request")
        try:
            response = responses.get(timeout=timeout)
        except queue.Empty:
            return {"request_id": request_id, "pending": True}
        with self.state_lock:
            self.pending.pop(request_id, None)
        if isinstance(response, Exception):
            raise response
        if response.get("success") is False or "error" in response:
            raise RuntimeError(json.dumps(response))
        return response

    def request(self, method, arguments, timeout=15):
        with self.lock:
            request_id = self.start(method, arguments)
            response = self.response(request_id, timeout)
            if response.get("pending"):
                raise TimeoutError(f"Native request {request_id} is still pending; read its response before replaying an action")
            return response

    def notifications(self):
        with self.state_lock:
            events = list(self.events)
            self.events.clear()
            dropped, self.dropped = self.dropped, 0
        return {"events": events, "dropped": dropped, "pending_requests": list(self.pending)}

    def close(self):
        try:
            self.peer.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.peer.close()
        self.reader.join(timeout=3)
