"""Versioned, signed network parameters and local policy validation."""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from pathlib import Path

from .crypto import canonical_json,load_ed25519_public,unb64

CONFIG_FORMAT_VERSION=1
DEFAULT_PARAMETERS={
    "worker_point_price":1,
    "low_reputation_hourly_limit":3,
    "standard_reputation_hourly_limit":10,
    "high_reputation_hourly_limit":25,
    "low_reputation_concurrent_limit":1,
    "standard_reputation_concurrent_limit":3,
    "high_reputation_concurrent_limit":3,
    "task_timeout_seconds":300,
    "audit_probability":1.0,
}


def validate_parameters(parameters):
    if not isinstance(parameters,dict) or set(parameters)!=set(DEFAULT_PARAMETERS):
        raise ValueError("governance parameters must contain the complete supported parameter set")
    result={}
    for key,value in parameters.items():
        if key in ("worker_point_price","low_reputation_hourly_limit","standard_reputation_hourly_limit","high_reputation_hourly_limit","low_reputation_concurrent_limit","standard_reputation_concurrent_limit","high_reputation_concurrent_limit","task_timeout_seconds"):
            maximum=100 if key=="worker_point_price" else 86400
            if isinstance(value,bool) or not isinstance(value,int) or value<1 or value>maximum:
                raise ValueError(f"{key} must be an integer from 1 to {maximum}")
        elif key=="audit_probability":
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=1:
                raise ValueError("audit_probability must be between 0 and 1")
            value=float(value)
        result[key]=value
    return result


def verify_governance_config(config,public_key,now=None):
    now=time.time() if now is None else now
    if (not isinstance(config,dict) or isinstance(config.get("format_version"),bool)
            or config.get("format_version")!=CONFIG_FORMAT_VERSION):
        raise ValueError("unsupported network-governance format version")
    version=config.get("version")
    effective_at=config.get("effective_at")
    if isinstance(version,bool) or not isinstance(version,int) or version<1:
        raise ValueError("governance version must be a positive integer")
    if (isinstance(effective_at,bool) or not isinstance(effective_at,(int,float))
            or not math.isfinite(effective_at) or effective_at<0):
        raise ValueError("effective_at must be a Unix timestamp")
    parameters=validate_parameters(config.get("parameters"))
    fields={"format_version":CONFIG_FORMAT_VERSION,"version":version,
            "effective_at":effective_at,"parameters":parameters}
    try:
        load_ed25519_public(public_key).verify(unb64(config.get("signature","")),canonical_json(fields))
    except Exception as exc:
        raise ValueError("network-governance signature verification failed") from exc
    return {**fields,"signature":config["signature"],"active":effective_at<=now}


def load_governance_file(config_path,public_key_path,now=None):
    config=json.loads(Path(config_path).read_text(encoding="utf-8"))
    key=Path(public_key_path).read_text(encoding="ascii")
    return verify_governance_config(config,key,now)


def verify_peer_parameters(payload,public_key,known_version=0,now=None):
    config=payload.get("governance") if isinstance(payload,dict) else None
    if config is None:
        if payload.get("active_version",0)>0:
            raise ValueError("Coordinator omitted the active signed governance file")
        if known_version>0:
            raise ValueError("Coordinator governance version rollback/removal detected; refusing this peer")
        return {"version":0,"parameters":DEFAULT_PARAMETERS.copy(),"active":True}
    verified=verify_governance_config(config,public_key,now)
    if verified["version"]<known_version:
        raise ValueError("Coordinator governance version rollback detected; refusing this peer")
    if not verified["active"]:
        raise ValueError("Coordinator advertised a governance file before its effective time")
    if (isinstance(payload.get("active_version"),bool) or not isinstance(payload.get("active_version"),int)
            or payload.get("active_version")!=verified["version"]):
        raise ValueError("Coordinator active governance version does not match its signed file")
    if validate_parameters(payload.get("parameters"))!=verified["parameters"]:
        raise ValueError("Coordinator parameters do not match the signed governance file")
    if payload.get("effective_at")!=verified["effective_at"]:
        raise ValueError("Coordinator effective time does not match the signed governance file")
    return verified


def verify_and_store_peer_governance(payload,public_key_path,state_dir):
    """Verify signed parameters and persist a local anti-rollback version floor."""
    state_dir=Path(state_dir)
    version_file=state_dir/"governance-version"
    digest_file=state_dir/"governance-digest"
    known=int(version_file.read_text(encoding="ascii")) if version_file.exists() else 0
    config=payload.get("governance") if isinstance(payload,dict) else None
    if config is not None and not public_key_path:
        raise ValueError("Coordinator uses signed governance parameters; pin its governance public key")
    key=Path(public_key_path).read_text(encoding="ascii") if public_key_path else ""
    verified=verify_peer_parameters(payload,key,known)
    if verified["version"]>0:
        canonical_config={key:verified[key] for key in ("format_version","version","effective_at","parameters","signature")}
        fingerprint=hashlib.sha256(canonical_json(canonical_config)).hexdigest()
        if verified["version"]==known and digest_file.exists():
            pinned=digest_file.read_text(encoding="ascii").strip()
            if pinned!=fingerprint:
                raise ValueError("Coordinator changed a signed governance document without increasing its version")
        if verified["version"]>known or not digest_file.exists():
            state_dir.mkdir(parents=True,exist_ok=True)
            for target,value in ((version_file,str(verified["version"])),(digest_file,fingerprint)):
                temporary=target.with_suffix(".tmp")
                temporary.write_text(value,encoding="ascii")
                os.chmod(temporary,0o600)
                os.replace(temporary,target)
    return verified
