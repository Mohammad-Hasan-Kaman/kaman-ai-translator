#!/usr/bin/env python3
"""Fake Aether core for the translator tunnel tests (offline).

Parses the same flags the real Aether takes (--bind, --http-proxy) and
serves a minimal HTTP CONNECT proxy on the --http-proxy port, plus a
plain TCP listener on the --bind port. Plain-HTTP targets are forwarded
as absolute-URI requests; HTTPS targets go through CONNECT. Anything
else is ignored. Stdlib only; killed with SIGTERM like the real binary.
"""
import socket
import sys
import threading


def parse_args(argv):
    out = {}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--bind", "--http-proxy") and i + 1 < len(argv):
            out[arg] = argv[i + 1]
            i += 2
        else:
            i += 1
    return out


def split_host_port(addr, default_port=80):
    host, sep, port = addr.rpartition(":")
    if not sep:
        return addr, default_port
    try:
        return host, int(port)
    except ValueError:
        return host, default_port


def relay(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle_http(client, addr):
    try:
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 65536:
            chunk = client.recv(4096)
            if not chunk:
                return
            head += chunk
        line, _, rest = head.partition(b"\r\n")
        parts = line.decode("iso-8859-1", "replace").split(" ")
        if len(parts) < 2:
            return
        method, target = parts[0], parts[1]
        if method == "CONNECT":
            host, port = split_host_port(target, 443)
            upstream = socket.create_connection((host, port), timeout=10)
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            t1 = threading.Thread(target=relay, args=(client, upstream),
                                  daemon=True)
            t2 = threading.Thread(target=relay, args=(upstream, client),
                                  daemon=True)
            t1.start()
            t2.start()
            t1.join()
            t2.join()
            upstream.close()
            return
        # Absolute-URI request (plain HTTP through the proxy).
        if target.startswith("http://") or target.startswith("https://"):
            scheme, _, rest_uri = target.partition("://")
            hostport, _, path = rest_uri.partition("/")
            host, port = split_host_port(hostport,
                                         443 if scheme == "https" else 80)
            upstream = socket.create_connection((host, port), timeout=10)
            new_line = f"{method} /{path} {parts[2] if len(parts) > 2 else 'HTTP/1.1'}\r\n"
            upstream.sendall(new_line.encode("iso-8859-1") + rest)
            t1 = threading.Thread(target=relay, args=(upstream, client),
                                  daemon=True)
            t1.start()
            t1.join()
            upstream.close()
    except OSError:
        pass
    finally:
        try:
            client.close()
        except OSError:
            pass


def serve_forever(listener, handler):
    while True:
        try:
            conn, addr = listener.accept()
        except OSError:
            return
        threading.Thread(target=handler, args=(conn, addr),
                         daemon=True).start()


def bind(addr):
    host, port = split_host_port(addr, 0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(64)
    return sock


def main():
    args = parse_args(sys.argv[1:])
    listeners = []
    proxy_listener = None
    if "--bind" in args:
        listeners.append(bind(args["--bind"]))
    if "--http-proxy" in args:
        proxy_listener = bind(args["--http-proxy"])
        listeners.append(proxy_listener)
        threading.Thread(target=serve_forever,
                         args=(proxy_listener, handle_http),
                         daemon=True).start()
    # The --bind listener only proves the SOCKS port is held; accept and
    # drop connections on it.
    for listener in listeners:
        if listener is proxy_listener:
            continue
        threading.Thread(target=serve_forever,
                         args=(listener, lambda c, a: c.close()),
                         daemon=True).start()
    print("fake-aether listening", flush=True)
    try:
        while True:
            threading.Event().wait(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
