"""Small response models shared by the FastAPI routes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(ge=1, le=1000)
    offset: int = Field(ge=0)
    total: int = Field(ge=0)
    next_offset: int | None = Field(default=None, ge=0)


class ItemPage(BaseModel):
    model_config = ConfigDict(extra="allow")

    items: list[dict[str, Any]]
    page: Page


class FeatureCollection(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["FeatureCollection"]
    features: list[dict[str, Any]]
    page: Page
