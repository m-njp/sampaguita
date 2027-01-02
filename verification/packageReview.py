import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from sampaguita.core.shared import RESULTS, sha

PACKAGES = {
    "extractionArchive/Sampaguita-Phase-A.zip": ("verify.py", "95a515ab42dd20c54788588c5a378ad4e2093eb216e9ce4b9ad2c73114ae750d"),
    "extractionArchive/Sampaguita-Phase-B.zip": ("verify_b.py", "3499367a57b85ad482e8bd1f9d92b5156fa306d58dd356e0070ba30fd6f463f5"),
    "extractionArchive/Sampaguita-Phase-C.zip": ("verify_c.py", "ac5e48f548995eb47d1efc61068e8537b769aa44ad242adb99a08b4789c99122"),
    "publishedSummaries/Sampaguita-PDF-Review.zip": ("followup.py", "2917d85deb5034f776d4b9f1596524748e52c86e0131ae299d13c1a511cf95d6"),
    "revisionTraces/Sampaguita-Phase-F.zip": ("verify_f.py", "5a4bf2f458bc27de74256be3e1d60e8acf3c8af4bbbe6401173896f922f50c43"),
}
ONLY_PACKAGED = {"visual.csv", "f_visual.csv", "followup_amounts.csv", "followup_positions.csv"}
REPLAY = "import runpy, sys; sys.path.append('.'); runpy.run_path(sys.argv[1], run_name='__main__')"


def verify_package(name, root=RESULTS):
    script, recorded = PACKAGES[name]
    path = root / name
    if sha(path) != recorded:
        raise ValueError(f"Changed package {name}")
    with TemporaryDirectory() as folder, ZipFile(path) as package:
        for member in package.namelist():
            data = package.read(member)
            Path(folder, member).write_bytes(data)
            if member.endswith(".csv") and member not in ONLY_PACKAGED:
                copy = next(place / member for place in (path.parent, root / "patternModel") if (place / member).exists())
                if copy.read_bytes() != data:
                    raise ValueError(f"Changed file {copy}")
        subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", REPLAY, script], cwd=folder, check=True)
