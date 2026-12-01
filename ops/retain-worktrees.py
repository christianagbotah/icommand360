#!/usr/bin/env python3
"""Bounded, project-only linked-worktree cleanup. Never removes canonical checkout."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import time
from urllib.parse import quote

PROJECT=Path("/home/lightworld/webapps/cedar-command360")
ALLOWED=(Path("/home/lightworld/.worktrees/icommand360"),Path("/home/lightworld/worktrees/icommand360"))
REPO="christianagbotah/icommand360"
SHA=re.compile(r"[a-f0-9]{40}")
MIN_AGE=14*86400
MAX_ENTRIES=100000
MAX_REMOVE=3
RET=runpy.run_path(str(Path(__file__).with_name("retain-runtime.py")))

def git(path,*args):
    return subprocess.check_output(["runuser","-u","lightworld","--","git","--no-optional-locks",
        "-C",str(path),*args],stderr=subprocess.DEVNULL,timeout=90)

def parse_worktrees(data):
    rows=[]
    for block in data.split(b"\0\0"):
        if not block.strip(b"\0"):continue
        row={}
        for line in block.strip(b"\0").split(b"\0"):
            key,_,value=line.decode("utf-8",errors="strict").partition(" ")
            if key in row or key not in ("worktree","HEAD","branch","detached","locked","prunable","bare"):
                raise ValueError("Unexpected Git worktree metadata")
            row[key]=value
        if "worktree" not in row:raise ValueError("Missing worktree path")
        rows.append(row)
    return rows

def eligible_path(path):
    return (path!=PROJECT and path.is_absolute() and path.is_dir() and not path.is_symlink() and
            path.resolve()==path and path.parent in ALLOWED and
            bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}",path.name)))

def exact_remote():
    url=git(PROJECT,"remote","get-url","origin").decode().strip()
    if url not in ("https://github.com/"+REPO,"https://github.com/"+REPO+".git",
                   "git@github.com:"+REPO+".git","ssh://git@github.com/"+REPO+".git"):
        raise ValueError("Canonical origin is not the expected GitHub repository")

def remote_recoverable(sha,branch):
    if not SHA.fullmatch(sha):return False
    try:
        data=RET["gh"]("compare/"+sha+"...main")
        if data.get("status") in ("identical","ahead") and data.get("behind_by")==0:
            return True
    except (ValueError,KeyError,subprocess.SubprocessError):pass
    if branch.startswith("refs/heads/"):
        try:
            obj=RET["gh"]("git/ref/"+quote(branch[5:],safe="/"))["object"]
            return obj["type"]=="commit" and obj["sha"]==sha
        except (ValueError,KeyError,subprocess.SubprocessError):pass
    return False

def scan_tree(path,cutoff):
    count=0
    pending=[path]
    while pending:
        p=pending.pop()
        st=p.lstat();count+=1
        if count>MAX_ENTRIES or st.st_mtime>cutoff:
            raise ValueError("Recent or oversized worktree")
        if stat.S_ISDIR(st.st_mode):
            pending.extend(p.iterdir())
        elif not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
            raise ValueError("Symlink, special file or shared inode")

def check_identity(path,row):
    sha=row.get("HEAD","")
    if not SHA.fullmatch(sha) or git(path,"rev-parse","HEAD").decode().strip()!=sha:
        raise ValueError("Worktree HEAD changed")
    if Path(git(path,"rev-parse","--show-toplevel").decode().strip())!=path:
        raise ValueError("Worktree top-level differs")
    common=Path(git(path,"rev-parse","--path-format=absolute","--git-common-dir").decode().strip())
    metadata=Path(git(path,"rev-parse","--absolute-git-dir").decode().strip())
    if common.resolve()!=PROJECT/".git" or metadata.parent!=PROJECT/".git/worktrees" or metadata.resolve()!=metadata:
        raise ValueError("Worktree is not registered to canonical project")
    branch=row.get("branch","")
    actual=git(path,"rev-parse","--symbolic-full-name","HEAD").decode().strip()
    if (branch and actual!=branch) or (not branch and actual!="HEAD"):
        raise ValueError("Worktree branch changed")
    return metadata

def clean(path):
    # Include ignored files: unknown ignored content may be credentials,
    # private data or non-reproducible local builds. Never force-remove it.
    if git(path,"status","--porcelain=v1","-z","--untracked-files=all","--ignored=matching"):
        raise ValueError("Modified, untracked or ignored content")
    entries=git(path,"ls-files","--stage","-z")
    if any(line.startswith((b"160000 ",b"120000 ")) for line in entries.split(b"\0")):
        raise ValueError("Submodule or tracked symbolic link")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit("Root operator required")
    locks=[]
    try:
        for name in RET["LOCKS"]:
            fd=os.open(name,os.O_RDWR|os.O_NOFOLLOW);locks.append(fd)
            if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError("Unexpected lock")
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit(75)
    current=RET["pointer"]("current");RET["health"](current);exact_remote()
    before=RET["disk"]();removed=0;allocated=0
    rows=parse_worktrees(git(PROJECT,"worktree","list","--porcelain","-z"))
    if not rows or Path(rows[0]["worktree"])!=PROJECT:raise ValueError("Missing canonical worktree")
    candidates=[]
    for row in rows[1:]:
        path=Path(row["worktree"])
        if any(k in row for k in ("locked","prunable","bare")) or not eligible_path(path):
            print("PRESERVED_WORKTREE",path,"locked, missing or outside approved project roots",flush=True);continue
        candidates.append((path,row))
    linked=RET["linked"]({path for path,_ in candidates}) if candidates else set()
    for path,row in candidates:
        if removed>=MAX_REMOVE:break
        try:
            if path in linked or RET["process_refs"](path) or RET["configured"](path) or RET["mounted"](path):
                raise ValueError("Worktree referenced or mounted")
            metadata=check_identity(path,row)
            cutoff=time.time()-MIN_AGE
            # Check age before Git status can refresh any metadata.
            scan_tree(path,cutoff);scan_tree(metadata,cutoff)
            clean(path)
            if not remote_recoverable(row["HEAD"],row.get("branch","")):
                raise ValueError("Exact commit is not proven reachable on GitHub")
            size=int(RET["run"]("du","-sxB1",str(path),timeout=60).split()[0])
            if not args.apply:
                print("ELIGIBLE_WORKTREE",path,row["HEAD"],size,flush=True);continue
            RET["health"](current)
            if RET["linked"]({path}) or RET["process_refs"](path) or RET["configured"](path) or RET["mounted"](path):
                raise ValueError("New external reference")
            check_identity(path,row);clean(path)
            # Normal non-forced Git removal; canonical repository remains.
            git(PROJECT,"worktree","remove","--",str(path))
            if path.exists():raise ValueError("Worktree removal incomplete")
            removed+=1;allocated+=size
            print("REMOVED_WORKTREE",path,row["HEAD"],size,flush=True)
            RET["health"](current)
        except (ValueError,OSError,KeyError,subprocess.SubprocessError) as exc:
            print("PRESERVED_WORKTREE",path,type(exc).__name__,str(exc)[:180],flush=True)
    # Never prune stale metadata of an unverified missing/dirty worktree.
    # Normal worktree remove already clears metadata for removed candidates.
    stale=git(PROJECT,"worktree","prune","--dry-run","--verbose","--expire=14.days.ago")
    if stale:print("STALE_METADATA_REQUIRES_REVIEW",flush=True)
    elif args.apply:git(PROJECT,"worktree","prune","--expire=14.days.ago")
    RET["health"](current);after=RET["disk"]()
    print("WORKTREE_RETENTION_SUMMARY",json.dumps({"removed":removed,"allocated_removed":allocated,
        "before":before,"after":after,"net_used_reduction":before["used"]-after["used"]}),flush=True)
if __name__=="__main__":main()
