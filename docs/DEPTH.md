# 深度登记 · AI/ML

## 功能模块

| 模块 ID | 职责 | 算法与约束 | 核心实现 | 独立测试 |
| --- | --- | --- | --- | --- |
| M1 | rigging_sheet · 单据规范校验、同版冲突隔离和来源对账 | 吊杆点检单 | `src/flybarservice/rigging_sheet/service.py` | `tests/test_rigging_sheet.py` |
| M2 | flybar_history · 按收件与标签成熟时点分别回放三套时间窗 | 吊杆点检单 | `src/flybarservice/flybar_history/service.py` | `tests/test_flybar_history.py` |
| M3 | winch_signals · 按工艺派生指标、锁定训练窗口尺度和异常边界 | 吊杆点检单 | `src/flybarservice/winch_signals/service.py` | `tests/test_winch_signals.py` |
| M4 | inspection_fit · 训练主模型、逐单推断并留存可追溯参数 | 吊杆点检单 | `src/flybarservice/inspection_fit/service.py` | `tests/test_inspection_fit.py` |
| M5 | curtain_replay · 使用独立校准与留出窗，报告区间覆盖和历史基线 | 吊杆点检单 | `src/flybarservice/curtain_replay/service.py` | `tests/test_curtain_replay.py` |
| M6 | rigging_shift · 按历史分桶和工位构成报告分布变化 | 吊杆点检单 | `src/flybarservice/rigging_shift/service.py` | `tests/test_rigging_shift.py` |
| M7 | rehearsal_gate · 按多条状态约束和可用容量形成处置单 | 吊杆点检单 | `src/flybarservice/rehearsal_gate/service.py` | `tests/test_rehearsal_gate.py` |
| M8 | rigging_protocol · 原子签发、并发拦截和 CSV 守恒导出 | 吊杆点检单 | `src/flybarservice/rigging_protocol/service.py` | `tests/test_rigging_protocol.py` |
| M9 | crew_windows · 班组排练空档登记、误差缓冲分钟试算与分班组精确排窗 | 吊杆点检单 + 排练表 | `src/flybarservice/crew_windows/service.py` | `tests/test_crew_board.py` `tests/test_crew_solver.py` `tests/test_crew_errors.py` `tests/test_crew_workflow.py` |

## 陷阱登记

| TRAP | 输入情况 | 设计 | 实现 | 测试锚点 |
| --- | --- | --- | --- | --- |
| TRAP-14 | 同修订版本冲突 | 显式边界验证与可定位回执 | `src/flybarservice/rigging_sheet/service.py` | `tests/test_rigging_sheet.py::test_revision_collision_quarantines_both` |
| TRAP-19 | 异常证据优先于容量条件 | 显式边界验证与可定位回执 | `src/flybarservice/rehearsal_gate/service.py` | `tests/test_rehearsal_gate.py::test_rule_order_is_explicit_when_failures_overlap` |
| TRAP-23 | 迟到记录只有收件后才可见 | 显式边界验证与可定位回执 | `src/flybarservice/flybar_history/service.py` | `tests/test_flybar_history.py::test_event_and_receipt_must_both_be_visible` |
| TRAP-24 | 分配总量与剩余容量守恒 | 显式边界验证与可定位回执 | `src/flybarservice/rehearsal_gate/service.py` | `tests/test_rehearsal_gate.py::test_default_reservation_reconciles` |
| TRAP-32 | 恒定观测列稳健缩放 | 显式边界验证与可定位回执 | `src/flybarservice/winch_signals/service.py` | `tests/test_winch_signals.py::test_zero_spread_is_well_defined` |
| TRAP-42 | 未来修订隔离 | 显式边界验证与可定位回执 | `src/flybarservice/flybar_history/service.py` | `tests/test_flybar_history.py::test_future_correction_cannot_reach_training` |
| TRAP-43 | 空正例平均精确率 | 显式边界验证与可定位回执 | `src/flybarservice/curtain_replay/service.py` | `tests/test_curtain_replay.py::test_class_prior_never_explodes` |
| TRAP-44 | 分布外警戒转人工 | 显式边界验证与可定位回执 | `src/flybarservice/winch_signals/service.py` | `tests/test_winch_signals.py::test_ood_can_veto_a_high_point_forecast` |
| TRAP-53 | 逐笔与批量推断一致 | 显式边界验证与可定位回执 | `src/flybarservice/inspection_fit/service.py` | `tests/test_inspection_fit.py::test_batch_and_singleton_agree` |
| TRAP-54 | 上游变化更新预览指纹 | 显式边界验证与可定位回执 | `src/flybarservice/rigging_protocol/service.py` | `tests/test_rigging_protocol.py::test_changed_input_rejects_old_preview` |
| TRAP-61 | 晚到完工记录不计入当班误差 | 误差估算只取收件不晚于决策时点的成熟未截尾记录 | `src/flybarservice/crew_windows/errors.py` | `tests/test_crew_errors.py::test_late_completion_record_is_excluded_from_error_estimate` |
| TRAP-62 | 短窗低估耗时挤占下一场排练 | 试算占用取 80% 残差分位安全分钟，预计超时按均值点估计超出空档长度计 | `src/flybarservice/crew_windows/errors.py` `src/flybarservice/crew_windows/solver.py` | `tests/test_crew_solver.py::test_overtime_cap_gates_short_window_placement` |
| TRAP-63 | 同一班组重叠空档的检修时段重叠 | 分班组枚举，最早适配且时段两两不重叠 | `src/flybarservice/crew_windows/solver.py` | `tests/test_crew_solver.py::test_overlapping_crew_gaps_never_get_overlapping_work` |
| TRAP-64 | 检修单被拆进两个空档 | 单据只能整块放入单个空档，否则等待空档 | `src/flybarservice/crew_windows/solver.py` | `tests/test_crew_solver.py::test_ticket_cannot_split_across_two_gaps` |
| TRAP-65 | 空载未确认单据占用空档 | 待复核（manual）单据不进入排窗、不占任何空档 | `src/flybarservice/crew_windows/solver.py` | `tests/test_crew_solver.py::test_manual_tickets_stay_in_review_and_never_occupy_windows` |
| TRAP-66 | 排练表更新后旧排窗仍被签发 | 预览指纹绑定排练表版本，旧指纹签发返回 409 | `src/flybarservice/api.py` | `tests/test_crew_workflow.py::test_stale_preview_is_rejected_after_board_changes` |

## 对账与不变量规则

- 后台安全窗分钟 = 已预留量 + 剩余量。
- 预览绑定输入数据、建模结果和容量参数。签发凭当前版本比较并返回可回放快照。
- 原始交付数量等于接收笔数和隔离笔数之和。
- 班组排窗：排入单据的预计超时之和不超过全班超时上限；同一班组检修时段两两不重叠；每张单据整块落入单个空档；待复核单据不占空档；排练表版本变化使旧试算指纹失效。
