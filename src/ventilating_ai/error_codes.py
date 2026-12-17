"""Stable, user-facing error identifiers for the HTTP API and local runtime."""
from __future__ import annotations

LOCAL_ERROR_CODES={
    "cli":"VAI-1100", "state":"VAI-1200", "seed":"VAI-1503",
    "pin":"VAI-5102", "governance":"VAI-5101", "model":"VAI-5300",
    "idle_memory":"VAI-5201", "install":"VAI-5103",
}

HTTP_ERROR_CODES={
    400:"VAI-1400", 401:"VAI-1401", 402:"VAI-1402", 403:"VAI-1403",
    404:"VAI-1404", 409:"VAI-1409", 410:"VAI-1410", 413:"VAI-1413",
    422:"VAI-1422", 426:"VAI-1426", 429:"VAI-1429", 500:"VAI-1500",
    502:"VAI-1502", 503:"VAI-1503", 504:"VAI-1504",
}


def error_code_for_status(status:int)->str:
    return HTTP_ERROR_CODES.get(status,"VAI-1500" if status>=500 else "VAI-1400")


def format_http_error(status:int,message:str)->str:
    return f"{error_code_for_status(status)} HTTP {status}: {message}"
