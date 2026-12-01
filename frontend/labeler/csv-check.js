// Dev check for the labeler's CSV helpers. Run: node frontend/labeler/csv-check.js
const fs = require('fs');
const html = fs.readFileSync(__dirname + '/index.html', 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const grab = re => js.match(re)[0];
const { esc, parseCsv } = new Function(
  grab(/const fmt = [^\n]*/) + ';' + grab(/const esc = [^\n]*/) + ';' + grab(/function parseCsv[\s\S]*?\n}\n/) +
  ';return { esc, parseCsv };')();

const rows = [['a', 'tune', '1.000', '2.500', 'active', 'hi, "there"'], ['b', 'test', '', '', 'lights-off', '']];
const csv = rows.map(r => r.map(esc).join(',')).join('\n') + '\n';
const back = parseCsv(csv);
console.log(JSON.stringify(back) === JSON.stringify(rows) ? 'CSV_ROUNDTRIP_OK' : 'FAIL ' + JSON.stringify(back));
