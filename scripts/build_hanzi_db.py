"""构建 hanzi 库、发布、核对可复现、上传 R2、跑检查。

    python scripts/build_hanzi_db.py --verify                  # 按当前清单取回原始资料重建，核对与仓里逐字节相同
    python scripts/build_hanzi_db.py --pending                 # 小表里哪些边还没进当前版库
    python scripts/build_hanzi_db.py --fetch [--zi-dir DIR]    # 下载上游最新的原始资料，构建并发布到 config/hanzi/
    python scripts/build_hanzi_db.py --check --report out.json   # 对当前清单跑 A1 重放、A4 速度
    GUJI_DATA_TOKEN=<正式令牌> python scripts/build_hanzi_db.py --no-build --upload

- 原始资料 `$GUJI_DATA_HOME/_shared/hanzi/src/`（`--src` 可改），不进 git，`--upload` 时按 sha 进 R2；
- 构建产出先落 `$GUJI_DATA_HOME/_shared/hanzi/build/`，再发布：核心包 tsv 与清单写进本仓
  `config/hanzi/`（进 git），部件包 tsv 放本机 blob 缓存；
- `--upload` 把清单里的全部文件和原始资料经 guji-data Worker 传进 R2 正式桶（按 sha、txt 后缀，已有跳过）。
  **要正式令牌、要装 guji-manager，每次上传前先得到 Sheldon 明确同意。** 没上传的版本别的机器取不到部件包，
  所以新版的 PR 在上传之后才合；
- `--zi-dir` 给字统网缓存目录（`U+XXXX.json`）：先把其中的族汇总进原始资料 `zi-families.jsonl`；
- `--verify` 不动仓里的文件：原始资料按清单的 sha 取回（公开域名，不要令牌），构建到临时目录后比较。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from guji_hanzi import HanziDB  # noqa: E402
from guji_hanzi import schema as S  # noqa: E402
from guji_hanzi.build import (  # noqa: E402
    CFG_INPUTS,
    HANZI_CFG,
    ZI_FILE,
    ZIBIAO_CODES_FILE,
    ZIBIAO_FILE,
    build,
    data_root,
    fetch_raw,
    fetch_sources,
    frozen_inputs,
    pending_edges,
    publish,
    sha256_file,
    zi_jsonl,
    zibiao_codes,
    zibiao_condense,
)
from guji_hanzi.pack import Pack, read_manifest  # noqa: E402


def verify(src: Path, repo: Path = REPO, fetch=None) -> list[str]:
    """按仓里当前清单取回原始资料 → 构建到临时目录 → 与仓里比较。返回不一致的条目（空＝逐字节相同）。

    输入都按「当时那一份」：原始资料按清单 `raw` 的 sha 取；小表用 `config/hanzi/inputs/<版本>/` 的快照
    （没留快照的版本用仓里现在的，那样小表后来改过就会对不上）；形近对表按清单的 sha 认。
    比三样：清单全文、核心包每个 tsv、清单里每个文件的 sha（部件包不在仓里，凭清单的 sha 核）。"""
    cur = read_manifest(repo=repo)
    fetch_raw(cur, src, fetch)
    bad: list[str] = []
    pk = Pack(repo=repo, fetch=fetch)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        only = Path(td) / "src"                       # 只拿清单点名的那几个文件，免得目录里别的东西混进来
        only.mkdir()
        for name in cur.get("raw", {}):
            shutil.copyfile(src / name, only / name)
        cfg = Path(td) / "repo" / "config"
        frozen = frozen_inputs(cur["version"], repo)
        for rel in CFG_INPUTS:
            p = (frozen or repo / "config") / rel
            if p.exists():
                (cfg / rel).parent.mkdir(parents=True, exist_ok=True)
                (cfg / rel).write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
        for key, f in cur["files"].items():
            if "path" in f:                           # 形近对表：仓里的 sha 对就用，否则按 sha 取那一版
                q = cfg.parent / f["path"]
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_bytes(pk._file(key, f).read_bytes().replace(b"\r\n", b"\n"))
        m = build(only, cfg, out, release=cur.get("release", ""), prev=cur.get("prev", ""),
                  builder=cur.get("builder", 2))
        if m["version"] != cur["version"]:
            bad.append(f"版本号 {m['version']} ≠ 仓里 {cur['version']}")
        if (out / "manifest.json").read_bytes() != \
                (repo / HANZI_CFG / "manifest.json").read_bytes().replace(b"\r\n", b"\n"):
            bad.append("manifest.json 字节不同")
        for key, f in sorted(cur["files"].items()):
            got = m["files"].get(key, {}).get("sha256")
            if got != f["sha256"]:
                bad.append(f"{key} sha 不同")
            if f["pack"] == "core" and "path" not in f:
                if (out / key).read_bytes() != (repo / HANZI_CFG / key).read_bytes().replace(b"\r\n", b"\n"):
                    bad.append(f"{key} 字节不同")
    return bad


def _by_tag(s: set) -> dict[str, int]:
    return dict(sorted(Counter(t for *_, t in s).items()))


def check_variants(db: HanziDB, path: Path) -> dict:
    """A1：导出与现役 variants.json 逐对比较。"""
    cur = json.loads(path.read_text(encoding="utf-8"))
    new = db.export_variants_json()
    out: dict = {}
    for part in ("pairs", "directed"):
        old_set = {(a, b, t) for a, bs in cur[part].items() for b, ts in bs.items() for t in ts}
        new_set = {(a, b, t) for a, bs in new[part].items() for b, ts in bs.items() for t in ts}
        only_old = old_set - new_set
        only_new = new_set - old_set
        out[part] = {
            "old": len(old_set), "new": len(new_set), "same": len(old_set & new_set),
            "only_old": len(only_old), "only_new": len(only_new),
            "only_old_by_tag": _by_tag(only_old), "only_new_by_tag": _by_tag(only_new),
            "only_old_sample": ["".join(x[:2]) + ":" + x[2] for x in sorted(only_old)[:30]],
            "only_new_sample": ["".join(x[:2]) + ":" + x[2] for x in sorted(only_new)[:30]],
            "local_missing": sorted("".join(x[:2]) for x in only_old if x[2].startswith("local:")),
        }
    return out


def bench(db: HanziDB, chars: list[str]) -> dict:
    """A4：family()／pool() 的单字耗时。"""
    out = {}
    for name, fn in (("family", lambda c: db.family(c)), ("pool", lambda c: db.pool([c])),
                     ("by_components", lambda c: db.by_components(db.components(c)[:2]))):
        ts = []
        for c in chars:
            t = time.perf_counter()
            fn(c)
            ts.append((time.perf_counter() - t) * 1000)
        ts.sort()
        out[name] = {"n": len(ts), "p50_ms": round(ts[len(ts) // 2], 3),
                     "p99_ms": round(ts[int(len(ts) * 0.99) - 1], 3), "max_ms": round(ts[-1], 3)}
    return out


def upload(src: Path) -> dict:
    """清单里的全部文件（核心包、部件包、形近对表）与原始资料 → R2 正式桶（txt 后缀，按 sha，已有跳过）。"""
    try:
        from guji_manager.datastore.r2 import upload_files
    except ImportError as e:
        raise SystemExit("上传要装 guji-manager（`pip install -e ../guji-manager`）") from e
    pk = Pack()
    files = {f["sha256"]: pk._file(k, f) for k, f in pk.manifest["files"].items()}
    for name, f in pk.manifest["raw"].items():
        p = src / name
        if p.exists() and sha256_file(p) == f["sha256"]:
            files[f["sha256"]] = p
        else:
            print(f"  原始资料 {name} 本机没有或 sha 对不上，跳过")
    return upload_files({k: str(v) for k, v in files.items()}, bucket="main", ext="txt")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=None, help="原始资料目录（缺省 <库根>/src）")
    ap.add_argument("--verify", action="store_true", help="按当前清单重建并核对逐字节相同（不动仓里的文件）")
    ap.add_argument("--pending", action="store_true", help="列出小表里还没进当前版库的边（不联网、不构建）")
    ap.add_argument("--fetch", action="store_true", help="先从上游下载缺的原始资料（出新版用）")
    ap.add_argument("--zi-dir", type=Path, default=None, help="字统网缓存目录，汇总进原始资料（可选）")
    ap.add_argument("--zibiao-dir", type=Path, default=None,
                    help="项目组字表 jsonl 目录（dict_*.jsonl／han_*.jsonl），压缩成原始资料 zibiao.jsonl、zibiao-codes.tsv（可选）")
    ap.add_argument("--release", default="", help="这次构建的发布号（如 2026.12.1）；出新版时必填")
    ap.add_argument("--no-build", action="store_true", help="不构建，用 config/hanzi 里的当前清单")
    ap.add_argument("--upload", action="store_true", help="把当前版的文件与原始资料传进 R2 正式桶")
    ap.add_argument("--check", action="store_true", help="跑 A1 重放、A4 速度")
    ap.add_argument("--report", type=Path, default=None, help="检查结果写到这个 json")
    args = ap.parse_args()

    root = data_root()
    if args.pending:
        d = pending_edges(REPO)
        print(f"{read_manifest()['version']}：小表里有 {len(d['add'])} 条边还没进库，库里有 {len(d['drop'])} 条小表已删")
        for sign, rows in (("+", d["add"]), ("-", d["drop"])):
            for r in rows:
                print(f"  {sign} {r[0]} {r[1]}\t{r[2]}\t{r[4]}")
        return
    if args.verify:
        src = args.src or root / "src-pinned"
        t0 = time.time()
        bad = verify(src)
        v = read_manifest()["version"]
        if bad:
            print(f"{v} 重建与仓里不一致：")
            for b in bad:
                print("  " + b)
            raise SystemExit(1)
        print(f"{v} 从原始资料重建，清单、核心包、各文件 sha 与仓里逐字节相同（{time.time() - t0:.1f} 秒）")
        return
    src = args.src or root / "src"
    if args.fetch:
        got = fetch_sources(src)
        print(f"下载 {len(got)} 个：{got}")
    if args.zi_dir:
        print(f"字统网派生族 {zi_jsonl(args.zi_dir, src / ZI_FILE)} 字 → {src / ZI_FILE}")
    if args.zibiao_dir:
        print(f"项目组字表 {zibiao_condense(args.zibiao_dir, src / ZIBIAO_FILE)} → {src / ZIBIAO_FILE}")
        print(f"字表输入码 {zibiao_codes(args.zibiao_dir, src / ZIBIAO_CODES_FILE)} → {src / ZIBIAO_CODES_FILE}")
    if not args.no_build:
        t0 = time.time()
        if not args.release:
            raise SystemExit("出新版要给发布号：--release 2026.12.1（年.月.当月第几版）")
        prev = read_manifest()["version"]
        m = build(src, REPO / "config", root / "build", release=args.release, prev=prev)
        if m["version"] == prev:
            print(f"内容和当前版 {prev} 相同，没有新版可出")
            return
        publish(root / "build", REPO, root / "blobs")
        print(f"{m['version']}  构建 {time.time() - t0:.1f} 秒，发布到 config/hanzi/")
        for k, f in m["files"].items():
            print(f"  {f['pack']:5s} {k:22s} {f['rows']:>9,d} 行 {f['bytes'] / 1e6:6.1f} MB")
        if m["stats"]["missing"]:
            print(f"  缺原始资料：{m['stats']['missing']}")
    if args.upload:
        print("上传 R2：", upload(src))
    if not args.check:
        return
    m = read_manifest()
    t0 = time.perf_counter()
    db = HanziDB.open(parts=True)
    open_s = round(time.perf_counter() - t0, 2)
    rep = {"version": db.version, "open_s（含首次灌库）": open_s,
           "A1_variants": check_variants(db, REPO / "config" / "variants" / "variants.json"),
           "sizes_mb": {p: round(db._pack.db_path(p).stat().st_size / 1e6, 1) for p in S.PACKS},
           "rows": {k: f["rows"] for k, f in m["files"].items()}}
    sample = [r[0] for r in db.con.execute("SELECT ch FROM parts.chars ORDER BY cp")][::50][:2000]
    rep["A4_bench"] = bench(db, sample)
    text = json.dumps(rep, ensure_ascii=False, indent=1)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
