"""Draws docs/architecture.svg."""
W, H = 1240, 900
INK, MUTE, LINE = "#16202c", "#4a5a6b", "#8a99a8"
AG, CO, PE, CL = ("#efeafe", "#6a4fd0"), ("#e9f1fa", "#2768a8"), ("#fff0e0", "#c4681a"), ("#e8f5ee", "#2c8558")
o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Arial, Helvetica, sans-serif"><defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{MUTE}"/></marker></defs><rect width="{W}" height="{H}" fill="#fff"/>']
def text(x, y, s, size=15, weight=400, fill=INK, anchor="middle"): o.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>')
def box(x, y, w, h, title, sub, c):
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{c[0]}" stroke="{c[1]}" stroke-width="1.5"/>')
    subs = sub.split("|") if sub else []
    y0 = y + h / 2 - 10 * len(subs) + 6
    text(x + w / 2, y0, title, 17, 700)
    for i, s in enumerate(subs): text(x + w / 2, y0 + 21 + 19 * i, s, 14, 400, MUTE)
def lane(y, h, name, x=38): o.append(f'<rect x="20" y="{y}" width="{W-40}" height="{h}" rx="12" fill="#f7f9fb" stroke="#d5dde5"/>'); text(x, y + 26, name, 15, 700, MUTE, "start")
def arrow(d, dash=""): o.append(f'<path d="{d}" fill="none" stroke="{MUTE}" stroke-width="1.8" marker-end="url(#a)" {dash}/>')
lane(16, 132, "People")
box(170, 40, 230, 86, "Request", "“Add enterprise tenant acme”", PE); box(505, 40, 230, 86, "Spec and policy in Git", "platform.yaml, policy.yaml", PE); box(860, 40, 260, 86, "Approve the fingerprint", "A second person in prod", PE)
lane(172, 236, "Agents: judgement only, no credentials and no tools", 425)
box(60, 250, 200, 96, "Architect", "Proposes typed|spec changes", AG)
for i, (t, s) in enumerate([("Security", "Isolation, exposure"), ("Reliability", "Zones, headroom"), ("Cost", "Idle, oversize")]): box(560, 208 + i * 64, 210, 54, t, s, AG)
box(885, 250, 210, 96, "Explainer", "Briefs the approver", AG)
box(320, 250, 180, 96, "Schema and policy", "Code checks first", CO)
lane(432, 176, "Orchestrator: code that owns the order and every gate", 210)
box(60, 480, 200, 100, "Judge", "Blocked: try again,|three rounds at most", CO); box(320, 480, 180, 100, "Compiler", "Spec to Terraform|and manifests", CO); box(560, 480, 210, 100, "Plan and check", "terraform plan,|CIS and destroy checks", CO); box(830, 480, 150, 100, "Seal", "SHA-256 of|the plan", CO); box(1030, 480, 160, 100, "Apply", "Only that plan,|then verify", CO)
lane(632, 252, "One contract, four clouds: choose with one small file")
for i, (t, s) in enumerate([("AWS", "EKS, ECR, S3"), ("Azure", "AKS, ACR, Storage"), ("GCP", "GKE, Artifact Registry, GCS"), ("OCI", "OKE, OCIR, Object Storage")]): box(60 + i * 285, 674, 265, 70, t, s, CL)
box(60, 786, 550, 78, "Kubernetes: tenants by namespace, quota and network policy", "Private API, spread over three zones", CL); box(640, 786, 550, 78, "Argo CD applies manifests from Git", "CIS admission rules, tenants, add-ons", CL)
arrow("M170 83H110V248"); arrow("M260 298H318"); arrow("M620 126V166H410V248")
for y in (235, 299, 363): arrow(f"M500 298H530V{y}H558")
o.append(f'<path d="M770 235H800V363H770M770 299H800" fill="none" stroke="{MUTE}" stroke-width="1.8"/>'); arrow("M800 363V420H190V478"); arrow("M130 480V348"); text(120, 420, "", 13)
arrow("M260 530H318"); arrow("M500 530H558"); arrow("M770 530H828"); arrow("M905 480V348"); arrow("M990 250V128"); arrow("M1110 126V478")
arrow("M1110 580V630")
o.append(f'<path d="{" ".join(f"M{192+i*285} 744V764" for i in range(4))} M192 764H1047" fill="none" stroke="{MUTE}" stroke-width="1.8"/>'); arrow("M335 764V784"); arrow("M640 825H612")
o.append("</svg>")
open(__file__.replace("arch.py", "architecture.svg"), "w").write("\n".join(o))
