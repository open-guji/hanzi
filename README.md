# hanzi：汉字关系库

字与字之间的关系（异体、简繁、通假、形近、人审定「不是同一个字」）、IDS 与部件、Unicode 未收的字形，离线可查、按版本钉住。古籍识别管线（open-guji-cv）、整理工具（guji-manager）、网站都读它。

2026-11-30 从 open-guji-cv 拆出（Sheldon 定：关系库单独成仓）。**先私有**：库里有几家来源的许可不清楚（见 `config/hanzi/core/sources.tsv` 的 `tier` 列），等对外打包的来源过滤做好再定公开哪一部分。字典网站上线时库里的关系全部公开、逐条标出处（Sheldon 2026-12-11 定）；仓本身仍私有。

## 现在是哪一版

当前版 `hanzi-b45303ea9c62`（2026.12.6，清单 `config/hanzi/manifest.json`）：关系边 228,781 条、未收形 37,960 条、来源 23 个；部件包（字属性、IDS、直接部件、各地源编号与输入码 charsrc）按 sha 放在对象存储，第一次用到部件检索时才取。

## 目录

| 路径 | 是什么 |
|---|---|
| `guji_hanzi/` | 只用标准库的包：读口（`db`、`pack`、`families`）、构建（`build`、`importers`）、两版比较（`diff`）、未收字登记册（`zid`）、表结构与来源登记（`schema`） |
| `config/hanzi/core/` | 核心包的规范表（边、未收形、来源），构建产出，**不手改** |
| `config/hanzi/manifest.json`、`versions/` | 当前版与历次版本的清单（每个文件的 sha、原始资料的 sha、统计） |
| `config/hanzi/inputs/<版本>/` | 那一版构建时用的小表快照，重建旧版用 |
| `config/variants/local_edges.json` | 刻本实证边（人定） |
| `config/variants/never_group.json` | 永不并组的字对（人定的负边） |
| `config/dicts/variants.pairkind.tsv` | 人定字对表（同字／不同字） |
| `config/ids/*.tsv` | 两张形近对表 |
| `config/zid/` | 未收字登记册（zid），见下文 |
| `config/variants/variants.json` | 管线第三步现役的异体表，留作导出核对的对照 |
| `guji_hanzi/glyphs.py`、`bundle.py` | 来源字形图包（26.9 万个 SVG 压成按字分片的 deflate 文件，独立于库版本）、确定性打包，见 `doc/字典网站-合并朋友的字典前端-2026-12-20.md` |
| `config/dicts/irgsrc.names.tsv`、`leafatoms.txt` | 来源前缀名称表、拆分树检索的部件粒度表（人定小表） |
| `guji_hanzi/site.py` | 字典网站的静态分片导出（按内容命名，`python -m guji_hanzi site <目录>`），见 `doc/字典网站-数据存放-2026-12-11.md` |
| `scripts/build_hanzi_db.py` | 构建、发布、核对可复现、列出待进库的边、上传 |
| `doc/编号与字体关系-2026-12-15.md` | zid、字表（han-id、私用码、沮诵明朝）、basic 字体几套编号的关系与现状核对 |
| `doc/数据结构.md` | 数据结构手册：每张表、清单、网站分片的字段、类型、含义、示例 |
| `doc/改动层与版本.md` | 人定小表逐表的格式与出处写法、版本与发布的规矩 |
| `doc/` | 总设计、需求起点、第一期验收 |

## 用

```python
from guji_hanzi import HanziDB
db = HanziDB.open()          # 按清单把核心包灌成本机 sqlite（同版本只灌一次，约 2 秒）
db.family("歷")              # {成员: [边…]}，以查询字为中心的星形，剔掉人审定的负边
db.near("己")                # 形近字
db.components("歷")          # 部件（第一次用时按 sha 取部件包）
db.codes("歷")               # IRG 各地源编号、五笔、仓颉（清单格式 4 起的版本才有）
HanziDB.open(version="hanzi-f40f1f5dcdf5")   # 打开旧版
```

`pip install -e .` 安装；装成普通包时旁边没有 `config/`，设环境变量 `GUJI_HANZI_ROOT` 指到本仓根。本机库放在 `$GUJI_DATA_HOME/_shared/hanzi/<版本>/`（缺省 `~/.guji-data`）。

「几家字典认这对字是异体」按来源家族数，同一路出身的来源只算一家，见 `guji_hanzi/families.py`。

## 改数据

关系库分两层：

1. **上游资料**：Unihan、教育部異體字字典一路、漢語大字典、yitizi、部件檢索、字统网派生族。原始文件不进 git，按 sha 放对象存储，清单的 `raw` 段记着每个文件的 sha。
2. **我们的改动层**：上面「目录」里那几张人定的小表。改这些表是普通的 PR。

