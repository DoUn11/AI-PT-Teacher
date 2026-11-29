"""자세 추정 결과의 알려진 오류를 고친다.

정면에서 한쪽 무릎을 들면 들어 올린 다리가 서 있는 다리에 가려지고 좌우가 헷갈려서, 소형 자세 추정 모델은
**들어 올린 발목을 서 있는 다리의 발목 자리에 찍는** 일이 잦다 (관절선의 발목이 다른 다리를 따라간다).
그러면 두 발목의 높이 차(ankle_lift)가 0에 가까워져, 무릎을 충분히 올렸는데도 "무릎을 골반 높이까지 올리세요"가 붙는다.

들어 올린 무릎에서 발목까지의 거리가 정강이 길이로는 불가능하게 길거나, 발목이 서 있는 발목과 거의 겹치면
그 발목을 '무릎 바로 아래로 정강이 길이만큼 늘어뜨린 자리'로 바꾼다. 정상으로 보이는 발목은 건드리지 않는다.
"""
from __future__ import annotations

import logging

import numpy as np

from aipt_analyzer.estimators import PoseEstimator
from aipt_analyzer.pose import KEYPOINT_INDEX as K, Pose

log = logging.getLogger("aipt.posefix")

_UP = np.array([0.0, -1.0])
_LIFT_MIN = 0.25  # 두 무릎의 높이 차(몸통 대비)가 이보다 작으면 한쪽을 들었다고 보지 않는다
_SHIN_DEFAULT = 0.9  # 정강이 길이 기본값 (몸통 대비)
_SHIN_RANGE = (0.45, 1.4)  # 서 있는 다리로 잰 정강이가 이 범위 밖이면 믿지 않는다
_FAR = 1.3  # 들어 올린 무릎~발목이 정강이 길이의 이 배수를 넘으면 불가능한 자리
_OVERLAP = 0.35  # 두 발목이 몸통의 이만큼보다 가까우면 겹쳤다고 본다
_HANG = 0.85  # 늘어뜨린 발목의 길이 비율 (정강이는 앞뒤로 기울어 화면에서는 조금 짧아 보인다)

_REQUIRED = ("left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle")


def repair_legs(pose: Pose | None, min_conf: float = 0.3) -> Pose | None:
    """들어 올린 다리의 발목이 불가능한 자리에 있으면 고친 새 Pose를 돌려준다 (없으면 같은 객체)."""
    if pose is None:
        return None
    xy, conf = pose.xy, pose.conf
    if any(conf[K[n]] < min_conf for n in _REQUIRED if "ankle" not in n):  # 몸통·무릎이 안 보이면 판단하지 않는다
        return pose
    p = {n: xy[K[n]] for n in _REQUIRED}
    torso = float(np.linalg.norm((p["left_shoulder"] + p["right_shoulder"]) / 2 - (p["left_hip"] + p["right_hip"]) / 2))
    if torso < 1e-6:
        return pose
    height = {s: float(np.dot(p[f"{s}_knee"] - p[f"{s}_hip"], _UP)) / torso for s in ("left", "right")}  # 클수록 무릎이 높다
    lifted = "left" if height["left"] >= height["right"] else "right"
    standing = "right" if lifted == "left" else "left"
    if height[lifted] - height[standing] < _LIFT_MIN:
        return pose

    shin = float(np.linalg.norm(p[f"{standing}_knee"] - p[f"{standing}_ankle"])) / torso if conf[K[f"{standing}_ankle"]] >= min_conf else 0.0
    shin = shin if _SHIN_RANGE[0] <= shin <= _SHIN_RANGE[1] else _SHIN_DEFAULT
    knee, ankle = p[f"{lifted}_knee"], p[f"{lifted}_ankle"]
    too_far = float(np.linalg.norm(ankle - knee)) / torso > shin * _FAR
    overlapped = float(np.linalg.norm(ankle - p[f"{standing}_ankle"])) / torso < _OVERLAP
    unseen = conf[K[f"{lifted}_ankle"]] < min_conf  # 가려서 안 보이면 같은 식으로 추정해서 판정이 끊기지 않게 한다
    if not (too_far or overlapped or unseen):
        return pose

    fixed = xy.copy()
    fixed[K[f"{lifted}_ankle"]] = knee + np.array([0.0, 1.0]) * shin * torso * _HANG
    fixed_conf = conf.copy()
    fixed_conf[K[f"{lifted}_ankle"]] = max(float(conf[K[f"{lifted}_ankle"]]), min_conf + 0.1)
    return Pose(fixed, fixed_conf)


class LegRepairEstimator:
    """어떤 추정기든 감싸서 결과의 발목을 고친다. 고친 횟수는 repaired에 센다."""

    def __init__(self, inner: PoseEstimator, min_conf: float = 0.3) -> None:
        self._inner, self._min_conf = inner, min_conf
        self.repaired = 0

    def estimate(self, frame_bgr: np.ndarray) -> Pose | None:
        pose = self._inner.estimate(frame_bgr)
        fixed = repair_legs(pose, self._min_conf)
        if fixed is not pose:
            self.repaired += 1
            if self.repaired == 1:
                log.info("들어 올린 다리의 발목이 불가능한 자리에 찍혀 보정했습니다 (이후 횟수는 종료할 때 알립니다)")
        return fixed
