# -*- coding: utf-8 -*-
"""Feature registration. A registered id is attached code, not a migrated legacy feature."""
from __future__ import annotations


class FeatureRegistry:
    def __init__(self) -> None:
        self._features: dict[str, str] = {}

    def add(self, feature_id: str, status: str) -> None:
        if feature_id in self._features:
            raise ValueError("duplicate feature id")
        self._features[feature_id] = status

    def status(self, feature_id: str) -> str:
        return self._features.get(feature_id, "NOT_STARTED")

    def snapshot(self) -> dict[str, str]:
        return dict(self._features)
