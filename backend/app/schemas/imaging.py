"""مدخلات مفاتيح التصوير وتفسير الطبيب."""

import uuid

from pydantic import BaseModel, Field


class ImagingKeyIn(BaseModel):
    provider: str = Field(min_length=2, max_length=40)
    api_key: str = Field(min_length=8, max_length=400)
    display_name: str | None = Field(default=None, max_length=160)
    model_name: str | None = Field(default=None, max_length=160)
    base_url: str | None = Field(default=None, max_length=300)


class ImagingKeyToggle(BaseModel):
    enabled: bool


class InterpretationIn(BaseModel):
    findings: str = Field(min_length=4, max_length=4000)
    impression: str = Field(min_length=2, max_length=400)
    findings_ar: str | None = Field(default=None, max_length=4000)
    impression_ar: str | None = Field(default=None, max_length=400)


class AnalyzeIn(BaseModel):
    study_id: uuid.UUID | None = None
