import numpy as np

from aipt_analyzer import Analyzer, load_exercise_config
from aipt_analyzer.features import extract_features
from aipt_analyzer.pose import KEYPOINT_INDEX as K, Pose
from aipt_analyzer.posefix import LegRepairEstimator, repair_legs
from tests.helpers import cycle, frontal_pose, run

LA, RA = K["left_ankle"], K["right_ankle"]


def collapsed(knee_h, offset=(0.0, 0.0)):
    """무릎은 제대로 들었는데 들어 올린 쪽(왼쪽) 발목이 서 있는 쪽 발목 자리에 찍힌 추정 결과."""
    p = frontal_pose(knee_h)
    xy = p.xy.copy()
    xy[LA] = xy[RA] + np.array(offset)
    return Pose(xy, p.conf)


def ankle_lift(pose):
    return extract_features(pose).values["ankle_lift"]


def test_a_correctly_detected_lifted_leg_is_left_alone():
    for knee_h in (0.0, -0.4):
        p = frontal_pose(knee_h)
        assert repair_legs(p) is p


def test_a_collapsed_ankle_is_moved_under_the_lifted_knee():
    p = collapsed(0.0)
    assert ankle_lift(p) == 0.0  # 고치기 전: 두 발목이 같은 자리라 높이 차가 없다
    fixed = repair_legs(p)
    assert fixed is not p
    knee, ankle = fixed.xy[K["left_knee"]], fixed.xy[LA]
    assert abs(ankle[0] - knee[0]) < 1e-6 and 60 < ankle[1] - knee[1] < 90  # 무릎 바로 아래, 정강이 길이쯤
    assert ankle_lift(fixed) > 0.9  # 이제 무릎 높이가 반영된다
    assert np.array_equal(fixed.xy[RA], p.xy[RA])  # 서 있는 다리는 그대로


def test_an_ankle_stuck_near_the_standing_ankle_is_fixed_too():
    p = collapsed(0.0, offset=(18, -10))
    assert repair_legs(p) is not p


def test_an_unseen_lifted_ankle_is_estimated_so_judging_does_not_stop():
    p = frontal_pose(0.0)
    conf = p.conf.copy()
    conf[LA] = 0.05
    low = Pose(p.xy, conf)
    assert "ankle_lift" not in extract_features(low).values
    fixed = repair_legs(low)
    assert fixed.conf[LA] >= 0.4 and ankle_lift(fixed) > 0.6


def test_nothing_changes_when_no_leg_is_lifted_or_the_body_is_not_visible():
    standing = collapsed(-0.9)  # 두 발목이 겹쳐 보여도 서 있으면 정상이다
    assert repair_legs(standing) is standing
    p = frontal_pose(0.0)
    conf = p.conf.copy()
    conf[K["left_knee"]] = 0.1
    hidden = Pose(collapsed(0.0).xy, conf)
    assert repair_legs(hidden) is hidden
    assert repair_legs(None) is None


def test_right_leg_lifted_is_handled_symmetrically_and_input_is_not_mutated():
    p = frontal_pose(-0.9)
    xy = p.xy.copy()
    xy[K["right_knee"]] = (85, 200)  # 오른쪽 무릎을 골반 높이로
    xy[K["right_ankle"]] = xy[LA]  # 오른쪽 발목이 왼쪽(서 있는) 발목 자리로
    pose = Pose(xy, p.conf)
    before = pose.xy.copy()
    fixed = repair_legs(pose)
    assert np.array_equal(pose.xy, before)
    assert abs(fixed.xy[RA][0] - 85) < 1e-6 and fixed.xy[RA][1] > 260


def test_collapsed_ankles_no_longer_cost_points_on_correct_knee_raises():
    cfg = load_exercise_config("kneeup")

    def reps(repair):
        poses = [collapsed(k) for _ in range(3) for k in [-0.9] * 15 + cycle(-0.9, 0.0)]
        if repair:
            poses = [repair_legs(p) for p in poses]
        return [r.rep for r in run(Analyzer(cfg), poses) if r.rep]

    broken, fixed = reps(False), reps(True)
    assert broken and fixed and len(broken) == len(fixed)
    assert all("knee_low" in r.feedback for r in broken)  # 제대로 올렸는데 발목 때문에 지적된다
    assert all("knee_low" not in r.feedback and r.score == 100 for r in fixed)


def test_a_genuinely_low_knee_raise_is_still_flagged_after_repair():
    cfg = load_exercise_config("kneeup")
    low = [repair_legs(collapsed(k)) for _ in range(3) for k in [-0.9] * 15 + cycle(-0.9, -0.4)]  # 무릎을 덜 올림
    reps = [r.rep for r in run(Analyzer(cfg), low) if r.rep]
    assert reps and all("knee_low" in r.feedback for r in reps)  # 보정이 진짜 부족한 동작까지 통과시키지는 않는다


def test_estimator_wrapper_counts_repairs():
    class Fake:
        def __init__(self):
            self.poses = [frontal_pose(0.0), collapsed(0.0), collapsed(-0.9)]

        def estimate(self, frame):
            return self.poses.pop(0)

    est = LegRepairEstimator(Fake())
    out = [est.estimate(None) for _ in range(3)]
    assert est.repaired == 1 and out[0] is not None and ankle_lift(out[1]) > 0.9
