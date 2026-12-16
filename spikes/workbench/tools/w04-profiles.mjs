/*
 * W04 允许采集目标与静态白名单测试映射。
 * 隐私策略：仅本文件中的受控目标可被采集；原始测试名、错误、路径、输出、环境变量一律不进入回执。
 */

export const W04_LIMITS = Object.freeze({
  MAX_TESTS: 120,
  MAX_SAMPLES: 96,
  MIN_INTERVAL_MS: 50,
  MAX_INTERVAL_MS: 1000,
  DEFAULT_INTERVAL_MS: 100,
  MIN_TIMEOUT_MS: 100,
  MAX_TIMEOUT_MS: 60000,
  DEFAULT_TIMEOUT_MS: 8000,
  MAX_TASK_TESTS: 30
});

export const W04_EXIT_CODES = Object.freeze({
  OK: 0,
  USAGE_OR_OUTPUT: 1,
  TEST_FAILED: 2,
  TIMEOUT: 3,
  COLLECTION_ERROR: 4,
  CANCELED_SIGINT: 130,
  CANCELED_SIGTERM: 143
});

const UNIT_TEST_NAMES = [
  '样例：内置 JS 样例与 sample.json 完全一致',
  '样例：校验通过并正确归一化 E/M/P/B 到 A 线',
  '样例：脱敏回执样例与注入测试样例均可通过结构校验',
  '空数据集可校验，统计与资源摘要返回空态',
  '校验：拒绝错误版本、未知字段与原型污染形态字段',
  '校验：拒绝重复 ID、越界线别/状态、超长文本与数组上限',
  '校验：坏时间、坏时区与非法数值被友好拒绝',
  '校验：失败定位引用完整性',
  '文本导入：BOM、坏 JSON、超大文本与文件基础检查',
  '筛选：按线、状态、关键词组合，E/M/P/B 归入 A',
  '筛选：非法筛选值回退到全部，重置恢复默认',
  '详情一致性：筛选后保留可见任务，隐藏当前任务时回落到首个可见任务',
  '日志范围：当前任务与筛选范围均与筛选/选中任务保持一致',
  '失败定位：从 failure 精确解析到失败测试与日志',
  '资源摘要与可读格式化（含单位）',
  '线别归一化辅助函数',
  '独立格式：JSON Schema 标明版本、字段约束与别名归一化',
  '静态审计：无任意 HTML/动态代码/持久化/网络 API',
  '静态审计：CSP、本地脚本、无内联事件/外部链接',
  '静态审计：CSS 与数据文件不引入远端资源或外部链接',
  'W02 时间工具：跨时区按绝对时刻比较，相对时间带方向与单位',
  'W02 峰值识别：按时间顺序取最大值，并列保留最早，空数据返回 null',
  'W02 样例：诊断场景峰值分离且失败日志在峰值附近',
  'W02 失败前后资源：窗口样本、时间差与无样本时最近样本',
  'W02 联合日志：范围、级别、文本、全时段与清除条件语义',
  'W02 时间边界夹具：乱序排序、不等间距、同刻、跨时区与窗口边界',
  'W02 日志范围与失败反查辅助：global 不受筛选影响，failure 可按日志反查',
  'W03 样例与运行组：3 份合成运行可直接导入且内置同步',
  'W03 默认对比：分类、对齐、失败日志与计数',
  'W03 异常规则：阈值恰好命中、可调规则与零基线',
  'W03 耗时与采样边界：阈值精确命中、零基线耗时、采样条件不一致与空样本',
  'W03 对齐边界：同名任务、跨任务重复测试 ID、恢复/跳过/无交集',
  'W03 筛查定位与规则筛选：类别、线别、关键词与重置语义',
  'W03 多份导入：批量校验、重复、上限、原子拒绝与指纹同步',
  'W03 数值稳健：小数恰好命中、均值累积误差与明显低于阈值',
  'W03 零阈值与正增长：持平/下降永不触发，正增长才命中并保留保护'
];

function unitTestId(index) {
  return 'T-W04-UNIT-' + String(index + 1).padStart(3, '0');
}

function buildUnitTasks() {
  const numerals = ['一', '二', '三'];
  const tasks = [];
  for (let group = 0; group < 3; group += 1) {
    const start = group * 12;
    const end = start + 12;
    const taskId = 'W-UNIT-0' + (group + 1);
    const tests = [];
    for (let index = start; index < end; index += 1) {
      tests.push({
        testId: unitTestId(index),
        name: UNIT_TEST_NAMES[index],
        taskId
      });
    }
    tasks.push({
      taskId,
      title: 'W 工作台自检 · 单元测试（' + numerals[group] + '）',
      summary: 'W04 本地实测：W 工具单元测试第 ' + (start + 1) + '–' + end + ' 项（白名单映射），非 A/R/H/iOS 真实运行。',
      tags: ['W自检', '单元测试', '脱敏实测'],
      tests
    });
  }
  return tasks;
}

