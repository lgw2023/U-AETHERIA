const petEvent = data => window.webkit.messageHandlers.evidence.postMessage(data);
const stage = (name, details={}) => petEvent({kind:'stage', stage:name, ...details});
stage('javascript_ready');
for (const [file, name] of [['pixi.min.js','pixi_ready'], ['live2dcubismcore.min.js','cubism_ready']]) {
  document.addEventListener('load', e => {
    if (e.target instanceof HTMLScriptElement && e.target.src.endsWith('/'+file)) stage(name);
  }, true);
}
