// Parity check: HTML scorer vs eval/results.json (run `python3 eval/score.py --mock` first)
const fs = require('fs'), path = require('path');
const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const m = {}; new Function('module', 'document', js)(m, {getElementById: () => ({})});
const root = path.join(__dirname, '..', '..', 'frontend', 'mock');
const L = m.exports.loadLabels(m.exports.parseCsv(fs.readFileSync(path.join(root, 'labels.csv'), 'utf8')), []);
const ref = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'results.json'), 'utf8'));
const rd = f => fs.readFileSync(f, 'utf8').split('\n').filter(x => x.trim()).map(JSON.parse);
let bad = 0;
for (const r of ref.per_clip) {
  const c = m.exports.scoreClip(L[r.clip], rd(path.join(root, r.clip + '.jsonl')), rd(path.join(root, r.clip + '.debug.jsonl')), 30);
  for (const k of ['tp', 'fp', 'fn', 'tn', 'events_missed']) if (c[k] !== r[k]) { bad++; console.log('MISMATCH', r.clip, k, c[k], r[k]); }
  const a = c.ttal_s, b = r.ttal_s;
  if ((a == null) !== (b == null) || (a != null && Math.abs(a - b) > 1e-3)) { bad++; console.log('MISMATCH ttal', r.clip, a, b); }
}
console.log(bad ? 'FAIL' : `OK (${ref.per_clip.length} clips match score.py)`);
process.exit(bad ? 1 : 0);
