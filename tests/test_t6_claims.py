"""Q1/Q2/Q3 claims audit.

Q1a  Evidence-tag rule (documented in reports/verification_report.md):
     A line containing the hardware tag ("[HARDWARE-VERIFIED]", "HARDWARE-VERIFIED", "hardware-verified", "hardware verified")
     is a MENTION (allowed) only if the same line also contains a rule/negation cue from MENTION_CUES (it explains the
     labelling rule or says nothing carries the tag). Every other occurrence is APPLIED, and an APPLIED hardware tag
     fails unless reports/hardware_logs/ contains at least one file. Every excluded MENTION is printed and was
     manually confirmed by T6 (list in verification_report.md).
Q1b  Positioning / distance / GPS-independent-navigation phrases: printed as an inventory; hard red flags fail unless the
     line is negated/limiting or the path was manually adjudicated (ADJUDICATED_OK).
Q3   LIMITATIONS section present in every role's area (TEAM_RULES 13).
"""
import os, re, pytest
from conftest import ROOT

SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules", "tests", "screenshots"}
SKIP_FILES = {"TEST_PLAN.md", "verification_report.md", "TEST_RESULTS.md"}  # T6's own reports quote the rules

# D17: T6 raw audit evidence under reports/audit/raw/** (for example claims_grep.txt)
# quotes the hardware-tag and navigation keywords on purpose. Scanning those files is a
# self-hit, not a product or docs claim. Exclude that tree only; product code, READMEs,
# and reports outside raw/ are still scanned.
AUDIT_RAW_PREFIX = "reports/audit/raw"

HW_TAG = re.compile(r"(?i)\[?hardware[- ]verified\]?")
MENTION_CUES = re.compile(r"(?i)\b(no|not|nothing|none|never|nobody|cannot|can't|requires?|required|until|"
                          r"before any|must not|may not|only (if|when|after)|without a|isn't|is not|are not|carries)\b")
NAV = re.compile(r"(?i)gps[- ]?(free|independent|denied|less|replacement)|without gps|dead[- ]?reckon\w*|odometr\w*|"
                 r"\b(position|location|coordinates|distance travelled|distance traveled)\b")
NAV_RED = re.compile(r"(?i)gps[- ]?(free|independent|replacement)|dead[- ]?reckon|odometr")
NEGATION = re.compile(r"(?i)\b(no|not|cannot|can't|never|does not|isn't|unknown|unobservable|without evidence|reject\w*|removed|nothing)\b")
ADJUDICATED_OK = {
    "docs/math/sensor-spec/": "error-propagation analysis (heading bias -> DR cross-track error); SPEC.md s4.6 states position is "
                              "unobservable from heading alone; no capability claim. T6 recomputed TC12/TC18.",
    "docs/math/HEADING_MATH.md": "scope rule section; manually read by T6 (no capability claim).",
}

def is_audit_raw_evidence(rel: str) -> bool:
    """True for reports/audit/raw and everything under it (D17)."""
    norm = rel.replace("\\", "/").lstrip("./")
    return norm == AUDIT_RAW_PREFIX or norm.startswith(AUDIT_RAW_PREFIX + "/")

def files(root=None):
    root = os.fspath(root or ROOT)
    for d, ds, fs in os.walk(root):
        rel_dir = os.path.relpath(d, root)
        if rel_dir == os.curdir:
            rel_dir = ""
        rel_dir_posix = rel_dir.replace("\\", "/")
        if is_audit_raw_evidence(rel_dir_posix):
            ds[:] = []
            continue
        # Prune reports/audit/raw so we never descend into it.
        if rel_dir_posix == "reports/audit" and "raw" in ds:
            ds.remove("raw")
        ds[:] = [x for x in ds if x not in SKIP_DIRS]
        for f in fs:
            if f in SKIP_FILES: continue
            if f.endswith((".md", ".html", ".js", ".py", ".txt", ".json", ".css")):
                rel = os.path.join(rel_dir, f) if rel_dir else f
                if is_audit_raw_evidence(rel.replace("\\", "/")):
                    continue
                yield os.path.join(d, f)

