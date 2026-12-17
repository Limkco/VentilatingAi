"""Common command-line parser with stable VAI error identifiers."""
import argparse
import sys

from .i18n import default_language,configure_plain_text


def add_accessibility_options(parser,low_memory=False):
    parser.add_argument("--lang",choices=("en","zh"),default=default_language(),
                        help="CLI prompt language: en or zh (or set VAI_LANG)")
    parser.add_argument("--plain",action="store_true",help="plain text mode; disable terminal color/ANSI output")
    if low_memory:
        parser.add_argument("--low-memory",action="store_true",help="use conservative buffers, polling, and idle resource settings")
    return parser


def apply_client_low_memory_profile(args):
    args.chunk_size=min(args.chunk_size,1200)
    args.merge_local_model=None
    return args


def configure_cli(args):
    configure_plain_text(getattr(args,"plain",False))


class VAIArgumentParser(argparse.ArgumentParser):
    def error(self,message):
        self.print_usage(sys.stderr)
        self.exit(2,f"{self.prog}: VAI-1100: {message}\n")
