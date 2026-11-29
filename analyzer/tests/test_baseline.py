import numpy as np
import pytest

from aipt_analyzer import Analyzer, load_exercise_config
from aipt_analyzer.baseline import Baseline
from aipt_analyzer.features import extract_features
from aipt_analyzer.pose import KEYPOINT_INDEX as K, Pose
from aipt_analyzer.station import Station
from aipt_analyzer.control import Command
from tests.helpers import cycle, frontal_pose, run
from tests.test_station import Backend, Info, make_client

KNEEUP = load_exercise_config("kneeup")


def body(shoulder_width=40.0, lean=0.0):
    """정면 자세에서 어깨 너비와 숙임(몸통이 짧아 보이는 정도)을 바꾼 몸. lean=0.2면 몸통이 20% 짧아 보인다."""
    def make(knee_h):
        p = frontal_pose(knee_h)
        xy = p.xy.copy()
        xy[K["left_shoulder"]] = (100 + shoulder_width / 2, 100 + 100 * lean)
        xy[K["right_shoulder"]] = (100 - shoulder_width / 2, 100 + 100 * lean)
        return Pose(xy, p.conf)
    return make


def kneeup_reps(width=40.0, lean_during_rep=0.0, stand=30, reps=3):
    """서 있다가(기준을 잡는 구간) 무릎을 올리는 반복. 반복 동안만 lean_during_rep만큼 숙인다."""
    straight, leaning = body(width), body(width, lean_during_rep)
    poses = [straight(-0.9) for _ in range(stand)]
    for _ in range(reps):
        poses += [leaning(k) for k in cycle(-0.9, 0.0)]
        poses += [straight(-0.9)] * 10
    return [r.rep for r in run(Analyzer(KNEEUP), poses) if r.rep]


def spine_bend(reps):
    return [("spine_bend" in r.feedback) for r in reps]


# ---- 기준 ------------------------------------------------------------------------


def test_baseline_needs_enough_samples_and_uses_the_median():
    b = Baseline(window=5, min_samples=3)
    b.add("x", 1.0); b.add("x", 1.0)
    assert b.get("x") is None
    b.add("x", 9.0)  # 튀는 값에 끌리지 않는다
    assert b.get("x") == 1.0
    for v in (2.0, 2.0, 2.0):
        b.add("x", v)
    assert b.get("x") == 2.0  # 최근 5개만 본다 (1.0 -> 9.0, 2.0 x3)
    b.reset()
    assert b.get("x") is None and b.get("never") is None


def test_the_relative_feature_is_one_when_standing_as_usual_and_absent_before_a_baseline():
    an = Analyzer(KNEEUP)
    results = run(an, [frontal_pose(-0.9)] * 40)
    first = [r.features for r in results[:10]]
    assert all("torso_sw_rel" not in f for f in first)  # 기준이 생기기 전에는 판정하지 않는다
    assert results[-1].features["torso_sw_rel"] == pytest.approx(1.0, abs=0.01)


# ---- 체형이 달라도 정자세는 통과 -------------------------------------------------------


def test_a_broad_shouldered_person_is_no_longer_flagged_for_standing_straight():
    # torso/어깨폭 약 1.2: 예전 절대 기준(1.313)에서는 이 몸이 서 있기만 해도 '숙임'이었다
    assert extract_features(body(82.0)(-0.9)).values["torso_sw"] < 1.313
    reps = kneeup_reps(82.0)
    assert reps and not any(spine_bend(reps))


def test_an_actual_forward_lean_is_still_flagged_whatever_the_body_shape():
    for width in (40.0, 82.0):
        reps = kneeup_reps(width, lean_during_rep=0.25)
        assert reps and all(spine_bend(reps)), width
        assert all(r.score < 100 for r in reps)


def test_a_slight_natural_dip_is_not_a_lean():
    reps = kneeup_reps(lean_during_rep=0.05)  # 5%: 흔들림 수준
    assert reps and not any(spine_bend(reps))


def test_station_keeps_the_baseline_across_ready_rest_and_new_analyzers():
    backend, info = Backend(), Info()
    station = Station(KNEEUP, client=make_client(backend), info=info, autostart=False)
    parts = station.handle(Command("start", "kneeup"))
    first = parts.analyzer
    run(first, [frontal_pose(-0.9)] * 40)
    assert station.baseline.get("torso_sw") is not None
    assert station._analyzer().baseline is station.baseline  # 새 분석기도 같은 기준을 쓴다
    station.handle(Command("stop"))
    station.handle(Command("start", "kneeup"))
    assert station.baseline.get("torso_sw") is None  # 새 세션은 처음부터