export const W04_PROFILES = Object.freeze({
  'w-unit': {
    id: 'w-unit',
    target: 'W-UNIT',
    file: 'tests/unit.test.mjs',
    source: 'redacted-local',
    title: 'W04 本机实测 · W 工作台单元测试',
    mapping: 'name',
    tasks: buildUnitTasks(),
    note(intervalMs) {
      return 'W04 本机实测（W-UNIT）；W 线工作台自检，非 A/R/H/iOS 真实运行；仅采集目标 Node 测试进程自身结果与 CPU/RSS；CPU%=占本机逻辑核容量，RSS=MB（十进制，1 MB=1,000,000 字节）；采样 ' + intervalMs + 'ms，短任务不补点；详见 README。';
    }
  },
  'w-fixture': {
    id: 'w-fixture',
    target: 'W-FIXTURE',
    file: 'tests/fixtures/w04/privacy-fixture-tests.mjs',
    source: 'synthetic',
    title: 'W04 受控合成夹具 · 脱敏与失败路径',
    mapping: 'ordinal',
    tasks: [
      {
        taskId: 'W-FIXTURE',
        title: 'W 采集夹具（受控合成）',
        summary: 'W04 白名单脱敏、失败定位与跳过路径自检，含虚构隐私哨兵。',
        tags: ['W自检', '合成夹具', '脱敏'],
        tests: [
          { testId: 'T-W04-FIX-001', name: '合成通过用例', taskId: 'W-FIXTURE' },
          { testId: 'T-W04-FIX-002', name: '合成失败用例', taskId: 'W-FIXTURE' },
          { testId: 'T-W04-FIX-003', name: '合成跳过用例', taskId: 'W-FIXTURE' }
        ]
      }
    ],
    note() {
      return 'W04 受控合成夹具实测（非真实项目运行）；用于验证白名单脱敏、失败定位、跳过与隐私哨兵丢弃；原始名称/错误/路径/输出不进入回执；详见 README。';
    }
  },
  'w-slow': {
    id: 'w-slow',
    target: 'W-SLOW',
    file: 'tests/fixtures/w04/slow-fixture-tests.mjs',
    source: 'synthetic',
    title: 'W04 受控合成夹具 · 超时与清理',
    mapping: 'ordinal',
    tasks: [
      {
        taskId: 'W-SLOW',
        title: 'W 采集超时夹具（受控合成）',
        summary: 'W04 超时/取消与临时产物清理自检，不用于正常回执。',
        tags: ['W自检', '合成夹具', '超时'],
        tests: [
          { testId: 'T-W04-SLOW-001', name: '受控延迟用例', taskId: 'W-SLOW' }
        ]
      }
    ],
    note() {
      return 'W04 受控合成超时夹具（非真实项目运行）；仅用于验证超时/取消与临时产物清理；不产出有效回执；详见 README。';
    }
  },
  'w-partial': {
    id: 'w-partial',
    target: 'W-PARTIAL',
    file: 'tests/fixtures/w04/incomplete-fixture-tests.mjs',
    source: 'synthetic',
    title: 'W04 受控合成夹具 · 不完整测试集',
    mapping: 'ordinal',
    tasks: [
      {
        taskId: 'W-PARTIAL',
        title: 'W 采集残缺夹具（受控合成）',
        summary: 'W04 预期测试集合不完整时拒绝产出回执的自检夹具，不用于正常回执。',
        tags: ['W自检', '合成夹具', '完整性'],
        tests: [
          { testId: 'T-W04-PARTIAL-001', name: '合成完整性用例一', taskId: 'W-PARTIAL' },
          { testId: 'T-W04-PARTIAL-002', name: '合成完整性用例二', taskId: 'W-PARTIAL' },
          { testId: 'T-W04-PARTIAL-003', name: '合成完整性用例三', taskId: 'W-PARTIAL' }
        ]
      }
    ],
    note() {
      return 'W04 受控合成残缺夹具（非真实项目运行）；用于验证预期测试集合缺失时不产出假成功回执；详见 README。';
    }
  }
});

export function getProfile(id) {
  if (typeof id !== 'string' || !Object.prototype.hasOwnProperty.call(W04_PROFILES, id)) return null;
  return W04_PROFILES[id];
}

export function flattenProfileTests(profile) {
  const all = [];
  profile.tasks.forEach((task) => {
    task.tests.forEach((test) => {
      all.push({
        taskId: task.taskId,
        taskTitle: task.title,
        taskSummary: task.summary,
        tags: task.tags,
        testId: test.testId,
        name: test.name
      });
    });
  });
  return all;
}

export function mapProfileTest(profile, rawName, ordinal) {
  const all = flattenProfileTests(profile);
  if (profile.mapping === 'ordinal') {
    if (!Number.isInteger(ordinal) || ordinal < 1 || ordinal > all.length) return null;
    return all[ordinal - 1];
  }
  if (profile.mapping === 'name' && typeof rawName === 'string') {
    for (const entry of all) {
      if (entry.name === rawName) return entry;
    }
  }
  return null;
}

export function profileNote(profile, intervalMs) {
  const note = typeof profile.note === 'function' ? profile.note(intervalMs) : '';
  return note.length > 240 ? note.slice(0, 239) + '…' : note;
}
