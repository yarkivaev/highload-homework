"""Run the isolated three-process Nginx experiment and print the measurements."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection, HTTPException

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
FRONT = 18080
PEERS = {"api1": 18081, "api2": 18082, "api3": 18083}
IDENTITY = "/api/whoami"
HEALTH = "/health"
SLOW = "/api/slow?delay=3"


def request(port, route):
    # One connection per request, no environment proxy, redirects or retries.
    connection = HTTPConnection(HOST, port, timeout=6)
    try:
        connection.request("GET", route)
        response = connection.getresponse()
        body = json.load(response)
        if response.status != 200:
            return response.status, str(body)
        if route == HEALTH and body.get("ready") is not True:
            return 0, f"Backend not ready: {body}"
        return response.status, body["instance"]
    except (OSError, ValueError, KeyError, HTTPException) as error:
        return 0, str(error)
    finally:
        connection.close()


def wait_for(condition, description, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.025)
    raise RuntimeError(f"Did not observe {description}")


def listen_ready(port):
    try:
        with socket.create_connection((HOST, port), timeout=0.1):
            return True
    except OSError:
        return False


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Stand:
    def __init__(self, path, nginx):
        self.path = path
        self.nginx = nginx
        self.peers = {}

    def start_peer(self, name):
        port = PEERS[name]
        if listen_ready(port):
            raise RuntimeError(f"Port {port} is already in use")
        with self.peer_log(name).open("a") as log:
            process = subprocess.Popen(
                [sys.executable, "-u", str(ROOT / "api.py"), name, str(port)],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self.peers[name] = process
        wait_for(
            lambda: process.poll() is None and request(port, HEALTH) == (200, name),
            f"{name} ready",
        )

    def stop_peer(self, name):
        stop(self.peers.pop(name))

    def peer_log(self, name):
        return self.path / f"{name}.log"

    def close(self):
        for name in list(self.peers):
            self.stop_peer(name)

    @contextmanager
    def proxy(self, mode):
        if listen_ready(FRONT):
            raise RuntimeError(f"Port {FRONT} is already in use")
        folder = self.path / mode
        folder.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "nginx.conf", folder / "nginx.conf")
        shutil.copyfile(ROOT / "upstreams" / f"{mode}.conf", folder / "upstream.conf")
        (folder / "access.log").unlink(missing_ok=True)
        command = [self.nginx, "-e", "stderr", "-p", f"{folder}/", "-c", str(folder / "nginx.conf")]
        checked = subprocess.run([*command, "-t"], capture_output=True, text=True, check=True)
        with (folder / "process.log").open("w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: process.poll() is None and listen_ready(FRONT), "Nginx ready")
            yield folder, process.pid, checked.stderr
        finally:
            stop(process)


def sequential(count):
    return [request(FRONT, IDENTITY) for _ in range(count)]


def distribution(label, responses, expected=None):
    counts = Counter(instance for status, instance in responses if status == 200)
    failed = [(status, details) for status, details in responses if status != 200]
    ordered = tuple(counts[name] for name in PEERS)
    print(f"{label}: api1/api2/api3 = {' / '.join(map(str, ordered))}; errors = {len(failed)}")
    if failed or sum(ordered) != len(responses):
        raise RuntimeError(f"Unexpected responses: {responses}")
    if expected is not None and ordered != expected:
        raise RuntimeError(f"{label}: expected {expected}, got {ordered}")
    return ordered


def log_lines(folder):
    return (folder / "access.log").read_text().splitlines()


def slow_mix(stand, mode, repetitions=3, *, control=False):
    for round_number in range(1, repetitions + 1):
        offsets = {name: stand.peer_log(name).stat().st_size for name in PEERS}
        with stand.proxy(mode) as (folder, _, _), ThreadPoolExecutor(max_workers=9) as pool:
            long_request = pool.submit(request, FRONT, SLOW)
            wait_for(
                lambda: any(
                    "slow:start" in stand.peer_log(name).read_text()[offsets[name]:]
                    for name in PEERS
                ),
                "the slow request starting at a backend",
                timeout=2,
            )
            if control:
                # With only one short request in flight, two peers are always idle
                # at selection time. Parallel bursts have no fixed distribution.
                short_results = sequential(6)
            else:
                futures = [pool.submit(request, FRONT, IDENTITY) for _ in range(24)]
                short_results = [future.result() for future in futures]
            overlap = not long_request.done()
            long_result = long_request.result()
            if not overlap or long_result[0] != 200:
                raise RuntimeError(f"Slow/short requests did not overlap successfully: {long_result}")
            busy = long_result[1]
            if busy not in PEERS:
                raise RuntimeError(f"Unknown slow backend: {busy}")
            if control:
                expected = tuple(0 if name == busy else 3 for name in PEERS)
                distribution(f"{mode} control (6 sequential)", short_results, expected)
            else:
                expected = (8, 8, 8) if mode == "rr" else None
                distribution(f"{mode} run {round_number} (24 short)", short_results, expected)
            print(f"  slow: {long_result[1]}; all short requests completed during slow: {overlap}")
            wait_for(lambda: len(log_lines(folder)) >= len(short_results) + 1, "complete access log")
            slow_lines = [line for line in log_lines(folder) if f"GET {SLOW} " in line]
            if len(slow_lines) != 1 or f"upstream={HOST}:{PEERS[busy]} " not in slow_lines[0]:
                raise RuntimeError(f"Unexpected slow request log: {slow_lines}")
            duration = float(slow_lines[0].split("request_time=")[-1])
            if not 2.9 <= duration < 5:
                raise RuntimeError(f"Unexpected delay for {SLOW}: {duration} s")
            print(f"  {slow_lines[0]}")


def run(stand):
    print("[01] Startup, configuration and endpoint checks")
    print(subprocess.check_output([stand.nginx, "-v"], stderr=subprocess.STDOUT, text=True).strip())
    for name, port in PEERS.items():
        stand.start_peer(name)
        health = request(port, HEALTH)
        identity = request(port, IDENTITY)
        if health != (200, name) or identity != (200, name):
            raise RuntimeError(f"Unexpected direct endpoint response from {name}")
        print(f"{name}: PID={stand.peers[name].pid}, {HOST}:{port}, {HEALTH}={health}, {IDENTITY}={identity}")
    with stand.proxy("rr") as (_, pid, check):
        print(f"nginx: PID={pid}, {HOST}:{FRONT}")
        print("nginx -t:", check.strip().replace(str(stand.path), "<temporary stand>"))
        for route in (HEALTH, IDENTITY):
            results = [request(FRONT, route) for _ in PEERS]
            distribution(f"through Nginx {route}", results, (1, 1, 1))

    print("\n[02] Round Robin (18 sequential requests)")
    with stand.proxy("rr") as (folder, _, _):
        distribution("Round Robin", sequential(18), (6, 6, 6))
        print("\n".join(log_lines(folder)[:6]))

    print("\n[03] Weighted Round Robin (40 sequential requests, weights 1:2:1)")
    with stand.proxy("weighted") as (folder, _, _):
        distribution("Weighted Round Robin", sequential(40), (10, 20, 10))
        print("\n".join(log_lines(folder)[:6]))

    print("\n[04] One slow request and 24 short requests, three runs per algorithm")
    slow_mix(stand, "rr")
    slow_mix(stand, "least_conn")

    print("\n[05] Failover and recovery (24 sequential requests per phase)")
    with stand.proxy("rr") as (folder, _, _):
        stand.stop_peer("api2")
        print("api2 stopped")
        distribution("api2 unavailable", sequential(24), (12, 0, 12))
        wait_for(lambda: len(log_lines(folder)) >= 24, "failover log")
        retry_lines = [
            line for line in log_lines(folder)
            if f"status=200 upstream={HOST}:{PEERS['api2']}, " in line
            and "upstream_status=502, 200 " in line
        ]
        if not retry_lines:
            raise RuntimeError("No upstream failover visible in Nginx log")
        print(retry_lines[0])
        stand.start_peer("api2")
        print(f"api2 restarted: PID={stand.peers['api2'].pid}; waiting 4 s for passive exclusion to expire")
        time.sleep(4)
        recovered = distribution("api2 recovered", sequential(24))
        if not all(recovered):
            raise RuntimeError("Not all peers served traffic after recovery")
        wait_for(lambda: len(log_lines(folder)) >= 48, "recovery log")
        print(next(line for line in log_lines(folder)[24:] if 'upstream=127.0.0.1:18082 upstream_status=200' in line))

    print("\n[06] Least Connections control with one busy backend")
    slow_mix(stand, "least_conn", repetitions=1, control=True)


def main():
    nginx = shutil.which("nginx")
    if nginx is None:
        raise SystemExit("nginx is required on PATH")
    if not (ROOT / "api.py").is_file():
        raise SystemExit("api.py is missing")
    with tempfile.TemporaryDirectory(prefix="scada-nginx-") as path:
        stand = Stand(Path(path), nginx)
        try:
            run(stand)
        finally:
            stand.close()


if __name__ == "__main__":
    main()
