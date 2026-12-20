# -*- coding: utf-8 -*-
"""来源字形图包：IRG 各地源编号对应的 SVG 轮廓（26.9 万个，`hanzi2.zip`），压成按字分片的小文件给字典网站读。

    from guji_hanzi.glyphs import pack
    st = pack(svg_zip_or_dir, db, out_dir)        # out_dir/g/<高位>.<sha>.bin、g/index.<sha>.json

为什么要这样存（2026-12-20 实测，15,000 个随机样本）：每个 SVG 平均 1.93 KB，外壳（画布、变换）都一样，
只有 `<path d>` 不同，且全是整数坐标、只用 M／L／Q／Z。把坐标改成相对差值、命令与 x、y 分开成三条流、一片里的字形一起
deflate，每个约 0.38 KB，全部约 103 MB；浏览器用自带的 `DecompressionStream('deflate-raw')` 就能解，不用另装解码器。

- 一片 = 64 个字（`cp >> 6`）的全部来源字形，字页只取一片（约 50 KB）；
- 文件名里的指纹是**解压后内容**的 sha256 前 12 位，不是压缩后的：不同机器的 zlib 压出来的字节可能不同，指纹不受影响，
  没变的片名字不变，上传只传新的；
- 字形包独立于库版本：`g/index.<sha>.json` 记各片文件名，库的索引只记这个清单的文件名（`glyph` 键）；
- 无损：解回去的 SVG 与原文件逐字节相同（`pack(..., verify=True)` 逐个核；不合模板的文件原样存，标 raw）。
- 字形的主人：编号在 `charsrc` 的 `irg:*` 里属于哪个字，这个字的所有字形放一起。库里没有主人的（兼容区汉字的源编号）不收。

片格式（压缩前，所有整数是 zigzag 变长）：`n` 个字形；`meta` 流（每个字形：编号、类型、变换、命令数）；`ops` 流（M／L／Q／Z 各一字节）；
`xs`、`ys` 流（坐标差值；Q 的控制点相对当前点，终点相对控制点，其余命令终点相对当前点）。每条流前有字节长度。
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
import zlib
from collections import defaultdict
from pathlib import Path

#: 片内字数的位移：`cp >> SHARD_BITS` 一片。
SHARD_BITS = 6
FORMAT = 1

_TEMPLATE = re.compile(
    r'<svg xmlns="http://www\.w3\.org/2000/svg" width="1000" height="1000" viewBox="0 0 1000 1000">'
    r'<g transform="translate\((-?\d+\.\d\d),(-?\d+\.\d\d)\) scale\((\d+\.\d{5}),-(\d+\.\d{5})\) '
    r'translate\((-?\d+),(-?\d+)\)"><path fill="#000" d="([^"]*)"/></g></svg>')


# ── 变长整数 ─────────────────────────────────────────────

def _zz(n: int) -> int:
    return (n << 1) ^ (n >> 63)


def _put(n: int, out: bytearray) -> None:
    n = _zz(n)
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)


def _get(buf: bytes, i: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        b = buf[i]
        i += 1
        n |= (b & 127) << shift
        if b < 128:
            break
        shift += 7
    return (n >> 1) ^ -(n & 1), i


# ── 单个字形 ─────────────────────────────────────────────

def parse_path(d: str) -> list[tuple] | None:
    """`M24,598 L250,598 Q338,808 338,802 Z` → 命令列表；不是这个写法（有小数、别的命令）返回 None。"""
    out: list[tuple] = []
    t = d.split(" ")
    i = 0
    try:
        while i < len(t):
            k = t[i]
            if k == "Z":
                out.append(("Z",))
                i += 1
                continue
            c = k[0]
            if c not in "MLQ":
                return None
            x, y = (int(v) for v in k[1:].split(","))
            if c == "Q":
                x2, y2 = (int(v) for v in t[i + 1].split(","))
                out.append(("Q", x, y, x2, y2))
                i += 2
            else:
                out.append((c, x, y))
                i += 1
    except (ValueError, IndexError):
        return None
    return out


def path_text(cmds: list[tuple]) -> str:
    out = []
    for s in cmds:
        if s[0] == "Z":
            out.append("Z")
        elif s[0] == "Q":
            out.append(f"Q{s[1]},{s[2]} {s[3]},{s[4]}")
        else:
            out.append(f"{s[0]}{s[1]},{s[2]}")
    return " ".join(out)


def parse_svg(text: str) -> dict | None:
    """合模板的 SVG → `{tx, ty, s, ux, uy, cmds}`（tx、ty 是百分之一单位的整数，s 是十万分之一）；不合返回 None。"""
    m = _TEMPLATE.fullmatch(text)
    if not m or m.group(3) != m.group(4):
        return None
    cmds = parse_path(m.group(7))
    if cmds is None or path_text(cmds) != m.group(7):
        return None
    return {"tx": round(float(m.group(1)) * 100), "ty": round(float(m.group(2)) * 100),
            "s": round(float(m.group(3)) * 100000), "ux": int(m.group(5)), "uy": int(m.group(6)), "cmds": cmds}


def svg_text(g: dict) -> str:
    """`parse_svg` 的逆：回到原文件的文本。"""
    s = g["s"]
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000" viewBox="0 0 1000 1000">'
            f'<g transform="translate({g["tx"] / 100:.2f},{g["ty"] / 100:.2f}) scale({s / 100000:.5f},-{s / 100000:.5f}) '
            f'translate({g["ux"]},{g["uy"]})"><path fill="#000" d="{path_text(g["cmds"])}"/></g></svg>')


# ── 一片 ─────────────────────────────────────────────

def encode_shard(glyphs: list[tuple[str, str]]) -> bytes:
    """`[(编号, SVG 文本)…]` → 压缩前的片内容。合模板的按差值编码，其余原样（类型 1）。"""
    meta, ops, xs, ys = bytearray(), bytearray(), bytearray(), bytearray()
    _put(len(glyphs), meta)
    for code, text in glyphs:
        cb = code.encode("utf-8")
        _put(len(cb), meta)
        meta += cb
        g = parse_svg(text)
        if g is None:
            tb = text.encode("utf-8")
            _put(1, meta)
            _put(len(tb), meta)
            meta += tb
            continue
        _put(0, meta)
        for k in ("tx", "ty", "s", "ux", "uy"):
            _put(g[k], meta)
        _put(len(g["cmds"]), meta)
        cx = cy = 0
        for s in g["cmds"]:
            ops.append(ord(s[0]))
            if s[0] == "Z":
                continue
            if s[0] == "Q":
                _, a, b, x, y = s
                _put(a - cx, xs)
                _put(b - cy, ys)
                _put(x - a, xs)
                _put(y - b, ys)
                cx, cy = x, y
            else:
                _, x, y = s
                _put(x - cx, xs)
                _put(y - cy, ys)
                cx, cy = x, y
    out = bytearray()
    for part in (meta, ops, xs, ys):
        _put(len(part), out)
        out += part
    return bytes(out)


def decode_shard(raw: bytes) -> dict[str, str]:
    """`encode_shard` 的逆：`{编号: SVG 文本}`。"""
    parts, i = [], 0
    for _ in range(4):
        n, i = _get(raw, i)
        parts.append(raw[i:i + n])
        i += n
    meta, ops, xs, ys = parts
    mi = oi = xi = yi = 0
    n, mi = _get(meta, mi)
    out: dict[str, str] = {}
    for _ in range(n):
        ln, mi = _get(meta, mi)
        code = meta[mi:mi + ln].decode("utf-8")
        mi += ln
        kind, mi = _get(meta, mi)
        if kind == 1:
            ln, mi = _get(meta, mi)
            out[code] = meta[mi:mi + ln].decode("utf-8")
            mi += ln
            continue
        g = {}
        for k in ("tx", "ty", "s", "ux", "uy"):
            g[k], mi = _get(meta, mi)
        nops, mi = _get(meta, mi)
        cmds, cx, cy = [], 0, 0
        for _ in range(nops):
            c = chr(ops[oi])
            oi += 1
            if c == "Z":
                cmds.append(("Z",))
            elif c == "Q":
                dx, xi = _get(xs, xi)
                dy, yi = _get(ys, yi)
                ex, xi = _get(xs, xi)
                ey, yi = _get(ys, yi)
                a, b = cx + dx, cy + dy
                cx, cy = a + ex, b + ey
                cmds.append(("Q", a, b, cx, cy))
            else:
                dx, xi = _get(xs, xi)
                dy, yi = _get(ys, yi)
                cx, cy = cx + dx, cy + dy
                cmds.append((c, cx, cy))
        g["cmds"] = cmds
        out[code] = svg_text(g)
    return out


def deflate(raw: bytes) -> bytes:
    """raw deflate（浏览器 `DecompressionStream('deflate-raw')` 能解）。"""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(raw) + c.flush()


def inflate(data: bytes) -> bytes:
    return zlib.decompress(data, -15)


# ── 整个包 ─────────────────────────────────────────────

def _iter_svgs(src: Path):
    """`(编号, 文本)`：src 是 zip 或目录，编号是文件名去掉 `.svg`。"""
    src = Path(src)
    if src.is_file():
        with zipfile.ZipFile(src) as z:
            for n in sorted(z.namelist()):
                if n.endswith(".svg") and "__MACOSX" not in n:
                    yield Path(n).stem, z.read(n).decode("utf-8")
    else:
        for p in sorted(src.rglob("*.svg")):
            yield p.stem, p.read_text(encoding="utf-8")


def owners(db) -> dict[str, str]:
    """来源编号 → 字：`charsrc` 里 `irg:*` 的行。一个编号只属于一个字（Unihan 的约定，这里照样查，重复就报错）。"""
    db._parts()
    own: dict[str, str] = {}
    for ch, _kind, val in db.con.execute("SELECT ch, kind, val FROM parts.charsrc WHERE kind LIKE 'irg:%'"):
        if own.setdefault(val, ch) != ch:
            raise ValueError(f"来源编号 {val} 属于两个字：{own[val]}、{ch}")
    return own


def pack(src, db, out, *, verify: bool = False) -> dict:
    """SVG（zip 或目录）→ `out/g/`：每 64 个字一片的 `.bin`（deflate-raw），加 `g/index.<sha>.json`。

    `verify`：每片编完立刻解回去，和原文件逐字节比。返回统计。"""
    out = Path(out)
    own = owners(db)
    by_shard: dict[int, list[tuple[int, str, str]]] = defaultdict(list)
    st = {"svg": 0, "no_owner": 0, "raw": 0}
    for code, text in _iter_svgs(src):
        st["svg"] += 1
        ch = own.get(code)
        if ch is None:
            st["no_owner"] += 1
            continue
        if parse_svg(text) is None:
            st["raw"] += 1
        by_shard[ord(ch) >> SHARD_BITS].append((ord(ch), code, text))
    (out / "g").mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    comp = rawn = 0
    for key in sorted(by_shard):
        items = sorted(by_shard[key])
        glyphs = [(c, t) for _cp, c, t in items]
        raw = encode_shard(glyphs)
        if verify and decode_shard(raw) != dict(glyphs):
            raise ValueError(f"片 {key:x} 解回去与原文件不一致")
        name = f"g/{key:x}.{hashlib.sha256(raw).hexdigest()[:12]}.bin"
        data = deflate(raw)
        (out / name).write_bytes(data)
        files[f"{key:x}"] = name
        comp += len(data)
        rawn += len(raw)
    index = {"format": FORMAT, "bits": SHARD_BITS, "files": files, "glyphs": st["svg"] - st["no_owner"],
             "bytes": comp}
    body = json.dumps(index, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    iname = f"g/index.{hashlib.sha256(body).hexdigest()[:12]}.json"
    (out / iname).write_bytes(body)
    return {**st, "shards": len(files), "bytes": comp, "raw_bytes": rawn, "index": iname}


__all__ = ["SHARD_BITS", "FORMAT", "parse_svg", "svg_text", "encode_shard", "decode_shard", "deflate", "inflate",
           "owners", "pack"]
