# Vendored libraries

Copied into the repo so nothing is downloaded from the internet at run time.

| File | What | Version | License |
|---|---|---|---|
| `preact-htm.js` | [Preact](https://preactjs.com) (tiny UI library, with hooks) bundled with [htm](https://github.com/developit/htm) (lets screens be written as HTML-like templates without a build step). From the npm package `htm@3.1.1`, file `preact/standalone.module.js`. | htm 3.1.1 | Apache-2.0 (htm), MIT (Preact) |

To update: `npm pack htm@<version>`, unpack, copy `package/preact/standalone.module.js` here.
