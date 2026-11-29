from dataclasses import replace

import pytest

from aipt_analyzer import Analyzer, load_exercise_config
from tests.helpers import frontal_pose

SIDECRUNCH = load_exercise_config("sidecrunch")
FPS = 15  # Pi가 보내는 속도. 무릎이 가장 높이 올라간 순간은 두세 프레임뿐이다


def quick_raise(apex=-0.1):
    """서 있다가 무릎을 빠르게 apex(몸통 대비 골반 위 높이)까지 들었다 내리는 한 번. 정상 동작의 극값이 기준(0.148)을 넘는다."""
    heights = [-0.9] * 12 + [-0.65, -0.4, apex, apex, -0.4, -0.65] + [-0.9] * 8
    return [frontal_pose(h) for h in heights]


def rep_of(cfg, poses):
    an = Analyzer(cfg)
    reps = [r.rep for i, p in enumerate(poses) if (r := an.process(p, i / FPS)).rep]
    return reps[0] if reps else None


def test_rep_stats_use_the_unsmoothed_extreme_when_configured():
    assert SIDECRUNCH.stat_smoothing == 1.0 and SIDECRUNCH.stat_alpha == 1.0
    rep = rep_of(SIDECRUNCH, quick_raise())
    assert rep is not None
    assert rep.summary.stats["knee_gap"]["min"] == pytest.approx(0.1, abs=0.005)  # 실제로 가장 높이 든 값
    assert "elbow_knee_close" not in rep.feedback


def test_smoothing_the_stats_would_have_blurred_the_apex_into_a_false_miss():
    smoothed = replace(SIDECRUNCH, stat_smoothing=None)  # 예전 방식: 통계도 0.6으로 스무딩
    rep = rep_of(smoothed, quick_raise())
    assert rep.summary.stats["knee_gap"]["min"] > 0.148  # 극값이 깎여 기준 밖으로 밀려난다
    assert "elbow_knee_close" in rep.feedback  # 제대로 든 무릎이 '덜 올렸다'로 지적된다


def test_a_genuinely_low_raise_is_still_flagged_without_smoothing():
    rep = rep_of(SIDECRUNCH, quick_raise(apex=-0.35))  # 무릎이 골반보다 한참 아래까지만
    assert rep.summary.stats["knee_gap"]["min"] == pytest.approx(0.35, abs=0.01)
    assert "elbow_knee_close" in rep.feedback


def test_phase_and_counting_still_use_the_smoothed_values():
    an = Analyzer(SIDECRUNCH)
    results = [an.process(p, i / FPS) for i, p in enumerate(quick_raise())]
    assert results[-1].reps == 1 and results[0].features["knee_gap"] == pytest.approx(0.9)


def test_stat_smoothing_is_validated():
    cfg = {**{"exercise": "x", "version": 1, "primary_feature": "knee_gap", "up_threshold": 0.68, "count_threshold": 0.58,
              "depth": {"code": "d", "target": 0.5, "tolerance": 0, "penalty_per_degree": 0, "min_score": 100}}}
    from aipt_analyzer.config import ExerciseConfig

    assert ExerciseConfig.from_dict({**cfg, "stat_smoothing": 1.0}).stat_alpha == 1.0
    assert ExerciseConfig.from_dict(cfg).stat_alpha == 0.6  # 생략하면 smoothing과 같다
    for bad in (0, 1.5, -0.2):
        with pytest.raises(ValueError):
            ExerciseConfig.from_dict({**cfg, "stat_smoothing": bad})
