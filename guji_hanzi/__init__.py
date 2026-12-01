# -*- coding: utf-8 -*-
"""汉字关系库：字、关系边、IDS 与部件、形近对，离线、按版本钉住。

设计见 `doc/汉字字形与关系库-总设计.md`；需求见同目录「需求起点」。
只用标准库。2026-11-30 从 open-guji-cv 的 `open_guji_cv/hanzi/` 拆出（Sheldon 定），
cv 里留一份钉了版本的只读副本和它自己的读口。
"""
from .db import Edge, HanziDB, shared  # noqa: F401
from .root import hanzi_root  # noqa: F401
from .schema import FAMILY_RELS, RELS  # noqa: F401

__version__ = "0.1.0"
