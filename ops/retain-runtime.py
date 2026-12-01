#!/usr/bin/env python3
"""Scoped iCommand360 two-release retention; default dry-run."""
import argparse,fcntl,hashlib,json,os,re,stat,subprocess,tempfile,time
from pathlib import Path
ROOT=Path("/home/lightworld/webapps/cedar-command360")
RUNTIME=ROOT/"runtime"
RELEASES=RUNTIME/"releases"
REPO="christianagbotah/icommand360"
VERIFIER=Path(__file__).with_name("verify-runtime-archive.py")
UNITS=("cedar-command360-api.service","cedar-command360-web.service","cedar-command360-db.service")
LOCKS=("/run/lock/icommand360-deploy.lock","/run/lock/lightworld-deploy/heavy-deploy.lock")
SHA=re.compile(r"[a-f0-9]{40}")
TAG=re.compile(r"icommand360-v\d+\.\d+\.\d+")
ROOTS=tuple(map(Path,("/home/lightworld/webapps","/home/lightworld/releases","/home/lightworld/.worktrees","/home/lightworld/worktrees","/home/lightworld/workspaces","/home/lightworld/deployments","/home/lightworld/archive","/home/lightworld/src","/home/lightworld/dev","/home/lightworld/work","/home/lightworld/uat","/home/lightworld/builds","/home/lightworld/.qa","/var/lib/lightworld-deploy/workspaces","/opt/github-runners","/root","/tmp","/var/tmp","/etc/systemd","/etc/nginx","/etc/cron.d","/var/spool/cron","/usr/local/apps/nginx/etc","/usr/local/apps/apache2/etc","/usr/local/etc")))
CONFIG=tuple(map(Path,("/etc/systemd","/etc/nginx","/etc/cron.d","/var/spool/cron","/usr/local/apps/nginx/etc","/usr/local/apps/apache2/etc","/usr/local/etc","/etc/icommand360","/root/.pm2/dump.pm2","/home/lightworld/.pm2/dump.pm2","/etc/crontab")))
SKIP={".git","node_modules","python-deps",".next",".cache",".local","private-evidence","db","media","uploads","backups","venv",".venv","logs"}
def run(*args,timeout=40):
    return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=timeout).strip()
def gh(path):
    return json.loads(run("gh","api","repos/"+REPO+"/"+path))
def disk():
    s=os.statvfs("/")
    return {"used":(s.f_blocks-s.f_bfree)*s.f_frsize,"available":s.f_bavail*s.f_frsize}
def within(value,path):
    return value==str(path) or value.startswith(str(path)+"/")
def pointer(name):
    link=RUNTIME/name
    if not link.is_symlink():raise ValueError("Missing pointer")
    path=link.resolve(strict=True)
    if path.parent!=RELEASES.resolve() or not SHA.fullmatch(path.name):raise ValueError("Invalid pointer")
    return path
def asset(path,protected=False):
    if not SHA.fullmatch(path.name) or path.is_symlink() or not path.is_dir():raise ValueError("Invalid release directory")
    data=json.loads((path/"manifest.json").read_text())
    if any(data.get(k)!=v for k,v in {"application":"icommand360","source_sha":path.name,"python_dependencies":"python-deps"}.items()):raise ValueError("Manifest mismatch")
    marker=path/".github-verified"
    if not marker.is_file() and not protected:marker=path/".migration-stage-only"
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size>256:raise ValueError("Missing verification marker")
    tag=marker.read_text().strip()
    for other in (path/".github-verified",path/".migration-stage-only"):
        if other.exists() and (other.is_symlink() or not other.is_file() or other.stat().st_size>256 or other.read_text().strip()!=tag):
            raise ValueError("Conflicting verification markers")
    if not TAG.fullmatch(tag):raise ValueError("Invalid tag")
    ref=gh("git/ref/tags/"+tag)["object"]
    if ref["type"]=="tag":ref=gh("git/tags/"+ref["sha"])["object"]
    if ref["type"]!="commit" or ref["sha"]!=path.name:raise ValueError("Tag SHA mismatch")
    release=gh("releases/tags/"+tag)
    if release["draft"] or release["prerelease"]:raise ValueError("Unpublished release")
    assets={a["name"]:a for a in release["assets"]}
    name="icommand360-runtime-"+path.name+".tar.gz"
    bundle,receipt=assets[name],assets["SHA256SUMS"]
    for a in (bundle,receipt):
        if a["state"]!="uploaded" or not re.fullmatch(r"sha256:[a-f0-9]{64}",a.get("digest") or ""):raise ValueError("Missing artifact digest")
    if not 1000<bundle["size"]<200*1024**2 or not 0<receipt["size"]<512:raise ValueError("Unexpected artifact size")
    return tag,name,bundle,receipt
CACHE_RELATIVE=Path("frontend/.next/server/route-cache")
CACHE_MISMATCH="RUNTIME_VERIFICATION_FAILED: Unexpected extracted entry: "+str(CACHE_RELATIVE)
CACHE_HOLD=Path("/root")

