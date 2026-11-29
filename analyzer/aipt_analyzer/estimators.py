"""자세 추정기. Pose만 돌려주면 어떤 모델이든 꽂을 수 있다 (RTMPose 등으로 교체 가능)."""
from __future__ import annotations

from typing import Callable, Protocol

import numpy as np

from aipt_analyzer.pose import Pose


class PoseEstimator(Protocol):
    def estimate(self, frame_bgr: np.ndarray) -> Pose | None:
        """BGR 프레임에서 한 사람(가장 크게 보이는 사람)의 Pose. 없으면 None."""
        ...


EstimatorFactory = Callable[..., PoseEstimator]
_ESTIMATORS: dict[str, EstimatorFactory] = {}


def register_estimator(name: str) -> Callable[[EstimatorFactory], EstimatorFactory]:
    def deco(factory: EstimatorFactory) -> EstimatorFactory:
        _ESTIMATORS[name] = factory
        return factory

    return deco


def create_estimator(name: str, **kwargs) -> PoseEstimator:
    try:
        factory = _ESTIMATORS[name]
    except KeyError:
        raise ValueError(f"unknown estimator {name!r}; registered: {sorted(_ESTIMATORS)}") from None
    return factory(**kwargs)


# ---- MediaPipe -------------------------------------------------------------------------------------------

# MediaPipe 33점 -> COCO 17점의 인덱스. 왼쪽/오른쪽은 둘 다 '사람의' 왼쪽/오른쪽이라 그대로 대응한다.
_MP_TO_COCO = (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
MEDIAPIPE_MODELS = {"lite": "lite", "full": "full", "heavy": "heavy"}  # 크기별 pose_landmarker 모델
_MODEL_URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_{n}/float16/1/pose_landmarker_{n}.task"


def pose_from_mediapipe_landmarks(landmarks, width: int, height: int) -> Pose | None:
    """MediaPipe 랜드마크 33개(x, y는 0~1, visibility)에서 COCO 17점 Pose를 만든다. 없으면 None."""
    if not landmarks or len(landmarks) < 33:
        return None
    xy = np.array([[landmarks[i].x * width, landmarks[i].y * height] for i in _MP_TO_COCO], dtype=float)
    conf = np.array([float(getattr(landmarks[i], "visibility", 1.0) or 0.0) for i in _MP_TO_COCO], dtype=float)
    return Pose(xy, conf)


def _model_path(model: str) -> str:
    """lite | full | heavy 이면 캐시 폴더(~/.cache/aipt-analyzer)에 받아 두고 쓴다. 그 밖에는 .task 파일 경로."""
    from pathlib import Path

    if model not in MEDIAPIPE_MODELS:
        if not Path(model).is_file():
            raise FileNotFoundError(f"MediaPipe 모델 파일이 없습니다: {model} (lite | full | heavy 또는 .task 경로)")
        return model
    cache = Path.home() / ".cache" / "aipt-analyzer"
    path = cache / f"pose_landmarker_{model}.task"
    if not path.is_file():
        import urllib.request

        cache.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        try:
            urllib.request.urlretrieve(_MODEL_URL.format(n=model), tmp)  # noqa: S310 (고정된 공식 주소)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"MediaPipe {model} 모델을 내려받지 못했습니다 ({e}). 인터넷을 확인하거나 .task 파일 경로를 --model로 주세요") from e
        tmp.replace(path)
    return str(path)


@register_estimator("mediapipe")
class MediapipePoseEstimator:
    """MediaPipe PoseLandmarker. 영상(VIDEO) 모드라 프레임 사이를 추적해서 관절이 덜 튄다.

    모델: lite(가장 빠름, 보정 데이터를 뽑은 모델) | full(기본, 정확도와 속도의 균형) | heavy(가장 정확, 느림).
    사람은 한 명만 본다. 가려진 관절은 visibility가 낮게 나오고, 분석기는 min_keypoint_conf보다 낮으면 그 관절을 쓰지 않는다.
    """

    def __init__(self, model: str | None = None, min_detection: float = 0.5, min_tracking: float = 0.5, **_ignored) -> None:
        import os

        model = model or "full"
        os.environ.setdefault("GLOG_minloglevel", "2")  # MediaPipe(C++)의 정보·경고 로그를 줄인다
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision
        except ImportError as e:
            raise RuntimeError('mediapipe가 필요합니다: pip install -e ".[mediapipe]"') from e
        self._mp = mp
        options = vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=_model_path(model)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=min_detection,
            min_pose_presence_confidence=min_detection,
            min_tracking_confidence=min_tracking,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._last_ms = -1

    def estimate(self, frame_bgr: np.ndarray) -> Pose | None:
        import time

        h, w = frame_bgr.shape[:2]
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame_bgr[:, :, ::-1]))
        ms = max(int(time.monotonic() * 1000), self._last_ms + 1)  # VIDEO 모드는 시각이 계속 커져야 한다
        self._last_ms = ms
        result = self._landmarker.detect_for_video(image, ms)
        if not result.pose_landmarks:
            return None
        return pose_from_mediapipe_landmarks(result.pose_landmarks[0], w, h)


class TimedEstimator:
    """추정기를 감싸 프레임당 걸리는 시간을 재서 주기적으로 알린다. 모델(lite/full/heavy)을 골라 볼 때 쓴다."""

    def __init__(self, inner: PoseEstimator, name: str = "", every_s: float = 10.0) -> None:
        import logging

        self._inner, self._name, self._every = inner, name, every_s
        self._log = logging.getLogger("aipt.estimator")
        self._n = 0
        self._total = 0.0
        self._found = 0
        self._since = None

    def estimate(self, frame_bgr: np.ndarray) -> Pose | None:
        import time

        t0 = time.perf_counter()
        pose = self._inner.estimate(frame_bgr)
        now = time.perf_counter()
        self._n += 1
        self._total += now - t0
        self._found += pose is not None
        if self._since is None:
            self._since = now
        elif now - self._since >= self._every:
            self._log.info("자세 추정 %s: 프레임당 %.1f ms (사람 검출 %d%%, %d프레임)", self._name,
                           self._total / self._n * 1000, round(100 * self._found / self._n), self._n)
            self._n, self._total, self._found, self._since = 0, 0.0, 0, now
        return pose
