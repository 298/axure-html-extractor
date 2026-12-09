// Read trusted Axure-generated data only. node:vm is NOT a security boundary.
// No npm packages; bounded evaluation inside a short-lived child process.
'use strict';
const fs = require('fs');
const vm = require('vm');
const file = process.argv[2];
let captured;
const box = Object.create(null);
box.$axure = Object.freeze({
  loadCurrentPage: x => { captured = typeof x === 'function' ? x() : x; },
  loadDocument: x => { captured = typeof x === 'function' ? x() : x; }
});
try {
  const code = fs.readFileSync(file, 'utf8');
  if (Buffer.byteLength(code) > 32 * 1024 * 1024) throw Error('model_too_large');
  vm.runInNewContext(code, box, {
    timeout: 4000, contextCodeGeneration: {strings: false, wasm: false}, filename: file
  });
  if (!captured || typeof captured !== 'object') throw Error('model_not_captured');
  const result = JSON.stringify(captured); // preserves repeated references; fails on cycles
  if (Buffer.byteLength(result) > 64 * 1024 * 1024) throw Error('model_output_too_large');
  process.stdout.write(result);
} catch (e) {
  process.stderr.write('model_read_failed: ' + String(e.message).slice(0, 200) + '\n');
  process.exitCode = 2;
}
