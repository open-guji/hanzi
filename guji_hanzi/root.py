# -*- coding: utf-8 -*-
"""本仓根的唯一出处：`config/`（核心包、清单、各张小表）按它往下找。

环境变量 `GUJI_HANZI_ROOT`（指向含 `config/` 的目录）优先；没设就用源码检出所在的仓根
（`guji_hanzi/` 的上一级）。以 pip 包装进 site-packages 时旁边没有 `config/`，要么 `pip install -e`，
要么设这个环境变量。
"""
from __future__ import annotations

import os
from pathlib import Path

ENV = "GUJI_HANZI_ROOT"

#: 源码检出时的仓根（没设环境变量时的缺省）。
_DEFAULT = Path(__file__).resolve().parent.parent


def hanzi_root() -> Path:
    env = os.environ.get(ENV, "").strip()
    return Path(env) if env else _DEFAULT
