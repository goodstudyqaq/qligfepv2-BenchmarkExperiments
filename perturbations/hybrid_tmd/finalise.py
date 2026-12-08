"""Turn QligFEP --hybrid-topology tmd output into inputs for fep.run_hrex on QGPU, HMR at 4 fs.

    python finalise.py SRC DEST [--langevin]    SRC/<1.water|2.protein>/FEP_*/inputfiles -> DEST/<same>

Per edge and leg: dualtop.top (as is), FEP1.fep (Q soft-core -> Gapsys soft-core), md_0500_0500.inp
(4 fs, hmr on, bath_coupling 100 fs, H-bond constraints only), and the mapping for reference.
--langevin adds "thermostat langevin" after bath_coupling (needs the QGPU Langevin branch).
"""
import re
import shutil
import sys
from pathlib import Path

langevin = "--langevin" in sys.argv
src, dest = (Path(a) for a in sys.argv[1:] if a != "--langevin")


def gapsys(text):
    out, section = [], None
    for line in text.splitlines():
        s = line.split("!")[0].strip()
        if s.startswith("["):
            section = s.lower()
        elif section == "[fep]" and s.startswith("softcore_use_max_potential"):
            line = "softcore_use_max_potential off\nsoftcore_method gapsys"
        elif section == "[fep]" and s.startswith("softcore_method"):
            continue
        elif section == "[softcore]" and len(s.split()) == 3:
            atom, one, two = s.split()
            line = f"{atom:<6s}{'1' if float(two) else '0':>6s}{'1' if float(one) else '0':>6s}"
        out.append(line)
    return "\n".join(out) + "\n"


def md(text):
    def put(key, value, t):
        new, n = re.subn(rf"(?m)^{key}\s+\S+.*$", f"{key:26s}{value}", t)
        assert n == 1, key
        return new
    text = put("stepsize", "4.0", text)
    text = put("bath_coupling", "100.0", text)
    text = put("shake_solute", "off", text)
    text = put("shake_hydrogens", "on", text)
    assert "hmr" not in text
    if langevin:
        text = re.sub(r"(?m)^(bath_coupling .*)$", lambda m: m.group(1) + "\n" + f"{'thermostat':26s}langevin", text, count=1)
    return text.replace("[MD]\n", "[MD]\nhmr                       on\n", 1)


done = 0
for leg in ("1.water", "2.protein"):
    for edge in sorted((src / leg).glob("FEP_*")):
        i, o = edge / "inputfiles", dest / leg / edge.name / "inputfiles"
        if not (i / "dualtop.top").is_file():
            print("no topology:", leg, edge.name)
            continue
        o.mkdir(parents=True, exist_ok=True)
        shutil.copy(i / "dualtop.top", o)
        fep = gapsys((i / "FEP1.fep").read_text())
        assert "softcore_method gapsys" in fep
        (o / "FEP1.fep").write_text(fep)
        (o / "md_0500_0500.inp").write_text(md((i / "md_0500_0500.inp").read_text()))
        for extra in ("hybrid_mapping.json", "fep_config.json", "top_p.pdb"):
            if (i / extra).is_file():
                shutil.copy(i / extra, o)
        done += 1
print("inputs written:", done)
