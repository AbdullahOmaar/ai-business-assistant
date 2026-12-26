"""Offline S1-08A LKG inventory guard; no network/provider calls."""
import json,re,sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/"docs/operations/lkg-candidate-inventory-2026-12-26.json"
S40=re.compile(r"^[0-9a-f]{40}$"); S12=re.compile(r"^[0-9a-f]{12}$")
def https(v):
    if not isinstance(v,str) or not v.strip(): return False
    try: p=urlsplit(v)
    except ValueError: return False
    return p.scheme=="https" and bool(p.hostname) and p.username is None and p.password is None and not p.query and not p.fragment
def aware(v):
    if not isinstance(v,str) or not v.strip(): return False
    try: d=datetime.fromisoformat(v.replace("Z","+00:00"))
    except ValueError: return False
    return d.tzinfo is not None and d.utcoffset() is not None
def candidate_is_qualified(c):
    m=[]
    def need(ok,k):
        if not ok: m.append(k)
    s=c.get("surface"); sha=c.get("source_sha")
    need(s in {"API","Web"},"surface")
    for k in ("provider","deployment_id","environment","branch"):
        need(isinstance(c.get(k),str) and bool(c[k].strip()),k)
    need(https(c.get("immutable_url")),"immutable_url")
    need(isinstance(sha,str) and bool(S40.fullmatch(sha)),"source_sha")
    need(c.get("terminal_status")=="SUCCESS","terminal_status=SUCCESS")
    need(aware(c.get("observed_at")),"observed_at")
    a=c.get("owner_acceptance"); need(isinstance(a,dict),"owner_acceptance")
    if isinstance(a,dict):
        for k in ("reference","timestamp","surface","environment","source_sha"): need(bool(a.get(k)), "owner_acceptance."+k)
        need(aware(a.get("timestamp")),"owner_acceptance.timestamp_valid")
        need(a.get("surface")==s,"owner_acceptance.surface_match")
        need(a.get("environment")==c.get("environment"),"owner_acceptance.environment_match")
        need(isinstance(sha,str) and a.get("source_sha")==sha,"owner_acceptance.sha_match")
    x=c.get("compatibility_review"); need(isinstance(x,dict),"compatibility_review")
    if isinstance(x,dict):
        need(bool(x.get("reference")),"compatibility_review.reference")
        need(aware(x.get("timestamp")),"compatibility_review.timestamp")
        need(x.get("compatible") is True,"compatibility_review.compatible")
    r=c.get("recovery_target"); need(isinstance(r,dict),"recovery_target")
    if isinstance(r,dict):
        need(r.get("available") is True,"recovery_target.available")
        need(aware(r.get("verified_at")),"recovery_target.verified_at")
    q=c.get("runtime"); need(isinstance(q,dict),"runtime")
    if isinstance(q,dict) and s=="API":
        for k,v in (("health_status_code",200),("health_status","ok"),("ready_status_code",200),("ready_status","ready")): need(q.get(k)==v,"runtime."+k)
        fp=q.get("version_commit"); need(isinstance(fp,str) and bool(S12.fullmatch(fp)),"runtime.version_commit")
        if isinstance(fp,str) and isinstance(sha,str) and S40.fullmatch(sha): need(fp==sha[:12],"runtime.version_commit_match")
    if isinstance(q,dict) and s=="Web":
        need(q.get("http_status_code")==200,"runtime.http_status_code")
        fp=q.get("build_fingerprint"); need(isinstance(fp,str) and bool(S12.fullmatch(fp)),"runtime.build_fingerprint")
        if isinstance(fp,str) and isinstance(sha,str) and S40.fullmatch(sha): need(fp==sha[:12],"runtime.build_fingerprint_match")
    return not m,m
def validate_inventory(d):
    e=[]
    if not isinstance(d,dict): return ["inventory root must be an object"]
    if d.get("schema_version")!=1: e.append("schema_version must equal 1")
    cs=d.get("candidates")
    if not isinstance(cs,list) or not cs: return e+["candidates must be a non-empty array"]
    ids=set(); verified=set()
    for i,c in enumerate(cs):
        p=f"candidates[{i}]"
        if not isinstance(c,dict): e.append(p+" must be an object"); continue
        cid=c.get("candidate_id")
        if not isinstance(cid,str) or not cid.strip(): e.append(p+".candidate_id required")
        elif cid in ids: e.append(p+".candidate_id duplicated")
        else: ids.add(cid)
        ok,missing=candidate_is_qualified(c)
        if c.get("verdict")=="VERIFIED AS LKG":
            if not ok: e.append(p+" falsely claims VERIFIED AS LKG; missing/invalid: "+", ".join(missing))
            else: verified.add(c.get("surface"))
        elif c.get("verdict")!="NOT VERIFIED AS LKG": e.append(p+".verdict invalid")
        if c.get("terminal_status") not in {"SUCCESS","FAILURE","CANCELLED","TIMED_OUT"}: e.append(p+".terminal_status must be terminal")
        if c.get("source_sha") is not None and (not isinstance(c["source_sha"],str) or not S40.fullmatch(c["source_sha"])): e.append(p+".source_sha must be null or full lowercase SHA")
        if not aware(c.get("observed_at")): e.append(p+".observed_at must be timezone-aware")
        if not isinstance(c.get("evidence"),str) or not c["evidence"].strip(): e.append(p+".evidence required")
    sv=d.get("surface_verdicts")
    if not isinstance(sv,dict): e.append("surface_verdicts must be object")
    else:
        for s in ("API","Web"):
            want="VERIFIED AS LKG" if s in verified else "NOT VERIFIED AS LKG"
            if sv.get(s)!=want: e.append("surface_verdicts."+s+" must be "+want)
    if d.get("rollback_authorization")!="NOT AUTHORIZED": e.append("rollback_authorization must remain NOT AUTHORIZED")
    if d.get("live_rehearsal")!="NOT RUN": e.append("live_rehearsal must remain NOT RUN")
    return e
def main():
    p=Path(sys.argv[1]) if len(sys.argv)>1 else DEFAULT
    try: d=json.loads(p.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError) as ex: print("ERROR:",ex,file=sys.stderr); return 2
    errors=validate_inventory(d)
    if errors:
        for x in errors: print("FAIL:",x,file=sys.stderr)
        return 1
    print(f"PASS: {len(d['candidates'])} candidates; API and Web remain NOT VERIFIED AS LKG.")
    return 0
if __name__=="__main__": raise SystemExit(main())
