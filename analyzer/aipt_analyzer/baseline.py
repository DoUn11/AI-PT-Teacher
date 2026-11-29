"""사람마다 다른 '서 있을 때의 값'을 기준으로 삼는다.

몸통 길이/어깨 너비처럼 체형·카메라 각도·모델에 따라 값 자체가 달라지는 특징은 절대 기준(예: 1.313)으로 판정하면
정자세인데도 틀렸다고 나오기 쉽다. 서 있는 동안의 값(중앙값)을 그 사람의 기준으로 잡고, 운동 중 값이 기준 대비 얼마나 변했는지로 판정한다.
"""
from __future__ import annotations

from collections import deque
from statistics import median

MIN_SAMPLES = 15  # 기준을 믿기 시작하는 최소 프레임 수 (약 0.5초)
WINDOW = 90  # 최근 이만큼의 서 있는 프레임으로 기준을 잡는다 (약 3초). 카메라와의 거리가 바뀌면 따라간다


class Baseline:
    """특징별로 서 있는 동안의 값을 모아 중앙값을 돌려준다. 세트가 바뀌어 분석기를 새로 만들어도 같은 객체를 넘겨 이어 쓴다."""

    def __init__(self, window: int = WINDOW, min_samples: int = MIN_SAMPLES) -> None:
        self._window, self._min = window, min_samples
        self._samples: dict[str, deque[float]] = {}

    def add(self, name: str, value: float) -> None:
        self._samples.setdefault(name, deque(maxlen=self._window)).append(value)

    def get(self, name: str) -> float | None:
        s = self._samples.get(name)
        return median(s) if s is not None and len(s) >= self._min else None

    def reset(self) -> None:
        self._samples.clear()
