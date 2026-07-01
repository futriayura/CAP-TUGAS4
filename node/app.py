import os
import threading
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

NODE_NAME = os.environ.get("NODE_NAME", "node1")
PEERS = [p for p in os.environ.get("PEERS", "").split(",") if p]
MODE = os.environ.get("MODE", "CP").upper()  # "CP" or "AP"
PORT = int(os.environ.get("PORT", 5000))
TIMEOUT = float(os.environ.get("TIMEOUT", 1.5))

# local data store: key -> {"value":..., "version": int}
store = {}
store_lock = threading.Lock()

# simulated partition: set of peer names this node currently CANNOT reach
isolated_from = set()
isolated_lock = threading.Lock()

TOTAL_NODES = len(PEERS) + 1
QUORUM = TOTAL_NODES // 2 + 1


def is_reachable(peer):
    with isolated_lock:
        return peer not in isolated_from


def peer_url(peer, path):
    return f"http://{peer}:5000{path}"


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "node": NODE_NAME,
        "mode": MODE,
        "status": "up",
        "isolated_from": sorted(list(isolated_from)),
        "quorum_required": QUORUM,
        "total_nodes": TOTAL_NODES,
    })


@app.route("/partition", methods=["POST"])
def partition():
    """Simulate a network partition: this node can no longer reach the
    given list of peers, mimicking a network split."""
    body = request.get_json(force=True) or {}
    isolate = body.get("isolate", [])
    with isolated_lock:
        isolated_from.clear()
        isolated_from.update(isolate)
    return jsonify({"node": NODE_NAME, "isolated_from": sorted(list(isolated_from))})


@app.route("/heal", methods=["POST"])
def heal():
    with isolated_lock:
        isolated_from.clear()
    return jsonify({"node": NODE_NAME, "isolated_from": []})


@app.route("/replicate", methods=["POST"])
def replicate():
    caller = request.headers.get("X-From-Node", "")
    if caller and not is_reachable(caller):
        return jsonify({"error": "partitioned", "node": NODE_NAME}), 503

    body = request.get_json(force=True)
    key, value, version = body["key"], body["value"], body["version"]
    with store_lock:
        current = store.get(key)
        if current is None or version >= current["version"]:
            store[key] = {"value": value, "version": version}
    return jsonify({"node": NODE_NAME, "ok": True})


@app.route("/state", methods=["GET"])
def state():
    with store_lock:
        return jsonify({"node": NODE_NAME, "mode": MODE, "data": store})


def _replicate_to_peer(peer, key, value, version, results, errors):
    if not is_reachable(peer):
        errors.append(peer)
        return
    try:
        r = requests.post(
            peer_url(peer, "/replicate"),
            json={"key": key, "value": value, "version": version},
            headers={"X-From-Node": NODE_NAME},
            timeout=TIMEOUT,
        )
        if r.status_code == 200:
            results.append(peer)
        else:
            errors.append(peer)
    except requests.exceptions.RequestException:
        errors.append(peer)


@app.route("/write", methods=["POST"])
def write():
    body = request.get_json(force=True)
    key, value = body["key"], body["value"]

    with store_lock:
        current = store.get(key)
        version = (current["version"] + 1) if current else 1

    if MODE == "CP":
        results, errors = [], []
        threads = [threading.Thread(target=_replicate_to_peer,
                                     args=(p, key, value, version, results, errors))
                   for p in PEERS]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        acks = 1 + len(results)
        if acks >= QUORUM:
            with store_lock:
                store[key] = {"value": value, "version": version}
            return jsonify({
                "node": NODE_NAME, "mode": MODE, "ok": True,
                "key": key, "version": version,
                "acked_by": [NODE_NAME] + results,
                "quorum_required": QUORUM, "acks": acks,
            })
        else:
            return jsonify({
                "node": NODE_NAME, "mode": MODE, "ok": False,
                "error": "QUORUM_UNAVAILABLE",
                "message": f"Cannot reach write quorum ({acks}/{QUORUM}). "
                           f"Refusing write to preserve consistency (CP).",
                "acked_by": [NODE_NAME] + results,
                "unreachable": errors,
            }), 503

    else:  # AP mode
        with store_lock:
            store[key] = {"value": value, "version": version}

        results, errors = [], []
        threads = [threading.Thread(target=_replicate_to_peer,
                                     args=(p, key, value, version, results, errors))
                   for p in PEERS]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=TIMEOUT + 0.5)

        return jsonify({
            "node": NODE_NAME, "mode": MODE, "ok": True,
            "key": key, "version": version,
            "acked_by": [NODE_NAME] + results,
            "unreachable": errors,
            "note": "Write accepted locally and asynchronously replicated "
                    "(AP: availability prioritized over consistency).",
        })


@app.route("/read/<key>", methods=["GET"])
def read(key):
    if MODE == "CP":
        responses = []

        def ask(peer):
            if not is_reachable(peer):
                return
            try:
                r = requests.get(peer_url(peer, "/local_read/" + key),
                                  headers={"X-From-Node": NODE_NAME},
                                  timeout=TIMEOUT)
                if r.status_code == 200:
                    responses.append(r.json())
            except requests.exceptions.RequestException:
                pass

        threads = [threading.Thread(target=ask, args=(p,)) for p in PEERS]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        with store_lock:
            local = store.get(key)
        local_entry = {"node": NODE_NAME,
                        "value": local["value"] if local else None,
                        "version": local["version"] if local else 0}
        all_resp = [local_entry] + responses
        votes = 1 + len(responses)

        if votes < QUORUM:
            return jsonify({
                "node": NODE_NAME, "mode": MODE, "ok": False,
                "error": "QUORUM_UNAVAILABLE",
                "message": f"Cannot reach read quorum ({votes}/{QUORUM}). "
                           f"Refusing read to preserve consistency (CP).",
            }), 503

        best = max(all_resp, key=lambda e: e["version"])
        return jsonify({
            "node": NODE_NAME, "mode": MODE, "ok": True,
            "key": key, "value": best["value"], "version": best["version"],
            "votes": votes, "quorum_required": QUORUM,
            "responses": all_resp,
        })

    else:  # AP mode
        with store_lock:
            entry = store.get(key)
        return jsonify({
            "node": NODE_NAME, "mode": MODE, "ok": True,
            "key": key,
            "value": entry["value"] if entry else None,
            "version": entry["version"] if entry else 0,
            "note": "Local read only (AP: always available, may be stale).",
        })


@app.route("/local_read/<key>", methods=["GET"])
def local_read(key):
    caller = request.headers.get("X-From-Node", "")
    if caller and not is_reachable(caller):
        return jsonify({"error": "partitioned"}), 503
    with store_lock:
        entry = store.get(key)
    return jsonify({
        "node": NODE_NAME,
        "value": entry["value"] if entry else None,
        "version": entry["version"] if entry else 0,
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)
