from datetime import datetime

from pydantic import BaseModel


class StageOut(BaseModel):
    stage: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    error: str | None = None


class CheckOut(BaseModel):
    id: str
    status: str
    external_id: str | None
    created_at: datetime
    completed_at: datetime | None
    webhook_status: str | None = None
    stages: list[StageOut] = []