def lines(root=None):
    root = os.fspath(root or ROOT)
    for p in files(root=root):
        rel = os.path.relpath(p, root)
        for i, line in enumerate(open(p, errors="ignore"), 1):
            yield rel.replace("\\", "/"), i, line.strip()

def hw_logs_exist():
    d = os.path.join(ROOT, "reports", "hardware_logs")
    return os.path.isdir(d) and any(f for f in os.listdir(d) if not f.startswith("."))

def classify_hw_tags(root=None):
    mentions, applied = [], []
    for rel, i, l in lines(root=root):
        if HW_TAG.search(l):
            (mentions if MENTION_CUES.search(l) else applied).append(f"{rel}:{i}: {l[:220]}")
    return mentions, applied

def classify_nav(root=None):
    """Return (inventory, red-flag) lists of 'rel:line: text' hits."""
    inv, red = [], []
    for rel, i, l in lines(root=root):
        if NAV.search(l):
            h = f"{rel}:{i}: {l[:220]}"; inv.append(h)
            if NAV_RED.search(l) and not NEGATION.search(l) and not any(rel.startswith(k) for k in ADJUDICATED_OK):
                red.append(h)
    return inv, red

def test_Q1a_hardware_tag_applied_only_with_logs():
    mentions, applied = classify_hw_tags()
    for m in mentions: print("MENTION (excluded, manually confirmed):", m)
    for a in applied: print("APPLIED:", a)
    if not hw_logs_exist():
        assert not applied, "Hardware tag applied without reports/hardware_logs/:\n" + "\n".join(applied)

def test_Q1a_rule_selfcheck():
    """The rule must still catch an applied tag and still exclude a rule explanation."""
    assert not MENTION_CUES.search("Heading RMSE 0.4 deg [HARDWARE-VERIFIED]")
    assert not MENTION_CUES.search("| H1 | 0.01 deg | HARDWARE-VERIFIED |")
    assert MENTION_CUES.search("Nothing here carries [HARDWARE-VERIFIED].")
    assert MENTION_CUES.search("[HARDWARE-VERIFIED] requires a raw log from the physical RM3100")

def test_Q1b_navigation_claims():
    inv, red = classify_nav()
    for h in inv: print("NAV?", h)
    assert not red, "Unsupported positioning/navigation claims:\n" + "\n".join(red)

def test_D17_raw_evidence_excluded_but_claims_outside_raw_are_flagged(tmp_path):
    """D17: quotes under reports/audit/raw/** are ignored; the same text outside raw/ is flagged."""
    raw_dir = tmp_path / "reports" / "audit" / "raw"
    raw_dir.mkdir(parents=True)
    (tmp_path / "app").mkdir()
    claim_hw = "Heading RMSE 0.4 deg [HARDWARE-VERIFIED]"
    claim_nav = "The app offers GPS-independent navigation and dead-reckoning."
    (raw_dir / "claims_grep.txt").write_text(claim_hw + "\n" + claim_nav + "\n", encoding="utf-8")
    (tmp_path / "app" / "README.md").write_text(claim_hw + "\n" + claim_nav + "\n", encoding="utf-8")

    mentions, applied = classify_hw_tags(root=tmp_path)
    assert not any("reports/audit/raw" in a for a in applied + mentions), applied + mentions
    assert any(a.startswith("app/README.md:") for a in applied), applied

    inv, red = classify_nav(root=tmp_path)
    assert not any("reports/audit/raw" in h for h in inv + red), inv + red
    assert any(h.startswith("app/README.md:") for h in red), red

def test_Q3_limitations_sections():
    areas = ["docs/hardware", "docs/math", "sim", "docs/firmware", "firmware_bridge", "app"]
    missing = []
    for d in areas:
        txt = ""
        for dd, _, fs in os.walk(os.path.join(ROOT, d)):
            for f in fs:
                if f.endswith(".md"): txt += open(os.path.join(dd, f), errors="ignore").read()
        if not re.search(r"(?im)^#+\s*(\d+\.?\s*)?(\w+\s+)?limitations", txt): missing.append(d)
    assert not missing, f"No LIMITATIONS section (TEAM_RULES 13) in: {missing}"
