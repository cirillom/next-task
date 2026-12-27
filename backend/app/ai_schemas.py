from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.i18n import localized


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


ProviderId = Literal["gemini", "openai", "anthropic", "ollama"]


class AISettingsRead(StrictModel):
    provider: ProviderId
    name: str
    active: bool
    configured: bool
    masked_key: str | None
    model: str | None
    server: str | None


class AIConnectionUpdate(StrictModel):
    api_key: str | None = Field(default=None, max_length=512)
    server: str | None = Field(default=None, max_length=500)

    @field_validator("api_key", mode="before")
    @classmethod
    def clean_api_key(cls, value: str | None) -> str | None:
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if not (cleaned.isascii() and cleaned.isprintable()):
            raise ValueError(localized("api.enterAnApiKey"))
        return cleaned


class AIModelRead(StrictModel):
    id: str
    name: str


class AIModelUpdate(StrictModel):
    model: str = Field(min_length=1, max_length=200)


class TextToTaskRequest(StrictModel):
    text: str = Field(min_length=1, max_length=12_000)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(localized("api.textCannotBeBlank"))
        return cleaned


class GeneratedTask(StrictModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=20_000)
    urgency_words: str | None = None
    priority: int = Field(ge=1, le=5)
    date_words: str | None = None
    due_date: date | None
    parent_task_id: int | None = None
    tag_names: list[str] = Field(max_length=12)

    @field_validator("title")
    @classmethod
    def clean_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(localized("api.valueCannotBeBlank"))
        return cleaned


class TextToTaskDraft(StrictModel):
    title: str
    description: str | None
    priority: int
    due_date: date | None
    parent_task_id: int | None = None
    existing_tag_ids: list[int]
    new_tag_names: list[str]
    model: str
