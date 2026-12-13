# hanzi 关系库：会话须知

- 默认用中文。入口读 `README.md`；设计在 `doc/`。
- `config/hanzi/core/`、`manifest.json`、`versions/`、`inputs/` 是构建产出，**不手改**；要改库就改小表或导入器，再重新构建出新版。
- 小表（`config/variants/local_edges.json`、`never_group.json`、`config/dicts/variants.pairkind.tsv`）每行都要写清谁定的、哪天、为什么。
- 版本号是内容指纹，已发布的版本不改、不删。
- 未收字登记册是 `config/zid/`（zid＝open-hanzi-id，2026-12-13 Sheldon 定，取代 `config/uchar/` 的「私用码即身份」）：zid 只增不回收、永不改派；发号、改状态走 `python -m guji_hanzi zid`，改完跑 `zid check`。`config/uchar/` 已作废，只等网站导出改用 zid 后删除。
- **上传对象存储要正式令牌，每次都先得到 Sheldon 明确同意。** 环境变量的值一律不打印、不回显。
- 测试只依赖本仓、不联网：`python -m pytest tests/`。要联网的只有 `scripts/build_hanzi_db.py --verify`（取原始资料）。
- 包只用标准库，不 import open-guji-cv 或 guji-manager（上传那一步例外，用到时才 import）。
- 本仓私有：来源许可没理清之前不对外打包。
