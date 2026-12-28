"""CampusShare client (reference version).

Run:  python campusshare_client.py <server-ip> [port]
Then type:  list | upload <path> | download <name> | quit
"""
import hashlib
import os
import socket
import sys
import time

CHUNK = 64 * 1024
HOST = sys.argv[1] if len(sys.argv) > 1 else None
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 5003
DOWNLOADS = "downloads"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def progress(done, total, start):
    pct = 100 * done / total if total else 100
    speed = done / (time.time() - start + 1e-9) / 1e6
    print(f"\r  {pct:5.1f}%  {done/1e6:8.2f} / {total/1e6:.2f} MB  {speed:6.2f} MB/s", end="", flush=True)


class Session:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.settimeout(30)
        self.rfile = self.sock.makefile("rb")

    def send_line(self, text):
        self.sock.sendall((text + "\n").encode())

    def read_line(self):
        line = self.rfile.readline()
        if not line:
            raise ConnectionError("server closed the connection")
        return line.decode(errors="replace").strip()

    def hello(self):
        self.send_line("HELLO|" + socket.gethostname())
        return self.read_line()

    def list_files(self):
        self.send_line("LIST")
        head = self.read_line().split("|")
        if head[0] != "FILES":
            print("  Server said:", "|".join(head))
            return
        n = int(head[1])
        print(f"  {n} file(s) on server")
        for _ in range(n):
            name, size = self.read_line().split("|")
            print(f"   - {name}  ({int(size)/1e6:.2f} MB)")

    def upload(self, path):
        if not os.path.isfile(path):
            print("  File not found:", path)
            return
        name, size, digest = os.path.basename(path), os.path.getsize(path), sha256_of(path)
        self.send_line(f"UPLOAD|{name}|{size}|{digest}")
        reply = self.read_line()
        if reply != "READY":
            print("  Server said:", reply)
            return
        start, sent = time.time(), 0
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(CHUNK), b""):
                self.sock.sendall(block)
                sent += len(block)
                progress(sent, size, start)
        print()
        result = self.read_line()
        secs = time.time() - start
        print(f"  {result}   ({secs:.2f} s, {size/1e6/max(secs,1e-9):.2f} MB/s)")

    def download(self, name):
        self.send_line(f"DOWNLOAD|{name}")
        head = self.read_line().split("|")
        if head[0] != "FILE":
            print("  Server said:", "|".join(head))
            return
        fname, size, want = head[1], int(head[2]), head[3]
        os.makedirs(DOWNLOADS, exist_ok=True)
        out = os.path.join(DOWNLOADS, fname)
        h, got, start = hashlib.sha256(), 0, time.time()
        with open(out, "wb") as f:
            while got < size:
                data = self.rfile.read(min(CHUNK, size - got))
                if not data:
                    raise ConnectionError("connection lost during download")
                f.write(data)
                h.update(data)
                got += len(data)
                progress(got, size, start)
        print()
        secs = time.time() - start
        ok = h.hexdigest() == want
        print(f"  {'Integrity OK (SHA-256 matches)' if ok else 'HASH MISMATCH - file is damaged'}"
              f"   ({secs:.2f} s, {size/1e6/max(secs,1e-9):.2f} MB/s) saved to {out}")

    def close(self):
        try:
            self.send_line("BYE")
        except OSError:
            pass
        self.sock.close()


def main():
    if not HOST:
        print("Usage: python campusshare_client.py <server-ip> [port]")
        sys.exit(1)
    try:
        s = Session(HOST, PORT)
    except (ConnectionRefusedError, socket.timeout, OSError) as e:
        print(f"Server unreachable at {HOST}:{PORT} ({e}). Is the server running and the port allowed in the firewall?")
        sys.exit(1)
    print("Connected.", s.hello())
    print("Commands: list | upload <path> | download <name> | quit")
    try:
        while True:
            try:
                cmd = input("campusshare> ").strip()
            except EOFError:
                break
            if not cmd:
                continue
            word, _, arg = cmd.partition(" ")
            word, arg = word.lower(), arg.strip().strip('"')
            if word == "list":
                s.list_files()
            elif word == "upload" and arg:
                s.upload(arg)
            elif word == "download" and arg:
                s.download(arg)
            elif word in ("quit", "exit"):
                break
            else:
                print("  Unknown command. Use: list | upload <path> | download <name> | quit")
    except (ConnectionError, socket.timeout, OSError) as e:
        print(f"\nConnection problem: {e}")
    finally:
        s.close()
        print("Bye.")


if __name__ == "__main__":
    main()
