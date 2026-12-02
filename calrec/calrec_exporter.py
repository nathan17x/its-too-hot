import subprocess
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, Response, request

app = Flask(__name__)

CORES = ("primary", "secondary")
ROLES = ("connect", "assist")
PING_COUNT = 3

OFFLINE, INACTIVE, ACTIVE = 0, 1, 2


def ping(ip):
    """True if the host answers at least one of PING_COUNT echo requests."""
    try:
        result = subprocess.run(
            ["ping", "-c", str(PING_COUNT), "-i", "0.2", "-W", "1", "-q", ip],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=PING_COUNT + 3,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def core_state(connect_up, assist_up):
    if connect_up and assist_up:
        return ACTIVE
    if connect_up:
        return INACTIVE
    return OFFLINE


@app.route("/metrics")
def metrics():
    targets = {}
    for core in CORES:
        for role in ROLES:
            ip = request.args.get(f"{core}_{role}", "").strip()
            if not ip:
                return Response(f"missing query param: {core}_{role}\n", status=400, mimetype="text/plain")
            targets[(core, role)] = ip

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = dict(zip(targets, pool.map(ping, targets.values())))

    lines = [
        "# HELP calrec_core_state Core state: 0=offline, 1=inactive, 2=active",
        "# TYPE calrec_core_state gauge",
    ]
    for core in CORES:
        state = core_state(results[(core, "connect")], results[(core, "assist")])
        lines.append(f'calrec_core_state{{core="{core}"}} {state}')

    lines += [
        "# HELP calrec_address_up Whether the address answered ping (1) or not (0)",
        "# TYPE calrec_address_up gauge",
    ]
    for (core, role), ip in targets.items():
        lines.append(f'calrec_address_up{{core="{core}",role="{role}",address="{ip}"}} {int(results[(core, role)])}')

    return Response("\n".join(lines) + "\n", mimetype="text/plain")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=9000)
