const el = id => document.getElementById(id);
const status = el('status');
const canvas = el('viewport');
const ctx = canvas.getContext('2d');
const labels = {
  head:'头部', gaze:'注视', blink:'眨眼', breath:'呼吸', physics:'物理响应',
  lip_sync:'口型', action:'动作', expression:'表情', embodied:'具身运动',
};
const viewLabels = {neutral:'中性重建', reference:'原画', diff:'像素差分'};
let revision = 0;
let paintTicket = 0;
let model;
let selection;
let mode = 'neutral';
const url = (key, name) => '/package/' + key + '/' + name;

async function request(path, options) {
  const res = await fetch(path, options);
  const body = await res.json();
  if (!res.ok) throw Error(body.error || '读取失败');
  return body;
}

function option(value, name) {
  return new Option(name, value);
}

function message(text) {
  status.textContent = text;
}

function metric(container, label, value) {
  const item = document.createElement('div');
  item.className = 'metric';
  const title = document.createElement('dt');
  const result = document.createElement('dd');
  title.textContent = label;
  result.textContent = value;
  item.append(title, result);
  container.append(item);
}

function listItem(container, label, ok) {
  const entry = document.createElement('li');
  if (ok !== undefined) entry.dataset.ok = ok;
  entry.textContent = label;
  container.append(entry);
}

function selectPart(part) {
  selection = part;
  el('editor').href = '/editor?' + new URLSearchParams({model:model.key,part:part.id});
  for (const button of el('tree').querySelectorAll('button')) {
    button.setAttribute('aria-pressed', button.dataset.id === part.id);
  }
  const panel = el('part');
  panel.replaceChildren();
  metric(panel, '语义 / 侧别', part.semantic + ' / ' + part.side);
  metric(panel, '枢轴', part.pivot_point.join(', '));
  metric(panel, '候选枢轴', part.pivot_candidate.point.join(', '));
  metric(panel, '半开裁框', part.bounds.join(', '));
  metric(panel, '绑定状态', part.status);
  metric(panel, '所有权像素', part.occupied_pixels);
  paint().catch(error => message(error.message));
}

function populateTree() {
  const tree = el('tree');
  tree.replaceChildren();
  const joints = model.recipe.joints;
  function branch(parent) {
    const list = document.createElement('ul');
    for (const joint of model.geometry.joint_order.filter(id => joints[id].parent === parent)) {
      const node = document.createElement('li');
      const label = document.createElement('span');
      label.className = 'joint';
      label.textContent = joint + ' · ' + joints[joint].pivot;
      node.append(label, branch(joint));
      list.append(node);
    }
    for (const part of model.geometry.parts.filter(item => item.parent === parent)) {
      const node = document.createElement('li');
      const button = document.createElement('button');
      button.className = 'tree-part';
      button.dataset.id = part.id;
      const z = document.createElement('span');
      z.textContent = 'z' + part.z;
      button.append(document.createTextNode(part.id), z);
      button.addEventListener('click', () => selectPart(part));
      node.append(button);
      list.append(node);
    }
    return list;
  }
  tree.append(branch(null));
}

function fitCanvas() {
  const wrap = el('canvas-wrap');
  const scale = Math.min(wrap.clientWidth / canvas.width, wrap.clientHeight / canvas.height, 3);
  canvas.style.width = Math.max(1, Math.floor(canvas.width * scale)) + 'px';
  canvas.style.height = Math.max(1, Math.floor(canvas.height * scale)) + 'px';
}
new ResizeObserver(fitCanvas).observe(el('canvas-wrap'));

function drawOverlay(part) {
  const [x, y, r, b] = part.bounds;
  const {grid:[columns, rows], vertices} = part.geometry;
  ctx.lineWidth = Math.max(.45, canvas.width / 430);
  ctx.strokeStyle = '#72cfb3';
  ctx.beginPath();
  for (let j = 0; j < rows; j++) {
    ctx.moveTo(...vertices[j * columns]);
    ctx.lineTo(...vertices[j * columns + columns - 1]);
  }
  for (let i = 0; i < columns; i++) {
    ctx.moveTo(...vertices[i]);
    ctx.lineTo(...vertices[(rows - 1) * columns + i]);
  }
  ctx.stroke();
  ctx.strokeStyle = '#ffd081';
  ctx.strokeRect(x, y, r - x, b - y);
  const [px, py] = part.pivot_point;
  const distance = Math.max(3, canvas.width / 105);
  ctx.beginPath();
  ctx.moveTo(px - distance, py);
  ctx.lineTo(px + distance, py);
  ctx.moveTo(px, py - distance);
  ctx.lineTo(px, py + distance);
  ctx.stroke();
}

