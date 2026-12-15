import {build} from 'esbuild';
import {cp,mkdir} from 'node:fs/promises';
await mkdir('dist',{recursive:true});
await build({conditions:['production'],entryPoints:['canvas.jsx'],bundle:true,outdir:'dist',format:'esm',splitting:true,
  minify:true,define:{'process.env.NODE_ENV':'"production"'},loader:{'.woff2':'file','.woff':'file'}});
await cp('node_modules/@excalidraw/excalidraw/dist/prod/fonts','dist/fonts',{recursive:true});
await cp('index.html','dist/index.html');
