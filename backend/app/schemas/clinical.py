import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field


class HistoryIn(BaseModel):
    history_type: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=2, max_length=2000)
    event_date: date | None = None


class ConditionIn(BaseModel):
    condition_name: str = Field(min_length=2, max_length=160)
    severity: str | None = Field(default=None, max_length=40)
    diagnosed_on: date | None = None
    management_notes: str | None = Field(default=None, max_length=1000)


class EpisodeIn(BaseModel):
    episode_title: str = Field(min_length=2, max_length=160)
    injury_type: str | None = Field(default=None, max_length=160)
    chief_complaint: str = Field(min_length=4, max_length=2000)
    pain_level: int = Field(ge=0, le=10)
    onset_notes: str = Field(min_length=2, max_length=2000)
    body_region: str = Field(min_length=2, max_length=40)
    symptoms: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    height_cm: float | None = Field(default=None, ge=40, le=250)
    weight_kg: float | None = Field(default=None, ge=2, le=400)
    blood_type: str | None = Field(default=None, max_length=8)
    address: str | None = Field(default=None, max_length=240)
    emergency_notes: str | None = Field(default=None, max_length=1000)
    history: list[HistoryIn] = Field(default_factory=list)
    conditions: list[ConditionIn] = Field(default_factory=list)
    use_expert_system: bool = True


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(approved|modified)$")
    diagnosis_code: str | None = Field(default=None, max_length=32)
    diagnosis_name: str | None = Field(default=None, max_length=240)
    diagnosis_name_ar: str | None = Field(default=None, max_length=240)
    severity: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=4000)


class ChooseDoctorIn(BaseModel):
    doctor_id: uuid.UUID


class SlotIn(BaseModel):
    start: datetime
    end: datetime


class BookingIn(BaseModel):
    episode_id: uuid.UUID
    slot_id: uuid.UUID
    reason: str = Field(min_length=2, max_length=500)


class AdjustIn(BaseModel):
    start: datetime
    end: datetime
    reason: str = Field(min_length=2, max_length=500)


class CancelIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class AssignIn(BaseModel):
    episode_id: uuid.UUID
    doctor_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=1000)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    is_medical_alert: bool = False


class ConversationIn(BaseModel):
    episode_id: uuid.UUID
    conversation_type: str | None = None


class UrgentIn(BaseModel):
    episode_id: uuid.UUID
    reason: str = Field(min_length=2, max_length=240)
    content: str = Field(min_length=2, max_length=2000)
