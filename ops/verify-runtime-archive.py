#!/usr/bin/env python3
"""Validate an exact release and compare an extracted tree before reuse.
No extraction, execution, deletion or production database access.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import tarfile

MARKERS={".github-verified",".migration-stage-only"}
REQUIRED={"manifest.json","frontend/server.js","backend/manage.py","backend/config/wsgi.py",
          "python-deps/django/__init__.py","python-deps/gunicorn/__init__.py"}
MAX_MEMBERS=100000
MAX_BYTES=2*1024**3


def digest(stream):
    h=hashlib.sha256()
    while True:
        part=stream.read(1024*1024)
        if not part:return h.hexdigest()
        h.update(part)


def name_ok(name):
    path=PurePosixPath(name)
    return (bool(name) and name!="." and not path.is_absolute() and ".." not in path.parts
            and str(path)==name and not any(ord(c)<32 or ord(c)==127 for c in name))


def inspect(archive,source):
    if not re.fullmatch(r"[a-f0-9]{40}",source):
        raise ValueError("Invalid source SHA.")
    entries={}
    total=0
    for member in archive:
        name=member.name
        if not name_ok(name) or name in entries or name in MARKERS:
            raise ValueError("Unsafe, duplicate or reserved archive member.")
        if len(entries)>=MAX_MEMBERS:
            raise ValueError("Archive member limit exceeded.")
        if member.mode & 0o7000:
            raise ValueError("Unexpected privileged archive mode.")
        if member.isfile():
            total+=member.size
            if member.size<0 or total>MAX_BYTES:
                raise ValueError("Archive expansion limit exceeded.")
            entries[name]=("file",member)
        elif member.isdir():entries[name]=("dir",member)
        elif member.issym():
            link=member.linkname
            target=posixpath.normpath(posixpath.join(posixpath.dirname(name),link))
            if (not link or posixpath.isabs(link) or not name_ok(target) or
                    any(ord(c)<32 or ord(c)==127 for c in link)):
                raise ValueError("Unsafe archive symlink.")
            entries[name]=("link",member)
        else:raise ValueError("Unexpected archive entry type.")
    # Never extract entries below a symlink (including a symlink declared later).
    for name in entries:
        for parent in PurePosixPath(name).parents:
            if str(parent)==".":
                continue
            if str(parent) not in entries or entries[str(parent)][0]!="dir":
                raise ValueError("Archive parent is not an explicit real directory.")
    # Resolve the entire symlink chain, including links inside target paths.
    def resolve(path):
        parts=list(PurePosixPath(path).parts)
        resolved=[]
        hops=0
        while parts:
            part=parts.pop(0)
            if part in ("","."):continue
            if part=="..":
                if not resolved:raise ValueError("Archive symlink escapes.")
                resolved.pop()
                continue
            key="/".join([*resolved,part])
            if key not in entries:
                raise ValueError("Dangling archive symlink.")
            kind,m=entries[key]
            if kind=="link":
                hops+=1
                if hops>40:raise ValueError("Archive symlink cycle.")
                # Keep the containing directory, and process .. AFTER resolving
                # each target component. Lexical normpath alone is insufficient.
                parts=m.linkname.split("/")+parts
            else:
                if parts and kind!="dir":raise ValueError("Archive symlink traverses a file.")
                resolved.append(part)
        if not resolved:raise ValueError("Archive symlink points at runtime root.")
        return "/".join(resolved)
    for name,(kind,_) in entries.items():
        if kind=="link":resolve(name)
    if any(name not in entries or entries[name][0]!="file" for name in REQUIRED):
        raise ValueError("Incomplete runtime archive.")
    manifest=entries["manifest.json"][1]
    if manifest.size>65536:raise ValueError("Oversized manifest.")
    data=json.load(archive.extractfile(manifest))
    expected={"schema_version":1,"application":"icommand360","source_sha":source,
              "frontend_entry":"frontend/server.js","backend_entry":"backend/config/wsgi.py",
              "backend_python":"3.11","python_dependencies":"python-deps","deployment":"github-built-runtime"}
    if any(data.get(k)!=v for k,v in expected.items()):
        raise ValueError("Unexpected runtime manifest.")
    return entries


def compare(archive,entries,root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Runtime directory must be a real directory.")
    if root.lstat().st_mode & 0o7000:
        raise ValueError("Unexpected privileged extracted root mode.")
    seen=set()
    def walk_error(error):
        raise error
    # Do not silently skip unreadable directories or compare through directory links.
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
        for basename in dirs+files:
            path=Path(directory)/basename
            name=path.relative_to(root).as_posix()
            st=path.lstat()
            if st.st_mode & 0o7000:
                raise ValueError("Unexpected privileged extracted mode: "+name)
            if stat.S_ISREG(st.st_mode) and st.st_nlink!=1:
                raise ValueError("Unexpected extracted hardlink: "+name)
            if name in MARKERS:
                if not stat.S_ISREG(st.st_mode) or st.st_size>256:
                    raise ValueError("Unsafe runtime marker.")
                continue
            if name not in entries:
                raise ValueError("Unexpected extracted entry: "+name)
            kind,member=entries[name]
            if kind=="link":
                if not stat.S_ISLNK(st.st_mode) or os.readlink(path)!=member.linkname:
                    raise ValueError("Extracted symlink mismatch: "+name)
            elif kind=="dir":
                if not stat.S_ISDIR(st.st_mode):raise ValueError("Extracted directory mismatch: "+name)
            else:
                if not stat.S_ISREG(st.st_mode) or st.st_size!=member.size:
                    raise ValueError("Extracted file type/size mismatch: "+name)
                if bool(st.st_mode & 0o111)!=bool(member.mode & 0o111):
                    raise ValueError("Extracted executable mode mismatch: "+name)
            seen.add(name)
    if seen!=set(entries):
        raise ValueError("Extracted runtime incomplete.")
    # Compare in archive order, avoiding repeated backwards gzip seeks.
    for name,(kind,member) in entries.items():
        if kind!="file":continue
        with (root/name).open("rb") as actual,archive.extractfile(member) as expected:
            if digest(actual)!=digest(expected):
                raise ValueError("Extracted content mismatch: "+name)


def verify(bundle,source,checksum,root=None):
    with Path(bundle).open("rb") as stream:
        if not re.fullmatch(r"[a-f0-9]{64}",checksum) or digest(stream)!=checksum:
            raise ValueError("Archive SHA-256 mismatch.")
        stream.seek(0)
        with tarfile.open(fileobj=stream,mode="r:gz") as archive:
            entries=inspect(archive,source)
            if root is not None:compare(archive,entries,root)
            return len(entries)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("bundle")
    parser.add_argument("source")
    parser.add_argument("checksum")
    parser.add_argument("--tree")
    args=parser.parse_args()
    try:
        count=verify(args.bundle,args.source,args.checksum,args.tree)
    except (ValueError,OSError,tarfile.TarError,TypeError) as exc:
        raise SystemExit("RUNTIME_VERIFICATION_FAILED: "+str(exc))
    print("RUNTIME_ARCHIVE_VERIFIED entries="+str(count)+" tree="+("checked" if args.tree else "not_requested"))


if __name__=="__main__":main()
