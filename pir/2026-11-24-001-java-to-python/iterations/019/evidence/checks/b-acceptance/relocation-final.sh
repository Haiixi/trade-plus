#!/bin/bash
# B's final relocation test: fresh copy of the final round-19 tree, own venv, private TMPDIR (forces a real Maven build).
set -u
SRC=/root/workspace/projects/trade-pulse
DST=/tmp/pir19-b-reloc/root
rm -rf /tmp/pir19-b-reloc
mkdir -p $DST/runtime/python $DST/tradepulse-bootstrap $DST/pir /tmp/pir19-b-reloc/tmp
cd $SRC
cp -a .git $DST/.git
cp pom.xml $DST/pom.xml
cp -a tradepulse-bootstrap/pom.xml tradepulse-bootstrap/src $DST/tradepulse-bootstrap/
cp -a runtime/python/tradepulse_runtime runtime/python/pyproject.toml runtime/python/.venv runtime/python/tests $DST/runtime/python/
find $DST/runtime/python -name '__pycache__' -type d -prune -exec rm -rf {} +
cp -a pir/2026-11-24-001-java-to-python $DST/pir/
cd $DST
PY=runtime/python/.venv/bin/python
E=pir/2026-11-24-001-java-to-python/iterations/019/evidence
export TMPDIR=/tmp/pir19-b-reloc/tmp
echo "copy: $(du -sh $DST | cut -f1) | target jar present: $(ls tradepulse-bootstrap/target 2>/dev/null | wc -l) | HEAD $(git rev-parse --short HEAD)"
echo "== 1. forced fresh build (no shared cache) =="
$PY -B $E/java-baseline/build_java_artifact.py --no-reuse > /tmp/pir19-verify/reloc-final-build.log 2>&1; echo "build exit=$?"
$PY -B - <<'PYEOF'
import json
a=json.load(open('pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/java-artifact.json'))
print("  build_mode:", a.get('build_mode'), "| cache_reused:", a.get('cache_reused'), "| jar:", a['jar_sha256'][:16], "| classes:", a['classes_digest'][:16], "| tree:", a['source_tree_digest'][:16])
print("  jar_path:", a['jar_path'])
print("  legacy_target_jar:", a.get('legacy_target_jar', {}).get('status'), "| limitations:", a.get('limitations'))
PYEOF
echo "== 2. replay in the copy (compares against the shipped reference) =="
rm -rf $E/java-baseline/runs/run-*
$PY -B $E/java-baseline/run_java_baseline.py --label B-relocation-final > /tmp/pir19-verify/reloc-final-run.log 2>&1; echo "replay exit=$?"
$PY -B - <<'PYEOF'
import json
jb='pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/'
l=json.load(open(jb+'latest.json')); r=json.load(open(jb+l['results']))
print("  exit:", l['exit_code'], "| reference_matches:", l['reference_matches'], "| identity:", l['reference_artifact_identity_matches'], "| jar_bytes_match:", l['jar_bytes_match_reference'])
print("  maps PASS:", sum(1 for m in r['mappings'] if m['status']=='PASS'), "/", len(r['mappings']), "| failed assertions:", sum(1 for a in r['assertions'] if a['result']!='PASS'))
print("  workspace_root:", r['workspace_root']); print("  jar used:", r['artifact_used']['jar_path'])
c=r['cleanup']; print("  cleanup ok:", c['diagnostic'] is None and not c['listening_ports'] and not c['java_processes_left'] and not c['leaked_workdirs'])
PYEOF
echo "== 3. index tools in the copy =="
$PY -B $E/index/build_evidence_index.py --check; echo "index --check exit=$?"
$PY -B $E/index/check_evidence_index.py | tail -1; echo "index checker exit=${PIPESTATUS[0]}"
echo "== 4. root & package localization in the copy =="
$PY -B -c "
import sys
from pathlib import Path
sys.path.insert(0, 'pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline')
import baseline_common as c
print('  common.ROOT == copy root:', c.ROOT == Path.cwd().resolve(), '| harness inside root:', c.HARNESS.resolve().is_relative_to(c.ROOT))
p = c.ensure_runtime_on_path(); print('  tradepulse_runtime from:', p, '| inside copy:', Path(p).resolve().is_relative_to(Path.cwd().resolve()))
"
