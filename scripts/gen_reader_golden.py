"""用 open-guji-cv 的读口生成「两份读口对照」的标准答案（`tests/golden/reader.json`）。

    <cv 的 venv>/python scripts/gen_reader_golden.py            # 在装了 open_guji_cv 的环境里跑

cv 第一期不依赖本仓的包，自己留着一份读口（`open_guji_cv/hanzi/`）。两份读口对同一版数据、同一批查询
必须给出相同的结果：标准答案由 cv 的读口出，本仓 `tests/test_reader_golden.py` 用 `guji_hanzi` 对。
库换版、或 cv 的读口改了以后重跑；重跑后答案变了，就是两边要一起看的信号。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))

from reader_queries import run, sample_chars  # noqa: E402


def main() -> None:
    from open_guji_cv.cv_root import cv_root
    from open_guji_cv.hanzi import HanziDB
    edges = REPO / "config" / "hanzi" / "core" / "edges.tsv"
    cv_edges = cv_root() / "config" / "hanzi" / "core" / "edges.tsv"
    if cv_edges.read_bytes().replace(b"\r\n", b"\n") != edges.read_bytes().replace(b"\r\n", b"\n"):
        raise SystemExit("cv 里的核心包与本仓不是同一版，先同步再生成")
    with tempfile.TemporaryDirectory() as td:
        db = HanziDB.open(parts=False, root=Path(td))
        doc = run(db, sample_chars(edges))
        db.con.close()
    doc["by"] = "open_guji_cv.hanzi"
    dest = REPO / "tests" / "golden" / "reader.json"
    dest.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=0) + "\n", encoding="utf-8")
    print(f"{doc['version']}：{len(doc['chars'])} 字 → {dest}")


if __name__ == "__main__":
    main()