async function paint() {
  if (!model) return;
  const ticket = ++paintTicket;
  const pose = el('pose').value;
  const asset = pose ? 'poses/' + pose + '.png' : mode + '.png';
  const frame = new Image();
  frame.src = url(model.key, asset);
  await frame.decode();
  if (ticket !== paintTicket) return;
  canvas.width = frame.naturalWidth;
  canvas.height = frame.naturalHeight;
  fitCanvas();
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(frame, 0, 0);
  if (el('overlay').checked && selection && !pose && mode === 'neutral') drawOverlay(selection);
  el('resolution').textContent = canvas.width + ' × ' + canvas.height + ' px';
  el('mode-label').textContent = pose || viewLabels[mode];
  for (const button of document.querySelectorAll('[data-mode]')) {
    button.setAttribute('aria-pressed', !pose && button.dataset.mode === mode);
  }
}

async function loadModel(key) {
  const ticket = ++revision;
  ++paintTicket;
  if (!key) return;
  message('正在读回已核验的资源包…');
  const [recipe, geometry, report] = await Promise.all(
    ['recipe.json', 'geometry.json', 'report.json'].map(name => request(url(key, name)))
  );
  if (ticket !== revision) return;
  model = {key, recipe, geometry, report};
  el("registration").href = "/registration?model=" + encodeURIComponent(key);
  mode = 'neutral';
  const metrics = el('metrics');
  metrics.replaceChildren();
  metric(metrics, '中性 RGBA 差异', report.comparison?.rgba_different ?? '无独立参考');
  metric(metrics, '可见部件', report.visible_parts + ' / ' + report.layers);
  metric(metrics, '自动网格', report.inferred_meshes);
  el('count').textContent = geometry.parts.length + ' 个';
  el('version').textContent = 'v' + recipe.package_version;
  const capabilities = el('capabilities');
  capabilities.replaceChildren();
  for (const [kind, title] of Object.entries(labels)) {
    const verified = report.proven_capabilities.includes(kind);
    listItem(capabilities, title + (verified ? ' · 样例通过' : ' · 未验证'), verified);
  }
  const diagnostics = el('diagnostics');
  diagnostics.replaceChildren();
  for (const warning of [...report.warnings, ...(recipe.notes || [])]) listItem(diagnostics, warning);
  if (!diagnostics.children.length) listItem(diagnostics, '暂无异常');
  const poses = el('pose');
  poses.replaceChildren(option('', '中性'));
  for (const [name, action] of Object.entries(report.actions)) {
    if (action.verified) poses.add(option(name, name));
  }
  poses.disabled = poses.options.length === 1;
  for (const button of document.querySelectorAll('[data-mode]')) {
    button.disabled = button.dataset.mode !== 'neutral' && !report.comparison;
  }
  el('report').href = url(key, 'report.json');
  el('recipe').href = url(key, 'recipe.json');
  populateTree();
  selectPart(geometry.parts.find(part => part.semantic === 'head') || geometry.parts[0]);
  message(recipe.character_id + ' / ' + recipe.body_form_id + ' / ' + recipe.outfit_id);
}

function redraw() {
  paint().catch(error => message(error.message));
}

el('model').addEventListener('change', e => loadModel(e.target.value).catch(error => message(error.message)));
el('pose').addEventListener('change', redraw);
el('overlay').addEventListener('change', redraw);
el('surface').addEventListener('change', e => el('stage').classList.toggle('light', e.target.value === 'light'));
el('stop').addEventListener('click', () => {
  el('pose').value = '';
  mode = 'neutral';
  redraw();
});
for (const button of document.querySelectorAll('[data-mode]')) {
  button.addEventListener('click', () => {
    mode = button.dataset.mode;
    el('pose').value = '';
    redraw();
  });
}
el('upload').addEventListener('change', async e => {
  const [zip] = e.target.files;
  if (!zip) return;
  const ticket = ++revision;
  ++paintTicket;
  message('正在编译 ' + zip.name + '…');
  try {
    const {key, name} = await request('/import', {method:'POST', headers:{'Content-Type':'application/zip'}, body:zip});
    if (!Array.from(el('model').options).some(item => item.value === key)) el('model').add(option(key, name));
    if (ticket !== revision) return;
    el('model').value = key;
    await loadModel(key);
  } catch (error) {
    if (ticket === revision) message(error.message);
  } finally {
    e.target.value = '';
  }
});
const catalog = await request('/catalog');
for (const [key, name] of Object.entries(catalog)) el('model').add(option(key, name));
await loadModel(el('model').value);
