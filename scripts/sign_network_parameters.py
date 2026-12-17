#!/usr/bin/env python3
"""Sign a complete versioned network-parameter JSON document with an Ed25519 key."""
import argparse
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ventilating_ai.crypto import b64,canonical_json
from ventilating_ai.governance import CONFIG_FORMAT_VERSION,validate_parameters
from ventilating_ai.cli import VAIArgumentParser


def main():
    parser=VAIArgumentParser(description=__doc__)
    parser.add_argument("--version",type=int,required=True)
    parser.add_argument("--effective-at",type=float,required=True,help="UTC Unix timestamp")
    parser.add_argument("--parameters",type=Path,required=True,help="JSON object with every supported parameter")
    parser.add_argument("--signing-key",type=Path,required=True,help="offline Ed25519 private key; never commit it")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    key=serialization.load_pem_private_key(args.signing_key.read_bytes(),password=None)
    if not isinstance(key,Ed25519PrivateKey): parser.error("signing key must be Ed25519")
    parameters=validate_parameters(json.loads(args.parameters.read_text(encoding="utf-8")))
    fields={"format_version":CONFIG_FORMAT_VERSION,"version":args.version,
            "effective_at":args.effective_at,"parameters":parameters}
    config={**fields,"signature":b64(key.sign(canonical_json(fields)))}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(config,sort_keys=True,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__": main()