def preserve_generated_cache(path,recheck):
    """Preserve only the known extra Next route cache, then verify every byte.
    Called under both deployment locks, only in apply mode and never on current.
    """
    if path==pointer("current") or process_refs(path) or configured(path) or mounted(path):
        raise ValueError("Cache recovery refused for active or referenced release")
    cache=path/CACHE_RELATIVE
    if not cache.is_dir() or cache.is_symlink() or cache.resolve()!=cache or linked({cache}) or mounted(cache):
        raise ValueError("Unsafe generated cache path")
    count=0;size=0
    for entry in cache.rglob("*"):
        st=entry.lstat();count+=1
        if stat.S_ISREG(st.st_mode) and st.st_nlink==1:size+=st.st_size
        elif not stat.S_ISDIR(st.st_mode):raise ValueError("Unsafe generated cache entry")
        if count>10000 or size>64*1024**2:raise ValueError("Generated cache exceeds preservation bounds")
    hold=Path(tempfile.mkdtemp(prefix="icommand360-retained-route-cache-"+path.name[:12]+".",dir=CACHE_HOLD))
    dest=hold/"route-cache"
    if cache.stat().st_dev!=hold.stat().st_dev:
        hold.rmdir()
        raise ValueError("Cache preservation requires atomic same-filesystem rename")
    os.rename(cache,dest)
    try:
        recheck()
    except BaseException:
        if not cache.exists() and not cache.is_symlink():
            os.rename(dest,cache)
            hold.rmdir()
        else:
            print("CACHE_PRESERVED_RESTORE_REQUIRED",path.name,str(hold),flush=True)
        raise
    print("GENERATED_CACHE_PRESERVED",path.name,str(hold),"bytes="+str(size),flush=True)

def verify(path,protected=False,compare=True,apply=False):
    tag,name,bundle,receipt=asset(path,protected)
    if disk()["available"]<2*1024**3+bundle["size"]:raise ValueError("No transient space")
    with tempfile.TemporaryDirectory(prefix="icommand360-retention-") as tmp:
        run("gh","release","download",tag,"--repo",REPO,"--pattern",name,"--pattern","SHA256SUMS","--dir",tmp,timeout=180)
        base=Path(tmp); raw=(base/"SHA256SUMS").read_bytes()
        checksum=bundle["digest"].split(":")[1]
        if hashlib.sha256(raw).hexdigest()!=receipt["digest"].split(":")[1] or raw!=(checksum+"  "+name+"\n").encode():raise ValueError("Checksum receipt mismatch")
        args=["python3",str(VERIFIER),str(base/name),path.name,checksum]
        if compare:args+=["--tree",str(path)]
        # Only safe archive verifier diagnostics; not arbitrary service/config output.
        def recheck():
            result=subprocess.run(args,capture_output=True,text=True,timeout=180)
            if result.returncode:raise ValueError(result.stderr.strip()[:240] or "Archive verification failed")
        try:recheck()
        except ValueError as exc:
            if not (apply and compare and str(exc)==CACHE_MISMATCH):raise
            preserve_generated_cache(path,recheck)
    print("RECOVERABLE",tag,path.name,"sha256="+checksum,"tree="+str(compare),flush=True)
    return tag
def health(current):
    for u in UNITS:run("systemctl","is-active","--quiet",u)
    for u,leaf in zip(UNITS,("backend","frontend")):
        pid=run("systemctl","show",u,"-p","MainPID","--value")
        if not pid.isdigit() or int(pid)<=1 or Path("/proc",pid,"cwd").resolve()!=current/leaf:raise ValueError("Process release mismatch")
    for url,code in (("https://icommand360.lightworldtech.com/","200"),("http://127.0.0.1:8184/api/v1/health/","200"),("https://icommand360.lightworldtech.com/api/v1/me/","403")):
        if run("curl","-sS","--max-time","10","-o","/dev/null","-w","%{http_code}",url)!=code:raise ValueError("Health check failed")
    run("/usr/local/apps/pgsql18/bin/pg_isready","-h","127.0.0.1","-p","55460")
    if pointer("current")!=current:raise ValueError("Current changed")
def schema(path):
    code='''set -Eeuo pipefail
cd "$ICOMMAND_RETENTION_RELEASE/backend"
set -a
source /home/lightworld/webapps/cedar-command360/backend/.env
set +a
export PYTHONPATH="$ICOMMAND_RETENTION_RELEASE/python-deps"
export PYTHONDONTWRITEBYTECODE=1
export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
/usr/bin/python3.11 manage.py check --verbosity 0
/usr/bin/python3.11 manage.py migrate --check --noinput --verbosity 0'''
    run("runuser","-u","lightworld","--","env","ICOMMAND_RETENTION_RELEASE="+str(path),"/bin/bash","-c",code,timeout=60)
    print("DATABASE_SCHEMA_COMPATIBLE",path.name,flush=True)
