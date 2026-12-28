"""Fold's normal launch path must not initiate update checks or telemetry."""

import os

os.environ.update(
    PYDANTIC_AI_NO_BANNER="1",
    PYDANTIC_AI_NO_VERSION_CHECK="1",
    OTEL_SDK_DISABLED="true",
    LOGFIRE_SEND_TO_LOGFIRE="false",
)
# An inherited SDK debug level could log request bodies and credentials.
os.environ.pop("OPENAI_LOG", None)
