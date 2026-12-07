from typing import Literal

Permission = Literal[
    "profile:read",
    "tasks:read",
    "tasks:write",
    "tags:read",
    "tags:write",
    "pomodoro:read",
    "pomodoro:write",
    "notifications:read",
    "notifications:write",
    "settings:read",
    "settings:write",
    "gemini:read",
    "gemini:write",
]
