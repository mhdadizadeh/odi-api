// Additive build: preserves the previous interface and the independently hosted synthetic prototype.
import {build} from 'esbuild';
import {readFileSync,writeFileSync,mkdirSync,cpSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {dirname,resolve,join} from 'node:path';
import {createHash} from 'node:crypto';
const here=dirname(fileURLToPath(import.meta.url));
const root=resolve(here,'../src/odiapi/ui/static');
const vendor=join(root,'vendor');
mkdirSync(join(root,'workspace'),{recursive:true});
mkdirSync(join(root,'workspace/tour'),{recursive:true});
await build({entryPoints:[join(here,'src/workspace/app.jsx')],outfile:join(vendor,'workspace.js'),bundle:true,
  minify:true,format:'iife',target:['es2020'],jsx:'automatic',legalComments:'none',
  define:{'process.env.NODE_ENV':'"production"'}});
await build({entryPoints:[join(here,'src/workspace/tour-entry.js')],outfile:join(vendor,'product-tour.js'),bundle:true,
  minify:true,format:'iife',target:['es2020'],jsx:'automatic',legalComments:'none',
  define:{'process.env.NODE_ENV':'"production"','__ODI_WORKER_URL__':'"/vendor/elk-worker.min.js"'}});
cpSync(join(here,'src/workspace/index.html'),join(root,'workspace/index.html'));
const tourHtml=readFileSync(join(here,'src/demo/index.html'),'utf8')
  .replace('./assets/demo.css','/vendor/product-tour.css').replace('./assets/demo.js','/vendor/product-tour.js')
  .replace('./favicon.svg','/workspace/favicon.svg').replace('odiapi — Product preview','odiapi — Product training');
writeFileSync(join(root,'workspace/tour/index.html'),tourHtml);
cpSync(join(here,'src/demo/favicon.svg'),join(root,'workspace/favicon.svg'));
writeFileSync(join(vendor,'workspace.LICENSE'),
  'workspace.js and workspace.css reuse the same pinned third-party packages listed below.\n\n'+
  readFileSync(join(vendor,'graph.LICENSE'),'utf8').trimEnd()+'\n');
cpSync(join(vendor,'workspace.LICENSE'),join(vendor,'product-tour.LICENSE'));
const manifest=JSON.parse(readFileSync(join(vendor,'VENDOR.json'),'utf8'));
for(const file of ['workspace.js','workspace.css','product-tour.js','product-tour.css']) manifest[file]={...manifest['graph.js'],
  purpose:file.startsWith('product-tour')?'Synthetic training with account progress (ADR 0033)':'Authenticated workspace (ADR 0031, 0032)',
  license:'See '+(file.startsWith('product-tour')?'product-tour':'workspace')+'.LICENSE and elk-worker.LICENSE',
  sha256:createHash('sha256').update(readFileSync(join(vendor,file))).digest('hex')};
writeFileSync(join(vendor,'VENDOR.json'),JSON.stringify(manifest,null,1)+'\n');
console.log('Built authenticated workspace with existing pinned dependencies.');
