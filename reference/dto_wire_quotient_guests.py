"""Same golden bytes, using only checked +,-,*,/, comparisons and calls."""
from pathlib import Path
import sys
from dto_wire_arithmetic_guests import helper, run

def quotient_helper():
    # Exact same control flow, classification and width; replace only the
    # named operations. No host specialization or precomputed result bytes.
    source = helper()
    if source.count("Integer.rem(") != 1 or source.count("Integer.mod(") != 9:
        raise ValueError("unexpected arithmetic helper inventory")
    prefix = """fnc raw_remainder(int n): int {
  return n - (n / 256) * 256;
}
fnc byte_mod(int n): int {
  if raw_remainder(n) < 0 then return raw_remainder(n) + 256; fi
  return raw_remainder(n);
}
"""
    source = prefix + source.replace("Integer.rem(n, 256)", "raw_remainder(n)")
    import re
    # Each modulus's second argument is exactly the final ', 256)'.
    source = re.sub(r"Integer\.mod\((.*), 256\)", r"byte_mod(\1)", source)
    if "Integer." in source:
        raise ValueError("named arithmetic left in quotient-only source")
    return source

if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), byte_helper=quotient_helper())
