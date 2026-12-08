from .base import AppSettings


class MotionSettings(AppSettings):
    """What the motion service reads. It runs JavaScript an agent wrote, so it is given none of
    the app's secrets. Every variable has a default: an unset secret refuses every render."""

    MOTION_SHARED_SECRET: str = ""
    MOTION_TIMEOUT_SECONDS: float = 600
    MOTION_MAX_CONCURRENT: int = 1


settings = MotionSettings()
