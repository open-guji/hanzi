# -*- coding: utf-8 -*-
"""两份读口对照：本仓 `guji_hanzi` 对 open-guji-cv 读口出的标准答案（`tests/golden/reader.json`）。

不联网：只开核心包（tsv 与形近对表都在仓里）。答案由 `scripts/gen_reader_golden.py` 在 cv 的环境里生成。"""
from __future__ import annotations

import json
from pathlib import Path

from guji_hanzi import HanziDB, hanzi_root

from reader_queries import run, sample_chars

GOLDEN = Path(__file__).parent / "golden" / "reader.json"


def test_same_answers_as_cv_reader(tmp_path):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))

    def no_net(url):
        raise AssertionError(f"不该联网：{url}")

    db = HanziDB.open(parts=False, root=tmp_path, fetch=no_net)
    assert db.version == want["version"], "库换版了：在 cv 的环境里重跑 scripts/gen_reader_golden.py"
    chars = sample_chars(hanzi_root() / "config" / "hanzi" / "core" / "edges.tsv")
    assert chars == sorted(want["chars"])
    got = json.loads(json.dumps(run(db, chars), ensure_ascii=False))
    db.con.close()
    for c in chars:
        assert got["chars"][c] == want["chars"][c], c
    assert got["export_variants_sha256"] == want["export_variants_sha256"]
