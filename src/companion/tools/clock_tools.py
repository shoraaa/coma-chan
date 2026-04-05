from __future__ import annotations

from pydantic import BaseModel

from companion.utils.time import utc_now


class GetCurrentTimeInput(BaseModel):
    pass


class ClockTools:
    def get_current_time(self) -> str:
        return utc_now().isoformat()
