from math import ceil
from statistics import median
from .contracts import flybar_ErrorProfile, flybar_TicketMinutes
from ..curtain_replay.calibration import flybar_residual_radius
from ..winch_signals.service import flybar_signal_row


def flybar_quantile(values, q):
    """经验分位数，取 ceil((n+1)*q) 位次，与校准窗 80% 半径同一约定。"""
    ordered = sorted(values)
    if not ordered:
        raise ValueError('分位数需要至少一个样本')
    rank = min(len(ordered), max(1, ceil((len(ordered) + 1) * q)))
    return ordered[rank - 1]


def flybar_error_profile(model, windows, decision_at):
    # 只取当班可见且已成熟的完工记录：回放窗口本身已剔除右截尾与未成熟标签。
    # 晚到的完工记录（收件晚于决策时点）对当班不可见，不计入误差估算。
    records = tuple(row for window in windows for row in window.booked
                    if row.outcome is not None and not row.censored and row.received <= decision_at)
    if len(records) < 12:
        raise ValueError('可用于误差估算的成熟完工记录少于 12 条')
    residuals = tuple(row.outcome - model.predict(flybar_signal_row(row).number) for row in records)
    bias = median(residuals)
    return flybar_ErrorProfile(len(records), median(residuals), bias,
                               flybar_quantile(residuals, .80), flybar_residual_radius(residuals))


def flybar_ticket_minutes(candidate, signal, model, profile, cutoff_active):
    raw = model.predict(signal.number)
    point = max(0., raw + profile.bias)
    point_minutes = max(0., point)
    # 短窗按偏保守的 80% 残差分位试算，避免低估耗时挤占下一场排练。
    safe = max(0., raw + profile.quantile80_residual)
    safe_minutes = max(1, ceil(safe))
    # 单据不可拆分，试算占用按安全分钟整数计。
    plan_minutes = safe_minutes
    block_reasons = tuple(candidate.reasons)
    if cutoff_active and candidate.prediction < candidate.cutoff:
        block_reasons += ('BELOW_ACTION_THRESHOLD',)
    return flybar_TicketMinutes(candidate.reference, candidate.area, raw, point_minutes, plan_minutes,
                                safe_minutes, not block_reasons, block_reasons)
