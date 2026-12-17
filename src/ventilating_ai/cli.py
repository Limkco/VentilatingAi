"""Common command-line parser with stable VAI error identifiers."""
import argparse
import sys


class VAIArgumentParser(argparse.ArgumentParser):
    def error(self,message):
        self.print_usage(sys.stderr)
        self.exit(2,f"{self.prog}: VAI-1100: {message}\n")
