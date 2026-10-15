// Uses only the existing pinned ui-build dependencies. No API or database access.
import {build} from 'esbuild';
import {cpSync,mkdirSync,writeFileSync,readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname,resolve,join} from 'node:path';
import {fileURLToPath} from 'node:url';
const here=dirname(fileURLToPath(import.meta.url));
const out=resolve(here,'../prototype');
mkdirSync(join(out,'assets'),{recursive:true});
await build({entryPoints:[join(here,'src/demo/app.jsx')],outfile:join(out,'assets/demo.js'),bundle:true,minify:true,
  format:'iife',target:['es2020'],jsx:'automatic',legalComments:'none',define:{'process.env.NODE_ENV':'"production"'}});
for(const file of ['index.html','favicon.svg'])cpSync(join(here,'src/demo',file),join(out,file));
cpSync(join(here,'node_modules/elkjs/lib/elk-worker.min.js'),join(out,'assets/elk-worker.min.js'));
for(const file of ['graph.LICENSE','elk-worker.LICENSE'])cpSync(resolve(here,'../src/odiapi/ui/static/vendor',file),join(out,'assets',file));
const manifest={};
for(const file of ['index.html','favicon.svg','assets/demo.js','assets/demo.css','assets/elk-worker.min.js','assets/graph.LICENSE','assets/elk-worker.LICENSE']){
  const bytes=readFileSync(join(out,file));manifest[file]={bytes:bytes.length,sha256:createHash('sha256').update(bytes).digest('hex')};
}
writeFileSync(join(out,'MANIFEST.json'),JSON.stringify({purpose:'Synthetic UI design preview; no backend connection',files:manifest},null,2)+'\n');
console.log('Demo built with local dependencies:',JSON.stringify(manifest));
