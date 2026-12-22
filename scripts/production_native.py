"""Production native drawing dispatch, reusing the isolated native drawing lifecycle."""

from pathlib import Path
import sys
import feature_native
from stage_review import module, review, preflight

if __name__ == "__main__":
    args = sys.argv[2:] if sys.argv[1:2] == ["--"] else sys.argv[1:]
    if len(args) == 1 and args[0] not in ("-h", "--help"):
        preflight(Path(args[0]).resolve(), drawing=True)
    raise SystemExit(feature_native.main(module, review))
