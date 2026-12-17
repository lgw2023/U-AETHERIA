/*
 * W13 自有子进程树追踪钩子：
 * - 仅在同一 Node 进程内、由 W12 任务上下文通过 AsyncLocalStorage 激活；
 * - W07/W11 spawn 后调用 registerW13ChildProcess，仅把本次任务直接派生的子进程根登记到该任务采样器；
 * - 独立 CLI/测试无 W13 上下文时完全无副作用；不接受客户端传入 PID/命令/路径。
 */
import { AsyncLocalStorage } from 'node:async_hooks';

const storage = new AsyncLocalStorage();
// 由 W13 core/服务进程安装的进程内钩子；独立 W07/W09/W11 CLI 不加载本模块，保持零额外启动开销。
const GLOBAL_HOOK_KEY = '__uAetheriaW13RegisterChildProcess';

export function runWithW13TaskContext(context, fn) {
  if (!context || typeof fn !== 'function') return fn();
  return storage.run(context, fn);
}

export function currentW13TaskContext() {
  return storage.getStore() || null;
}

export function registerW13ChildProcess(child, role = 'child') {
  if (!child || typeof child !== 'object') return false;
  const ctx = storage.getStore();
  if (!ctx || !ctx.owner || typeof ctx.owner.registerRootChild !== 'function' || typeof ctx.taskId !== 'string') return false;
  try { return ctx.owner.registerRootChild(ctx.taskId, child, role) === true; } catch (error) { return false; }
}

if (typeof globalThis === 'object' && globalThis) {
  try {
    Object.defineProperty(globalThis, GLOBAL_HOOK_KEY, {
      value: registerW13ChildProcess, configurable: true, enumerable: false, writable: false
    });
  } catch (error) { /* 钩子安装失败不影响主流程；W12 下仅 W13 监控缺根 */ }
}