**小表改了不等于库变了。** 库要重新构建、出一个新版号才带上小表的改动；`python scripts/build_hanzi_db.py --pending` 列出小表里还没进库的边。

出新版：

```
python scripts/build_hanzi_db.py --fetch --release 2026.12.1   # 取上游最新资料，构建，发布到 config/hanzi/（会留小表快照）
python -m guji_hanzi diff <上一版> current -o 改动报告.md        # 附在 PR 里
python scripts/build_hanzi_db.py --check      # 导出与现役异体表逐对比较、查询速度
GUJI_DATA_TOKEN=<正式令牌> python scripts/build_hanzi_db.py --no-build --upload
```

版本有两个名字：**版本号**（`hanzi-6793f7864c8f`）是内容指纹，机器只认它；**发布号**（`2026.12.1`，年.月.当月第几版）给人看，和上一版的版本号一起记在清单里（`release`、`prev`）。10-20 的当前版出在发布号之前，清单里没有这两项。

## 两版差在哪、影响哪些字

```
python -m guji_hanzi diff hanzi-f40f1f5dcdf5 current            # 两版之间：按来源和关系的增减、人定结论的增删、族变了的字
python -m guji_hanzi diff current pending                       # 小表里还没进库的边，进了库会带来什么
python -m guji_hanzi diff current pending --chars 某书字表.tsv   # 只看这部书用到的字
```

- 「族」按读口 `HanziDB.family()` 的缺省口径算，就是管线按图找候选、上下文排序用的那个口径。
- 给了字表，每条变化都标明对方在不在字表里：都在＝这部书里两形并存，要看；不在＝只是多了或少了一个候选。
- 字表是纯文本，取每行第一列里的字（各书已放行字的字频表可以直接用）。
- 同样的输入，输出逐字节相同；`--check` 核对增减数与两份清单里的统计对得上。

**上传要正式令牌，每次都先得到 Sheldon 明确同意。** 没上传的版本，别的机器取不到它的部件包，所以新版的 PR 在上传之后才合。新版到达管线还要过 open-guji-cv 那边的同步和产物指纹，不会悄悄生效。

## 未收字登记册（zid）

Unicode 没收的汉字，每个发一个 **zid**（open-hanzi-id）：从 1 起的整数，只增不回收，人看写 `Z1`。私用区码位只是字体的输出编码，按字体各记一张表。2026-12-13 Sheldon 定，取代原来「私用码即身份」的 `config/uchar/`（2026-12-14 已删）。字段见 `doc/数据结构.md` 4.5.1。 basic 字体 `open-hanzi-basic` 由 `scripts/build_basic_font.py` 从沮诵明朝擴1（OFL）生成，字体文件不进本仓。

- 登记册 `config/zid/`：`zid.tsv` 主表；`xref/<scheme>.tsv` 外界编号（IRG 工作集流水号、国标区位、项目组字表 id），每种一个文件；`font/<字体>.tsv` zid→PUA，basic 字体 `U+F0000＋zid`（第 15 平面，A 区）。
- 草稿审定后 zid 不变，只改状态；被 Unicode 收录的改 superseded 并记码位，编号留着。
- 只收汉字。篆隶等古文字形和符号跟着册走，不进登记册。字和原文本的对应另外维护。

```
python -m guji_hanzi zid check                                  # 登记册自身的规矩
python -m guji_hanzi zid import-zibiao <han 目录> --by 某人       # 项目组字表的私用区字发 draft zid（可重跑）
python -m guji_hanzi zid add --ids ⿰木某 --by 某人 [--near 某]
python -m guji_hanzi zid status 12 superseded --to U+31350
```

登记册现在不在库的清单里，改它不会出新版；等第一批码发出来，和那一次出版一起并进清单。

## 自动检查

- `python -m pytest tests/`：不联网。构建与读口的单元测试；仓里的清单、核心包、形近对表、小表快照对得上；本仓读口对 open-guji-cv 读口出的标准答案（`tests/golden/reader.json`，由 `scripts/gen_reader_golden.py` 在 cv 的环境里生成）。
- `python scripts/build_hanzi_db.py --verify`：按清单的 sha 取回原始资料（公开域名，不要令牌），用小表快照重建当前版，核对清单、核心包、每个文件的 sha 与仓里逐字节相同。

## 和 open-guji-cv 的关系（第一期）

cv 里留着一份钉了版本的只读副本（`config/hanzi/` 与那几张小表）和它自己的读口 `open_guji_cv/hanzi/`，管线各步的代码依赖不动。两份读口由上面的标准答案测试守着。cv 那边的同步脚本和守卫测试合并之后，小表的改动一律先进本仓。

设计与分块：ai-team `通用/设计-字符关系数据接入管线-2026-11-30.md`、`通用/分块设计-hanzi库版本钉定、数据并入与拆仓-2026-11-30.md`。
