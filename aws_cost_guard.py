#!/usr/bin/env python3
"""
aws_cost_guard.py

Stops and restarts AWS resources tagged for auto-management, so demo or
portfolio infrastructure doesn't keep billing after you're done with it.

Safety model: only touches resources tagged   AutoStop = true
Nothing without that tag is ever read, scaled, or stopped. Tag your
portfolio/demo resources deliberately before running this.

Usage:
    python aws_cost_guard.py status   # show current state of tagged resources
    python aws_cost_guard.py stop     # scale EKS node groups to 0, stop EC2 instances
    python aws_cost_guard.py start    # restore node groups to their prior size, start EC2 instances

Setup:
    pip install boto3
    Configure AWS credentials normally (aws configure, or env vars, or a profile).
    export AWS_REGION=eu-west-1   # or whichever region your resources are in

Important caveat, read before relying on this for the EKS line item:
    Scaling a node group to 0 stops the EC2 instances behind it, so it kills
    the EC2 and EC2-Other cost lines. It does NOT stop the EKS control plane
    charge (the "Elastic Container Service for Kubernetes" line on your
    bill). AWS bills the control plane by the hour regardless of node count.
    To zero that out completely, delete the cluster (e.g. terraform destroy
    if it's IaC-managed) rather than just scaling nodes. This script is for
    the "I'm not using it right now but want it back in ten minutes"
    case, not full teardown.
"""

import json
import os
import sys
from pathlib import Path

import boto3

TAG_KEY = "AutoStop"
TAG_VALUE = "true"
STATE_FILE = Path(__file__).parent / ".cost_guard_state.json"
REGION = os.environ.get("AWS_REGION", "eu-west-1")


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2))


def get_tagged_clusters(eks):
    """Return names of EKS clusters carrying the AutoStop tag."""
    tagged = []
    for name in eks.list_clusters()["clusters"]:
        cluster = eks.describe_cluster(name=name)["cluster"]
        if cluster.get("tags", {}).get(TAG_KEY) == TAG_VALUE:
            tagged.append(name)
    return tagged


def get_tagged_instances(ec2):
    """Return EC2 instances carrying the AutoStop tag, running or stopped."""
    resp = ec2.describe_instances(
        Filters=[
            {"Name": f"tag:{TAG_KEY}", "Values": [TAG_VALUE]},
            {"Name": "instance-state-name", "Values": ["running", "stopped"]},
        ]
    )
    return [i for r in resp["Reservations"] for i in r["Instances"]]


def status(eks, ec2):
    print("EKS node groups tagged AutoStop:")
    clusters = get_tagged_clusters(eks)
    if not clusters:
        print("  none found")
    for cluster_name in clusters:
        for ng_name in eks.list_nodegroups(clusterName=cluster_name)["nodegroups"]:
            ng = eks.describe_nodegroup(clusterName=cluster_name, nodegroupName=ng_name)["nodegroup"]
            s = ng["scalingConfig"]
            print(f"  {cluster_name}/{ng_name}: desired={s['desiredSize']} min={s['minSize']} max={s['maxSize']}")

    print("\nEC2 instances tagged AutoStop:")
    instances = get_tagged_instances(ec2)
    if not instances:
        print("  none found")
    for inst in instances:
        name = next((t["Value"] for t in inst.get("Tags", []) if t["Key"] == "Name"), inst["InstanceId"])
        print(f"  {name} ({inst['InstanceId']}): {inst['State']['Name']}")


def stop(eks, ec2):
    state = load_state()

    for cluster_name in get_tagged_clusters(eks):
        for ng_name in eks.list_nodegroups(clusterName=cluster_name)["nodegroups"]:
            ng = eks.describe_nodegroup(clusterName=cluster_name, nodegroupName=ng_name)["nodegroup"]
            s = ng["scalingConfig"]
            key = f"{cluster_name}/{ng_name}"
            if s["desiredSize"] == 0:
                print(f"  {key}: already at 0, skipping")
                continue
            state[key] = s  # remember the real size so start() restores it exactly
            print(f"  Scaling {key} to 0 (was desired={s['desiredSize']})")
            eks.update_nodegroup_config(
                clusterName=cluster_name,
                nodegroupName=ng_name,
                scalingConfig={"minSize": 0, "maxSize": s["maxSize"], "desiredSize": 0},
            )

    running = [i["InstanceId"] for i in get_tagged_instances(ec2) if i["State"]["Name"] == "running"]
    if running:
        print(f"  Stopping EC2 instances: {running}")
        ec2.stop_instances(InstanceIds=running)
    else:
        print("  No running tagged EC2 instances")

    save_state(state)
    print("\nDone. Note: EKS control plane charges continue even with node groups at 0.")
    print("Run 'start' to bring everything back.")


def start(eks, ec2):
    state = load_state()

    for key, scaling in state.items():
        cluster_name, ng_name = key.split("/", 1)
        print(f"  Restoring {key} to desired={scaling['desiredSize']}")
        eks.update_nodegroup_config(clusterName=cluster_name, nodegroupName=ng_name, scalingConfig=scaling)

    stopped = [i["InstanceId"] for i in get_tagged_instances(ec2) if i["State"]["Name"] == "stopped"]
    if stopped:
        print(f"  Starting EC2 instances: {stopped}")
        ec2.start_instances(InstanceIds=stopped)
    else:
        print("  No stopped tagged EC2 instances")

    save_state({})
    print("\nDone. Everything tagged AutoStop is back to its prior size.")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "stop", "start"):
        print(__doc__)
        sys.exit(1)

    session = boto3.Session(region_name=REGION)
    eks = session.client("eks")
    ec2 = session.client("ec2")

    {"status": status, "stop": stop, "start": start}[sys.argv[1]](eks, ec2)


if __name__ == "__main__":
    main()
