import { test } from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';

// Each sentence must slice back out of the text exactly: its position is all
// that is sent, and the teacher's page marks the paper with it.
const built = await build({
  stdin: {
    contents: `export { sentencesOf } from './Account.jsx';`,
    resolveDir: new URL('..', import.meta.url).pathname,
    loader: 'jsx',
  },
  bundle: true, platform: 'node', format: 'esm', write: false, jsx: 'automatic', logLevel: 'silent',
  loader: { '.css': 'empty' },
  // react-dom/server is CommonJS and reads node's own modules; a data: URL has no file to resolve them from.
  banner: { js: "import { createRequire as __createRequire } from 'node:module'; const require = __createRequire(process.cwd() + '/');" },
});
globalThis.window = { BB_API_BASE: '' };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const { sentencesOf } = await import('data:text/javascript;base64,' + Buffer.from(built.outputFiles[0].contents).toString('base64'));

test('sentences keep their exact place, across lines, quotes and emoji', () => {
  const text = '  A title \n\nShe says \u201clook!\u201d and waits. 😀 He goes.\nLast line';
  const found = sentencesOf(text);
  for (const s of found) assert.equal(text.slice(s.start, s.end), s.text);
  assert.equal(found[0].text, 'A title');
  assert.equal(found.at(-1).text, 'Last line');
  assert.ok(found.length >= 4);
  assert.deepEqual(sentencesOf(' \n '), []);
});
