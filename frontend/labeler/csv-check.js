// Dev checks for the labeler. Run: node frontend/labeler/csv-check.js [extra.mp4 expectedFps expectedFrames]
// 1) CSV escaping/parsing round trip. 2) The MP4 frame index returns the real fps and frame count.
const fs = require('fs');
const html = fs.readFileSync(__dirname + '/index.html', 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const grab = re => js.match(re)[0];
const mp4 = js.split('/* mp4-start */')[1].split('/* mp4-end */')[0];
const { esc, parseCsv, indexVideo, floorIdx } = new Function(
  grab(/const esc = [^\n]*/) + ';' + grab(/function parseCsv[\s\S]*?\n}\n/) + ';' + mp4 + ';' +
  grab(/function floorIdx[\s\S]*?\n}\n/) + ';return { esc, parseCsv, indexVideo, floorIdx };')();

let failed = false;
const check = (ok, msg) => { console.log((ok ? 'OK   ' : 'FAIL ') + msg); if (!ok) failed = true; };

const rows = [['a', 'tune', '1.000', '2.500', 'active', 'hi, "there"'], ['b', 'test', '', '', 'lights-off', '']];
const csv = rows.map(r => r.map(esc).join(',')).join('\n') + '\n';
check(JSON.stringify(parseCsv(csv)) === JSON.stringify(rows), 'CSV round trip');

const asFile = path => { const b = fs.readFileSync(path); return { size: b.length,
  slice: (s, e) => ({ arrayBuffer: async () => b.buffer.slice(b.byteOffset + s, b.byteOffset + Math.min(e, b.length)) }) }; };

(async () => {
  const cases = [[__dirname + '/../mock/mock_active.mp4', 15, 120], [__dirname + '/../mock/mock_trap.mp4', 15, 120]];
  if (process.argv[4]) cases.push([process.argv[2], Number(process.argv[3]), Number(process.argv[4])]);
  for (const [path, fps, frames] of cases) {
    const r = await indexVideo(asFile(path));
    check(r && Math.abs(r.fps - fps) < 0.01 && r.count === frames, `${path.split('/').pop()}: ${r && r.fps.toFixed(3)} fps, ${r && r.count} frames (expected ${fps}, ${frames})`);
    if (r) {
      check(r.pts[0] === 0 && r.pts.every((t, i) => i === 0 || t > r.pts[i - 1]), '  frame times start at 0 and strictly increase');
      const k = Math.floor(r.count / 2);
      check(floorIdx(r.pts, r.pts[k] + 0.001) === k && floorIdx(r.pts, r.pts[k + 1] - 0.001) === k, '  time inside frame k maps back to frame k');
    }
  }
  process.exit(failed ? 1 : 0);
})();
