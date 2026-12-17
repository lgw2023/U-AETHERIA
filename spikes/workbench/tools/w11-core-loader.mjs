/*
 * Node 侧加载 W11 共享核心（复用已有 WorkbenchCore 纯函数）。
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
let cached = null;

export function loadW11Core() {
  if (cached) return cached;
  const workbenchSource = fs.readFileSync(path.join(WORKBENCH_ROOT, 'assets', 'workbench-core.js'), 'utf8');
  const w11Source = fs.readFileSync(path.join(WORKBENCH_ROOT, 'assets', 'w11-core.js'), 'utf8');
  const context = vm.createContext({ TextEncoder, console });
  vm.runInContext(workbenchSource, context, { filename: 'workbench-core.js' });
  if (!context.WorkbenchCore) throw new Error('无法加载工作台核心');
  vm.runInContext(w11Source, context, { filename: 'w11-core.js' });
  if (!context.W11Core) throw new Error('无法加载 W11 共享核心');
  cached = { core: context.WorkbenchCore, w11: context.W11Core, root: WORKBENCH_ROOT };
  return cached;
}

export const W11_WORKBENCH_ROOT = WORKBENCH_ROOT;