def process_refs(path):
    needle=str(path).encode()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():continue
        for field in ("cwd","root","exe"):
            try:
                if within(os.readlink(proc/field),path):return True
            except (FileNotFoundError,ProcessLookupError):pass
        for field in ("cmdline","maps"):
            try:
                if needle in (proc/field).read_bytes():return True
            except (FileNotFoundError,ProcessLookupError):pass
        try:
            for fd in (proc/"fd").iterdir():
                try:
                    if within(os.readlink(fd),path):return True
                except (FileNotFoundError,ProcessLookupError):pass
        except (FileNotFoundError,ProcessLookupError):pass
    return False
def linked(candidates):
    found=set()
    def visit(p,depth):
        if p.is_symlink():
            try:dest=str(p.resolve())
            except RuntimeError:return
            found.update(x for x in candidates if within(dest,x))
        elif depth>=0 and p.is_dir() and p!=RELEASES and p.name not in SKIP:
            for child in p.iterdir():
                if child.is_symlink() or child.is_dir():visit(child,depth-1)
    for p in ROOTS:visit(p,5)
    return found
def configured(path):
    approval=Path("/etc/icommand360/release-approval.json")
    if approval.exists():
        if approval.is_symlink() or not approval.is_file() or approval.stat().st_size>65536:
            raise ValueError("Unverifiable active approval")
        # An approved staged release must survive until activation.
        if path.name.encode() in approval.read_bytes():return True
    needle=str(path).encode()
    for root in CONFIG:
        if not root.exists():continue
        for f in ([root] if root.is_file() else root.rglob("*")):
            try:
                if f.is_file() and f.stat().st_size<4*1024**2 and needle in f.read_bytes():return True
            except FileNotFoundError:pass
    return False
def mounted(path):
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        target=re.sub(r"\\([0-7]{3})",lambda m:chr(int(m.group(1),8)),line.split()[4])
        if within(target,path):return True
    return False
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--wait-lock",type=int,default=0)
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit("Root required")
    if not 0<=args.wait_lock<=300:raise SystemExit("Invalid lock wait")
    deadline=time.monotonic()+args.wait_lock
    while True:
        locks=[]
        try:
            for path in LOCKS:
                fd=os.open(path,os.O_RDWR|os.O_NOFOLLOW);locks.append(fd)
                if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError("Unexpected lock type")
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            break
        except BlockingIOError:
            for fd in locks:os.close(fd)
            if time.monotonic()>=deadline:
                print("Deployment lock busy; no cleanup",flush=True)
                raise SystemExit(75)
            time.sleep(min(5,max(0,deadline-time.monotonic())))
    before=disk();print("BEFORE",json.dumps(before),flush=True)
    current,rollback=pointer("current"),pointer("rollback")
    if current==rollback:raise ValueError("Distinct rollback required")
    health(current);schema(current);schema(rollback)
    verify(current,True,False);verify(rollback,True,True,args.apply)
    print("PROTECTED",current.name,rollback.name,flush=True)
    candidates=sorted(p for p in RELEASES.iterdir() if p not in (current,rollback) and p.is_dir() and not p.is_symlink() and SHA.fullmatch(p.name))
    refs=linked(candidates);removed=0;total=0
    for path in candidates:
        try:
            if path in refs or configured(path) or process_refs(path) or mounted(path):raise ValueError("External reference or mount")
            tag=verify(path,False,True,args.apply)
            size=int(run("du","-sxB1",str(path),timeout=60).split()[0])
            if pointer("current")!=current or pointer("rollback")!=rollback:raise ValueError("Pointers changed")
            if process_refs(path) or mounted(path) or configured(path):raise ValueError("Reference appeared")
        except (ValueError,OSError,KeyError,subprocess.SubprocessError) as exc:
            print("PRESERVED",path.name,type(exc).__name__,str(exc)[:250],flush=True)
            continue
        # Abort the whole batch if health or the delete operation fails.
        if args.apply:
            health(current)
            if linked({path}) or process_refs(path) or configured(path) or mounted(path):
                print("PRESERVED",path.name,"new external reference",flush=True)
                continue
            run("rm","-rf","--one-file-system","--",str(path),timeout=120)
            if path.exists():raise ValueError("Removal incomplete")
            removed+=1;total+=size
            print("REMOVED",tag,path.name,"allocated_bytes="+str(size),flush=True)
            health(current)
        else:print("ELIGIBLE",tag,path.name,"allocated_bytes="+str(size),flush=True)
    after=disk();health(current)
    print("AFTER",json.dumps(after),"removed="+str(removed),"allocated_removed="+str(total),"net_used_reduction="+str(before["used"]-after["used"]),flush=True)
    print("RETAINED",*[p.name for p in sorted(RELEASES.iterdir()) if p.is_dir()],flush=True)
if __name__=="__main__":main()
