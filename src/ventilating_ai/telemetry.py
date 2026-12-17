"""Explicit opt-in, privacy-minimized crash reporting to an operator-chosen endpoint."""
from __future__ import annotations

import json
import os
import platform
import re
import sys
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request,urlopen

from . import __version__

CODE_RE=re.compile(r"^VAI-[0-9]{4}$")
ALLOWED_COMPONENTS={"client","worker","coordinator"}
ALLOWED_EXCEPTION_CLASSES={"AssertionError","ImportError","IndexError","KeyError","MemoryError",
                           "OSError","RuntimeError","TimeoutError","TypeError","ValueError"}
ALLOWED_PLATFORM_FAMILIES={"Linux","Windows","Darwin"}


def default_telemetry_path()->Path:
    config_root=Path(os.environ.get("XDG_CONFIG_HOME",Path.home()/".config"))
    return config_root/"ventilatingai"/"telemetry.json"


def _validated_endpoint(endpoint):
    if not isinstance(endpoint,str) or len(endpoint)>2048:
        raise ValueError("telemetry endpoint must be an HTTPS URL no longer than 2048 characters")
    parsed=urlparse(endpoint)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("telemetry endpoint must be an HTTPS URL without embedded credentials")
    return endpoint


class TelemetrySettings:
    def __init__(self,path=None):
        self.path=Path(path) if path else default_telemetry_path()

    def load(self):
        if not self.path.exists():
            return {"enabled":False,"endpoint":None}
        data=json.loads(self.path.read_text(encoding="utf-8"))
        if (not isinstance(data,dict) or isinstance(data.get("format_version"),bool)
                or data.get("format_version")!=1 or not isinstance(data.get("enabled"),bool)):
            raise ValueError("invalid telemetry preference file")
        endpoint=data.get("endpoint")
        if data["enabled"]:
            endpoint=_validated_endpoint(endpoint)
        return {"enabled":data["enabled"],"endpoint":endpoint}

    def save(self,data):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        os.chmod(self.path.parent,0o700)
        temporary=self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"format_version":1,**data},sort_keys=True)+"\n",encoding="utf-8")
        os.chmod(temporary,0o600)
        os.replace(temporary,self.path)

    def enable(self,endpoint):
        self.save({"enabled":True,"endpoint":_validated_endpoint(endpoint)})

    def disable(self):
        # Disabling must also work if a previously saved preference is malformed.
        self.save({"enabled":False,"endpoint":None})


def build_crash_payload(component,exception,now=None):
    from . import __version__
    component=component if component in ALLOWED_COMPONENTS else "other"
    exception_name=type(exception).__name__
    exception_class=exception_name if exception_name in ALLOWED_EXCEPTION_CLASSES else "OtherException"
    platform_family=platform.system()
    if platform_family not in ALLOWED_PLATFORM_FAMILIES:
        platform_family="Other"
    code=getattr(exception,"code",None)
    if not isinstance(code,str) or not CODE_RE.fullmatch(code):
        code="VAI-1500" if isinstance(exception,Exception) else "VAI-0000"
    now=now or datetime.now(timezone.utc)
    return {"schema_version":1,"event":"uncaught_cli_exception","component":component,
            "app_version":__version__,"python_version":f"{sys.version_info.major}.{sys.version_info.minor}",
            "platform_family":platform_family,"exception_class":exception_class,
            "error_code":code,"date_utc":now.strftime("%Y-%m-%d")}


def report_uncaught_exception(component,exception,settings_path=None,timeout=3.0):
    """Send an allowlisted crash summary only when an explicit opt-in is present."""
    if isinstance(exception,(KeyboardInterrupt,SystemExit,GeneratorExit)):
        return False
    try:
        settings=TelemetrySettings(settings_path).load()
        if not settings["enabled"]:
            return False
        endpoint=_validated_endpoint(settings["endpoint"])
        body=json.dumps(build_crash_payload(component,exception),separators=(",",":" )).encode("utf-8")
        request=Request(endpoint,data=body,method="POST",headers={"Content-Type":"application/json","Accept":"application/json"})
        with urlopen(request,timeout=timeout) as response:
            return 200<=response.status<300
    except Exception:
        # Crash reporting must never mask the original error or prevent process shutdown.
        return False


def install_crash_reporter(component,settings_path=None):
    previous=sys.excepthook
    def hook(exc_type,exc_value,traceback):
        report_uncaught_exception(component,exc_value,settings_path)
        previous(exc_type,exc_value,traceback)
    sys.excepthook=hook
