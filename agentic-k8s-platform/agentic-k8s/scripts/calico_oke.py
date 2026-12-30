"""Rebuilds vendor/calico from the official manifests, with the edits Oracle documents for VCN-native pod networking:
https://docs.oracle.com/iaas/Content/ContEng/Tasks/contengsettingupcalico.htm

Use: python scripts/calico_oke.py 1.36 v3.32.0     (take the version pair from Oracle's "tested" table)
"""
import sys
import urllib.request
from pathlib import Path

import yaml

kube, calico = sys.argv[1:]
url = f"https://raw.githubusercontent.com/projectcalico/calico/{calico}/manifests/calico-policy-only.yaml"
docs = [d for d in yaml.safe_load_all(urllib.request.urlopen(url).read()) if d]
spec = next(d for d in docs if d["kind"] == "DaemonSet" and d["metadata"]["name"] == "calico-node")["spec"]["template"]["spec"]
node = next(c for c in spec["containers"] if c["name"] == "calico-node")
gone = {"cni-bin-dir", "cni-net-dir", "cni-log-dir"}

spec.pop("initContainers")
node.pop("envFrom")
node["env"] = [e for e in node["env"] if e["name"] != "FELIX_TYPHAK8SSERVICENAME"]
extra = {"FELIX_INTERFACEPREFIX": "oci", "NO_DEFAULT_POOLS": "true", "FELIX_CHAININSERTMODE": "Append",
         "FELIX_IPTABLESMANGLEALLOWACTION": "Return", "FELIX_IPTABLESBACKEND": "NFT"}      # NFT: the nodes run Oracle Linux 8
node["env"] = [e for e in node["env"] if e["name"] not in extra] + [{"name": k, "value": v} for k, v in extra.items()]
spec["volumes"] = [v for v in spec["volumes"] if v["name"] not in gone]
node["volumeMounts"] = [v for v in node["volumeMounts"] if v["name"] not in gone]

known = {v["name"] for v in spec["volumes"]}
assert all(m["name"] in known for c in spec["containers"] for m in c.get("volumeMounts", [])), "a mount lost its volume"
out = Path(__file__).parents[1] / "vendor" / "calico" / f"oke-{kube}.yaml"
out.write_text(f"# Calico {calico} (Apache License 2.0), from {url}\n# Edited for OKE by scripts/calico_oke.py. Do not edit by hand.\n" + yaml.safe_dump_all(docs, sort_keys=False, width=200))
print(out, len(docs), "objects")
