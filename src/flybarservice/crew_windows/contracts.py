from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class flybar_CrewGap:
    window_id: str
    start: datetime
    end: datetime

    @property
    def minutes(self):
        return int((self.end - self.start).total_seconds() // 60)

    def public(self):
        return {'window_id': self.window_id, 'start': self.start.isoformat(),
                'end': self.end.isoformat(), 'minutes': self.minutes}


@dataclass(frozen=True, slots=True)
class flybar_CrewRoster:
    crew: str
    areas: tuple[str, ...]
    gaps: tuple[flybar_CrewGap, ...]

    def public(self):
        return {'crew': self.crew, 'areas': list(self.areas), 'gaps': [gap.public() for gap in self.gaps]}


@dataclass(frozen=True, slots=True)
class flybar_RehearsalBoard:
    board_revision: int
    board_issued: datetime
    crews: tuple[flybar_CrewRoster, ...]

    def public(self):
        return {'board_revision': self.board_revision, 'board_issued': self.board_issued.isoformat(),
                'crews': [crew.public() for crew in self.crews]}


@dataclass(frozen=True, slots=True)
class flybar_ErrorProfile:
    samples: int
    median_residual: float
    bias: float
    quantile80_residual: float
    radius: float

    def public(self):
        return {'samples': self.samples, 'median_residual': round(self.median_residual, 6),
                'bias': round(self.bias, 6), 'quantile80_residual': round(self.quantile80_residual, 6),
                'radius': round(self.radius, 6)}


@dataclass(frozen=True, slots=True)
class flybar_TicketMinutes:
    reference: str
    area: str
    raw_forecast: float
    point_minutes: float
    plan_minutes: int
    safe_minutes: int
    eligible: bool
    block_reasons: tuple[str, ...]

    def public(self):
        return {'reference': self.reference, 'area': self.area, 'raw_forecast': round(self.raw_forecast, 6),
                'point_minutes': round(self.point_minutes, 6), 'plan_minutes': self.plan_minutes,
                'safe_minutes': self.safe_minutes,
                'eligible': self.eligible, 'block_reasons': self.block_reasons}


@dataclass(frozen=True, slots=True)
class flybar_WindowPlacement:
    reference: str
    crew: str
    window_id: str
    start: datetime
    end: datetime
    minutes: int
    window_minutes: int
    expected_overrun: float

    def public(self):
        return {'reference': self.reference, 'crew': self.crew, 'window_id': self.window_id,
                'start': self.start.isoformat(), 'end': self.end.isoformat(), 'minutes': self.minutes,
                'window_minutes': self.window_minutes,
                'expected_overrun': round(self.expected_overrun, 6)}


@dataclass(frozen=True, slots=True)
class flybar_CrewPlacement:
    reference: str
    state: str
    minutes: int
    placement: flybar_WindowPlacement | None
    resolution: tuple[str, ...]

    def public(self):
        return {'reference': self.reference, 'state': self.state, 'minutes': self.minutes,
                'placement': self.placement.public() if self.placement else None,
                'resolution': list(self.resolution)}


@dataclass(frozen=True, slots=True)
class flybar_CrewPlan:
    overtime_cap: float
    expected_overrun: float
    queue: tuple[flybar_CrewPlacement, ...]
    crew_busy: tuple[tuple[str, int], ...]
    board_revision: int
    error_profile: flybar_ErrorProfile

    def summary(self):
        states: dict[str, int] = {}
        for item in self.queue:
            states[item.state] = states.get(item.state, 0) + 1
        return {'overtime_cap': self.overtime_cap, 'expected_overrun': round(self.expected_overrun, 6),
                'overrun_remaining': round(self.overtime_cap - self.expected_overrun, 6),
                'states': states, 'total': len(self.queue),
                'scheduled_minutes': sum(item.minutes for item in self.queue),
                'by_crew': dict(self.crew_busy), 'board_revision': self.board_revision}
