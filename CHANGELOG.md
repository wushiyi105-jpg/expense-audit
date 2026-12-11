# Changelog

## 0.2.0 - 2026-12-11

- 阶段 B：运行时模型参与核心任务，模型只写逐单归因、补件说明、风险与摘要。
- 新增 `domain/spec.py`、`facts.py`、`model.py`、`gate.py`、`render.py`、`store.py`，重写 `engine.py`。
- 新增 24 项门禁、8 节核对单与机器可读补件包、确认证明与防篡改校验。
- CLI 扩展为 intake/run/show/export/revise/confirm/history/doctor；Web 新增报告页、逐单明细、补件清单、编辑与确认接口。
- 样例替换为 6 张单据的真实业务案例，报告与证据字节与 CI 一致（LF）。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。
