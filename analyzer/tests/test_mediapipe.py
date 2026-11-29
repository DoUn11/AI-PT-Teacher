from types import SimpleNamespace

import numpy as np
import pytest

from aipt_analyzer.estimators import (
    MEDIAPIPE_MODELS, TimedEstimator, _MP_TO_COCO, create_estimator, pose_from_mediapipe_landmarks,
)
from aipt_analyzer.pose import COCO_KEYPOINTS, KEYPOINT_INDEX

# MediaPipe 33점 중 우리가 쓰는 17점의 이름 (BlazePose 순서)
MP_NAMES = {0: "nose", 2: "left_eye", 5: "right_eye", 7: "left_ear", 8: "right_ear", 11: "left_shoulder", 12: "right_shoulder",
            13: "left_elbow", 14: "right_elbow", 15: "left_wrist", 16: "right_wrist", 23: "left_hip", 24: "right_hip",
            25: "left_knee", 26: "right_knee", 27: "left_ankle", 28: "right_ankle"}


def landmarks():
    """랜드마크 i는 x=i/100, y=i/50, visibility=1-i/100 인 가짜 33점."""
    return [SimpleNamespace(x=i / 100, y=i / 50, visibility=1 - i / 100) for i in range(33)]


def test_every_coco_joint_maps_to_the_same_named_mediapipe_joint():
    assert len(_MP_TO_COCO) == 17
    for coco_i, mp_i in enumerate(_MP_TO_COCO):
        assert COCO_KEYPOINTS[coco_i] == MP_NAMES[mp_i], (coco_i, mp_i)


def test_landmarks_become_pixel_coordinates_with_visibility_as_confidence():
    pose = pose_from_mediapipe_landmarks(landmarks(), width=640, height=480)
    k = KEYPOINT_INDEX["left_knee"]  # MediaPipe 25
    assert pose.xy[k] == pytest.approx([0.25 * 640, 0.5 * 480])
    assert pose.conf[k] == pytest.approx(0.75)
    assert pose.xy.shape == (17, 2) and pose.conf.shape == (17,)
    assert pose.xy[KEYPOINT_INDEX["nose"]] == pytest.approx([0, 0])


def test_missing_or_short_landmark_lists_mean_no_person():
    assert pose_from_mediapipe_landmarks([], 640, 480) is None
    assert pose_from_mediapipe_landmarks(landmarks()[:20], 640, 480) is None
    assert pose_from_mediapipe_landmarks(None, 640, 480) is None


def test_none_visibility_counts_as_not_visible_instead_of_crashing():
    lm = landmarks()
    lm[27] = SimpleNamespace(x=0.5, y=0.5, visibility=None)
    assert pose_from_mediapipe_landmarks(lm, 100, 100).conf[KEYPOINT_INDEX["left_ankle"]] == 0.0


def test_estimator_is_registered_and_model_names_are_the_three_sizes():
    assert set(MEDIAPIPE_MODELS) == {"lite", "full", "heavy"}
    with pytest.raises(ValueError):
        create_estimator("nope")


def test_unknown_model_file_is_a_clear_error():
    pytest.importorskip("mediapipe")
    with pytest.raises(FileNotFoundError, match="없습니다"):
        create_estimator("mediapipe", model="/no/such/model.task")


def test_real_model_runs_on_a_blank_frame_and_sees_nobody():
    pytest.importorskip("mediapipe")
    from pathlib import Path

    if not (Path.home() / ".cache" / "aipt-analyzer" / "pose_landmarker_full.task").is_file():
        pytest.skip("모델 파일이 아직 없다 (처음 실행할 때 내려받는다)")
    est = create_estimator("mediapipe", model="full")
    blank = np.full((480, 640, 3), 30, np.uint8)
    assert est.estimate(blank) is None and est.estimate(blank) is None  # 시각이 계속 커지는 VIDEO 모드를 여러 번 불러도 된다


def test_timed_estimator_passes_results_through_and_reports(caplog):
    class Fake:
        def __init__(self):
            self.n = 0

        def estimate(self, frame):
            self.n += 1
            return None if self.n % 2 else "pose"

    timed = TimedEstimator(Fake(), "fake", every_s=0.0)
    with caplog.at_level("INFO", logger="aipt.estimator"):
        out = [timed.estimate(None) for _ in range(4)]
    assert out == [None, "pose", None, "pose"]
    assert any("fake" in r.message and "ms" in r.message for r in caplog.records)


def test_cli_options_exist_and_have_the_expected_defaults():
    # main()이 읽는 모든 옵션이 파서에 있어야 한다 (옵션을 지우다 실행할 때 AttributeError가 난 적이 있다)
    from aipt_analyzer.cli import build_parser

    args = build_parser().parse_args(["--exercise", "kneeup"])
    for name in ("model", "no_repair", "no_upload", "no_show", "record", "publish", "publish_info", "control", "seconds", "backend", "source", "thresholds", "messages"):
        assert hasattr(args, name), name
    assert args.model is None and args.no_repair is False
    assert build_parser().parse_args(["--exercise", "kneeup", "--no-repair", "--model", "heavy"]).no_repair is True
