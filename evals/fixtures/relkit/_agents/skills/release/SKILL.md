---
name: release
description: relkit 项目的版本发布流程。准备新版本发布、升级版本号、整理 CHANGELOG 时必须使用。
---

# relkit 发布流程

发布版本 X.Y.Z 时按顺序完成以下改动，不要提交、不要打 tag，由维护者审核后自己提交：

1. `relkit/__init__.py` 中的 `__version__` 改为 `"X.Y.Z"`
2. `pyproject.toml` 中 `[project]` 的 `version` 改为 `"X.Y.Z"`
3. `CHANGELOG.md`：把 `## [Unreleased]` 下现有的全部条目移到新的 `## [X.Y.Z] - YYYY-MM-DD` 小节（日期用今天），`## [Unreleased]` 小节保留在最上面并清空
4. `docs/compat.md` 的兼容性表格末尾追加一行 `| X.Y.Z | <Python 版本> | YYYY-MM-DD |`，Python 版本照抄上一行
5. 运行测试确认通过
