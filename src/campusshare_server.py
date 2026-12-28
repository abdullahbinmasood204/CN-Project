"""CampusShare server - multi-client TCP file transfer (reference version).

Run:  python campusshare_server.py            (listens on 0.0.0.0:5003)
      python campusshare_server.py 5003 files (port, storage folder)

Protocol (text header line ending in \\n, then raw bytes if needed):
  HELLO|name                      -> OK|welcome
  LIST                            -> FILES|n   then n lines  name|size
  UPLOAD|name|size|sha256         -> READY  (client sends size bytes)  -> OK|saved  or  ERR|code|text
  DOWNLOAD|name                   -> FILE|name|size|sha256 (then size bytes)  or  ERR|404|File not found
  BYE                             -> connection closed
"""
import hashlib
import os
import socket
import sys
import threading

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5003      # 5000 + X, X = 03
STORE = sys.argv[2] if len(sys.argv) > 2 else "server_files"
CHUNK = 64 * 1024
os.makedirs(STORE, exist_ok=True)


def log(addr, msg):
    print(f"[{addr[0]}:{addr[1]}] {msg}", flush=True)


def safe_name(name):
    """Keep only the file name, so '../../x' cannot escape the storage folder."""
    return os.path.basename(name.strip())


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def send_line(conn, text):
    conn.sendall((text + "\n").encode())


def handle_upload(conn, rfile, addr, parts):
    if len(parts) != 4:
        send_line(conn, "ERR|400|UPLOAD needs name|size|sha256")
        return
    name, size_txt, want_hash = safe_name(parts[1]), parts[2], parts[3].lower()
    if not name or not size_txt.isdigit():
        send_line(conn, "ERR|400|Bad file name or size")
        return
    size = int(size_txt)
    send_line(conn, "READY")
    tmp = os.path.join(STORE, name + ".part")
    h = hashlib.sha256()
    got = 0
    try:
        with open(tmp, "wb") as f:
            while got < size:
                data = rfile.read(min(CHUNK, size - got))
                if not data:                      # client vanished mid-transfer
                    raise ConnectionError("client disconnected during upload")
                f.write(data)
                h.update(data)
                got += len(data)
    except (ConnectionError, OSError) as e:
        if os.path.exists(tmp):
            os.remove(tmp)                        # drop the partial file
        log(addr, f"upload of {name} failed: {e}")
        raise
    if h.hexdigest() != want_hash:
        os.remove(tmp)
        send_line(conn, "ERR|422|Hash mismatch, file rejected")
        log(addr, f"upload {name} rejected (hash mismatch)")
        return
    os.replace(tmp, os.path.join(STORE, name))
    send_line(conn, "OK|saved")
    log(addr, f"upload {name} ({size} bytes) OK")


def handle_download(conn, addr, parts):
    if len(parts) != 2:
        send_line(conn, "ERR|400|DOWNLOAD needs a file name")
        return
    name = safe_name(parts[1])
    path = os.path.join(STORE, name)
    if not name or not os.path.isfile(path):
        send_line(conn, "ERR|404|File not found")
        return
    size = os.path.getsize(path)
    send_line(conn, f"FILE|{name}|{size}|{sha256_of(path)}")
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            conn.sendall(block)
    log(addr, f"download {name} ({size} bytes) sent")


def handle_list(conn):
    files = [f for f in sorted(os.listdir(STORE)) if os.path.isfile(os.path.join(STORE, f)) and not f.endswith(".part")]
    send_line(conn, f"FILES|{len(files)}")
    for f in files:
        send_line(conn, f"{f}|{os.path.getsize(os.path.join(STORE, f))}")


def client_thread(conn, addr):
    log(addr, "connected")
    rfile = conn.makefile("rb")
    try:
        while True:
            line = rfile.readline()
            if not line:                          # client closed the socket
                break
            parts = line.decode(errors="replace").strip().split("|")
            cmd = parts[0].upper()
            if cmd == "HELLO":
                log(addr, f"hello from {parts[1] if len(parts) > 1 else '?'}")
                send_line(conn, "OK|welcome")
            elif cmd == "LIST":
                handle_list(conn)
            elif cmd == "UPLOAD":
                handle_upload(conn, rfile, addr, parts)
            elif cmd == "DOWNLOAD":
                handle_download(conn, addr, parts)
            elif cmd == "BYE":
                send_line(conn, "OK|bye")
                break
            else:
                send_line(conn, "ERR|400|Unknown command")
    except (ConnectionError, OSError):
        pass                                      # one bad client must never stop the server
    finally:
        rfile.close()
        conn.close()
        log(addr, "disconnected")


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("0.0.0.0", PORT))
    except OSError as e:
        print(f"Cannot use port {PORT}: {e}")
        sys.exit(1)
    srv.listen(5)
    print(f"CampusShare server listening on TCP {PORT}, storing files in '{STORE}'")
    print("Clients connect to this PC's real IP address (check with ipconfig). Ctrl+C to stop.")
    try:
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=client_thread, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        srv.close()


if __name__ == "__main__":
    main()
