# AWS Billing Automation

Small utilities to stop AWS demo/portfolio infrastructure from quietly running up a bill.

## Why this exists

A single forgotten EKS cluster with an idle node group can rack up meaningful cost over a month, even when nothing is actively using it. `aws_cost_guard.py` scales down tagged resources on command and remembers exactly how to bring them back.

## What it does

- **`status`** — shows the current state of every AutoStop-tagged EKS node group and EC2 instance
- **`stop`** — scales tagged EKS node groups to 0 and stops tagged EC2 instances, saving each node group's original size to `.cost_guard_state.json`
- **`start`** — restores node groups to their saved size and starts the stopped EC2 instances

## Safety model

The script only ever touches resources tagged:

```
AutoStop = true
```

Nothing without that tag is read, scaled, or stopped. Tag your demo/portfolio resources deliberately before running this against an AWS account that also has production infrastructure in it.

## Important caveat

Scaling a node group to 0 stops the EC2 instances behind it, so it kills the EC2 and EC2-Other cost lines on your bill. **It does not stop the EKS control plane charge** (the "Elastic Container Service for Kubernetes" line item). AWS bills the control plane by the hour regardless of node count.

To fully zero out an EKS cluster's cost, delete the cluster itself, for example `terraform destroy` if it's IaC-managed. This script is for the "not using it right now, want it back in ten minutes" case, not full teardown.

## Setup

```bash
pip install boto3
```

Configure AWS credentials the normal way: `aws configure`, environment variables, or a named profile. Set the region if it isn't `eu-west-1`:

```bash
export AWS_REGION=eu-west-1
```

## Usage

```bash
python aws_cost_guard.py status
python aws_cost_guard.py stop
python aws_cost_guard.py start
```

## Required IAM permissions

The credentials running this need at minimum:

- `eks:ListClusters`
- `eks:DescribeCluster`
- `eks:ListNodegroups`
- `eks:DescribeNodegroup`
- `eks:UpdateNodegroupConfig`
- `ec2:DescribeInstances`
- `ec2:StopInstances`
- `ec2:StartInstances`

## Files

| File | Purpose |
|---|---|
| `aws_cost_guard.py` | The stop/start script |
| `.cost_guard_state.json` | Auto-generated. Stores node group sizes between `stop` and `start`. Don't commit this, it's local run state, not config. |
