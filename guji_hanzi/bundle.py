# -*- coding: utf-8 -*-
"""把导出目录打成确定性的 tar.gz（同一目录 ⇒ 逐字节同一个包），按 sha256 放 R2 给网站的发布流程取。

    sha = bundle(site_dir, "zi.tar.gz")      # 返回包的 sha256

确定性：文件按路径排序、时间戳 0、属主 0、权限 644／755、gzip 头不写时间与文件名。
"""
from __future__ import annotations

import gzip
import hashlib
import io
import tarfile
from pathlib import Path


def bundle(src, dest) -> str:
    src, dest = Path(src), Path(dest)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for p in sorted(src.rglob("*"), key=lambda q: q.relative_to(src).as_posix()):
                rel = p.relative_to(src).as_posix()
                ti = tarfile.TarInfo(rel)
                ti.mtime = 0
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = ""
                if p.is_dir():
                    ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                    tar.addfile(ti)
                else:
                    data = p.read_bytes()
                    ti.size, ti.mode = len(data), 0o644
                    tar.addfile(ti, io.BytesIO(data))
    dest.write_bytes(buf.getvalue())
    return hashlib.sha256(buf.getvalue()).hexdigest()


__all__ = ["bundle"]
