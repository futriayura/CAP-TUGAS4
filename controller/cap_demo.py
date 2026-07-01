import os
import sys
import time
import json
import requests

NODES = {}
for entry in os.environ.get("NODES", "").split(","):
    name, port = entry.split(":")
    NODES[name] = f"http://{name}:{port}"

ORDER = list(NODES.keys())


def pretty(title, data):
    print(f"\n--- {title} ---")
    print(json.dumps(data, indent=2, ensure_ascii=False))


def call(node, method, path, json_body=None):
    url = NODES[node] + path
    try:
        r = requests.request(method, url, json=json_body, timeout=3)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"raw": r.text}
    except requests.exceptions.RequestException as e:
        return None, {"error": str(e)}


def cmd_health():
    for n in ORDER:
        code, data = call(n, "GET", "/health")
        print(f"{n}: HTTP {code} -> {data}")


def cmd_write():
    node = input(f"Write to which node? {ORDER}: ").strip()
    key = input("Key: ").strip()
    value = input("Value: ").strip()
    code, data = call(node, "POST", "/write", {"key": key, "value": value})
    pretty(f"WRITE on {node} (HTTP {code})", data)


def cmd_read():
    node = input(f"Read from which node? {ORDER}: ").strip()
    key = input("Key: ").strip()
    code, data = call(node, "GET", f"/read/{key}")
    pretty(f"READ on {node} (HTTP {code})", data)


def cmd_state():
    for n in ORDER:
        code, data = call(n, "GET", "/state")
        print(f"\n{n} (HTTP {code}):")
        print(json.dumps(data.get("data", data), indent=2, ensure_ascii=False))


def cmd_partition():
    print("Simulate a network split into two groups.")
    raw = input(f"Group A nodes (comma sep, e.g. node1,node2) from {ORDER}: ").strip()
    group_a = [x.strip() for x in raw.split(",") if x.strip()]
    group_b = [n for n in ORDER if n not in group_a]
    print(f"Group A: {group_a}")
    print(f"Group B: {group_b}")

    for n in group_a:
        call(n, "POST", "/partition", {"isolate": group_b})
    for n in group_b:
        call(n, "POST", "/partition", {"isolate": group_a})
    print("Partition applied. Group A and Group B can no longer reach each other.")


def cmd_heal():
    for n in ORDER:
        call(n, "POST", "/heal")
    print("Partition healed. All nodes can reach each other again.")


def cmd_auto_demo():
    print("\n=========================================")
    print(" AUTOMATED CAP THEOREM DEMO")
    print("=========================================")
    mode_code, mode_data = call(ORDER[0], "GET", "/health")
    mode = mode_data.get("mode", "?")
    print(f"Cluster mode: {mode}")

    print("\nStep 1: Write key='counter' value='1' from node1 (no partition)")
    code, data = call("node1", "POST", "/write", {"key": "counter", "value": "1"})
    pretty("write result", data)
    time.sleep(0.5)

    print("\nStep 2: Partition the cluster into [node1,node2] vs [node3,node4,node5]")
    cmd_partition_auto(["node1", "node2"])
    time.sleep(0.5)

    print("\nStep 3: Try to write 'counter'='2' on node1 (minority side, 2/5 nodes)")
    code, data = call("node1", "POST", "/write", {"key": "counter", "value": "2"})
    pretty(f"write on node1 (HTTP {code})", data)

    print("\nStep 4: Try to write 'counter'='99' on node3 (majority side, 3/5 nodes)")
    code, data = call("node3", "POST", "/write", {"key": "counter", "value": "99"})
    pretty(f"write on node3 (HTTP {code})", data)

    print("\nStep 5: Read 'counter' from node1 (minority side) and node3 (majority side)")
    code1, data1 = call("node1", "GET", "/read/counter")
    pretty(f"read on node1 (HTTP {code1})", data1)
    code3, data3 = call("node3", "GET", "/read/counter")
    pretty(f"read on node3 (HTTP {code3})", data3)

    if mode == "CP":
        print("\n>> Observation (CP): the minority side (node1) REFUSES the write/read")
        print(">> (HTTP 503, QUORUM_UNAVAILABLE) because it cannot reach a majority.")
        print(">> The majority side (node3) succeeds. Consistency preserved,")
        print(">> Availability sacrificed on the minority side.")
    else:
        print("\n>> Observation (AP): BOTH sides accept writes immediately.")
        print(">> node1 now thinks counter='2', node3 thinks counter='99'.")
        print(">> Both are 'available', but the cluster is now INCONSISTENT")
        print(">> (split-brain) until the partition heals and is reconciled.")

    print("\nStep 6: Heal the partition")
    cmd_heal()
    time.sleep(0.5)

    print("\nStep 7: Re-read 'counter' on all nodes after healing")
    for n in ORDER:
        code, data = call(n, "GET", "/read/counter")
        print(f"{n}: {data.get('value')} (HTTP {code})")

    print("\nDemo complete. Use the interactive menu to explore further.")


def cmd_partition_auto(group_a):
    group_b = [n for n in ORDER if n not in group_a]
    for n in group_a:
        call(n, "POST", "/partition", {"isolate": group_b})
    for n in group_b:
        call(n, "POST", "/partition", {"isolate": group_a})
    print(f"Partitioned: A={group_a}  B={group_b}")


MENU = """
=========================================
   CAP THEOREM DISTRIBUTED SIM - MENU
=========================================
1) Health check all nodes
2) Write a key
3) Read a key
4) Show full state of all nodes
5) Simulate network partition (split cluster)
6) Heal partition
7) Run automated demo (write/partition/write/read/heal)
0) Exit
"""


def main():
    print("Waiting for nodes to be ready...")
    time.sleep(2)
    while True:
        print(MENU)
        choice = input("Choose an option: ").strip()
        if choice == "1":
            cmd_health()
        elif choice == "2":
            cmd_write()
        elif choice == "3":
            cmd_read()
        elif choice == "4":
            cmd_state()
        elif choice == "5":
            cmd_partition()
        elif choice == "6":
            cmd_heal()
        elif choice == "7":
            cmd_auto_demo()
        elif choice == "0":
            sys.exit(0)
        else:
            print("Invalid option.")


if __name__ == "__main__":
    main()
