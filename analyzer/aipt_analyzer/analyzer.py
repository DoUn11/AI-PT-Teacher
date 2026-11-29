"""프레임 파이프라인: Pose -> 특징 -> 스무딩 -> rep 카운터 -> 판정."""
from __future__ import annotations

from aipt_analyzer.baseline import Baseline
from aipt_analyzer.config import ExerciseConfig
from aipt_analyzer.counter import RepCounter
from aipt_analyzer.features import DERIVED_FEATURES, extract_features
from aipt_analyzer.judges import RepJudge, build_judge
from aipt_analyzer.pose import Pose
from aipt_analyzer.results import FrameResult, RepResult

# 이 시간 넘게 몸이 안 보이면 스무딩 이력을 버린다 (오래된 값에 끌리지 않게)
_SMOOTHING_RESET_GAP_S = 1.0


class Analyzer:
    def __init__(
        self,
        cfg: ExerciseConfig,
        judge: RepJudge | None = None,
        start_count: int = 0,
        baseline: Baseline | None = None,
    ) -> None:
        self.cfg = cfg
        self.baseline = baseline if baseline is not None else Baseline()  # 서 있을 때의 값 (사람 기준). 세트가 바뀌어도 이어 쓰려면 같은 객체를 넘긴다
        self.judge = judge or build_judge(cfg)
        self.counter = RepCounter(cfg, start_count=start_count)
        self._smoothed: dict[str, float] = {}
        self._stat_smoothed: dict[str, float] = {}
        self._stat_smoothed_values: dict[str, float] = {}
        self._last_t: float | None = None

    def _features(self, pose: Pose | None, t: float) -> dict[str, float]:
        """이 프레임의 특징 값(+ 내 기준 대비 특징). 서 있는 동안의 값을 기준으로 모은다."""
        values = extract_features(pose, self.cfg.min_keypoint_conf).values if pose else {}
        standing = self.counter.phase in ("waiting", "up")  # 직전 프레임까지의 상태: 서 있는 동안만 기준을 모은다
        for name, d in DERIVED_FEATURES.items():
            base = values.get(d.base)
            if base is None:
                continue
            ref = self.baseline.get(d.base)
            if ref:
                values[name] = base / ref
            if standing:
                self.baseline.add(d.base, base)
        return values

    def process(self, pose: Pose | None, t: float) -> FrameResult:
        values = self._features(pose, t)

        if self.cfg.primary_feature not in values:
            return FrameResult(
                visible=False,
                pose=pose,
                features=dict(self._smoothed),
                phase=self.counter.phase,
                reps=self.counter.reps,
            )

        smoothed = self._smooth(values, t)
        summary = self.counter.update(smoothed, t, self._stat_smoothed_values)
        phase = self.counter.phase
        live = self.judge.live_feedback(smoothed) if phase in ("moving", "down") else []

        rep = None
        if summary is not None:
            j = self.judge.judge(summary)
            rep = RepResult(summary=summary, score=j.score, feedback=j.feedback)

        return FrameResult(
            visible=True,
            pose=pose,
            features=smoothed,
            phase=phase,
            reps=self.counter.reps,
            live_feedback=live,
            rep=rep,
        )

    def _smooth(self, values: dict[str, float], t: float) -> dict[str, float]:
        if self._last_t is not None and t - self._last_t > _SMOOTHING_RESET_GAP_S:
            self._smoothed = {}
            self._stat_smoothed = {}
        self._last_t = t
        out, stat = {}, {}
        for name, v in values.items():
            prev = self._smoothed.get(name)
            out[name] = v if prev is None else self.cfg.smoothing * v + (1 - self.cfg.smoothing) * prev
            sprev = self._stat_smoothed.get(name)
            stat[name] = v if sprev is None else self.cfg.stat_alpha * v + (1 - self.cfg.stat_alpha) * sprev
        self._smoothed.update(out)
        self._stat_smoothed.update(stat)
        self._stat_smoothed_values = stat  # 이 프레임의 통계용 값 (카운터가 min/max/mean을 모을 때 쓴다)
        return out
