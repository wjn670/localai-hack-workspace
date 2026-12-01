// Dev checks for the labeler. Run: node frontend/labeler/csv-check.js [extra.mp4 expectedFps expectedFrames]
// 1) CSV + per-clip <clip>.json export/import round trip. 2) MP4 frame index returns real fps and frame count.
const fs = require('fs');
const html = fs.readFileSync(__dirname + '/index.html', 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const grab = re => js.match(re)[0];
const mp4 = js.split('/* mp4-start */')[1].split('/* mp4-end */')[0];
const exp = js.split('/* export-start */')[1].split('/* export-end */')[0];

const makeEnv = () => new Function(
  'let rows=[], splits={}, info={}, tables={}; const r4 = t => Math.round(t * 1e4) / 1e4;' +
  'const persist=()=>{}, render=()=>{};' +
  grab(/function floorIdx[\s\S]*?\n}\n/) + grab(/function nearestIdx[\s\S]*?\n}\n/) + grab(/function frameOf[\s\S]*?\n}\n/) +
  mp4 + exp +
  ';return { setState:(r,s,i,t)=>{rows=r;splits=s;info=i;tables=t;}, getRows:()=>rows, esc, parseCsv, toCsv, toClipJson, importJson, indexVideo, floorIdx };')();

const env = makeEnv();
let failed = false;
const check = (ok, msg) => { console.log((ok ? 'OK   ' : 'FAIL ') + msg); if (!ok) failed = true; };

const raw = [['a', 'tune', '1.0000', '2.5000', 'active', 'hi, "there"'], ['b', 'test', '', '', 'lights-off', '']];
const csv = raw.map(r => r.map(env.esc).join(',')).join('\n') + '\n';
check(JSON.stringify(env.parseCsv(csv)) === JSON.stringify(raw), 'CSV round trip');

env.setState(
  [{ clip: 'mock_active', split: 'tune', start: 2, end: 6, kind: 'active', notes: ' siren ' },
   { clip: 'mock_trap', split: 'test', start: null, end: null, kind: 'trap-turn-signal', notes: '' }],
  { mock_active: 'tune', mock_trap: 'test' },
  { mock_active: { fps: 15, frames: 120, duration: 8, source: 'mp4-index', vfr: false, videoFile: 'mock_active.mp4' } },
  {}
);
const clipJson = env.toClipJson('mock_active');
const parsed = JSON.parse(clipJson);
check(parsed.clip === 'mock_active' && parsed.video_file === 'mock_active.mp4' && parsed.events[0].start_frame === 30 && parsed.events[0].end_frame === 90,
  'Per-clip mock_active.json matches video name and exact start/end frames (30..90)');
const env2 = makeEnv();
check(env2.importJson(clipJson, 'mock_active') === 1 && env2.getRows()[0].clip === 'mock_active' && env2.getRows()[0].end === 6,
  'Per-clip <clip>.json import round trip');

const asFile = path => { const b = fs.readFileSync(path); return { size: b.length,
  slice: (s, e) => ({ arrayBuffer: async () => b.buffer.slice(b.byteOffset + s, b.byteOffset + Math.min(e, b.length)) }) }; };

(async () => {
  const cases = [[__dirname + '/../mock/mock_active.mp4', 15, 120], [__dirname + '/../mock/mock_trap.mp4', 15, 120]];
  if (process.argv[4]) cases.push([process.argv[2], Number(process.argv[3]), Number(process.argv[4])]);
  for (const [path, fps, frames] of cases) {
    const r = await env.indexVideo(asFile(path));
    check(r && Math.abs(r.fps - fps) < 0.01 && r.count === frames, `${path.split('/').pop()}: ${r && r.fps.toFixed(3)} fps, ${r && r.count} frames (expected ${fps}, ${frames})`);
    if (r) {
      check(r.pts[0] === 0 && r.pts.every((t, i) => i === 0 || t > r.pts[i - 1]), '  frame times start at 0 and strictly increase');
      const k = Math.floor(r.count / 2);
      check(env.floorIdx(r.pts, r.pts[k] + 0.001) === k && env.floorIdx(r.pts, r.pts[k + 1] - 0.001) === k, '  time inside frame k maps back to frame k');
    }
  }
  process.exit(failed ? 1 : 0);
})();
