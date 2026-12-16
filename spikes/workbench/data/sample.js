/* 由 data/sample.json 同步生成；供 file:// 静态打开时作为内置合成样例，勿手工分叉。 */
(function (root) {
  root.W01_SAMPLE_DATA = {
    "schemaVersion": "1.0",
    "meta": {
      "title": "W01 四线任务态势快照",
      "source": "synthetic",
      "generatedAt": "2026-12-16T06:50:00Z",
      "timezone": "Asia/Shanghai",
      "note": "全部任务、测试、日志与资源数值均为合成样例；不含真实账号、路径、日志或桌面数据。"
    },
    "tasks": [
      {
        "id": "A-E-01",
        "line": "E",
        "title": "E 侧回声一致性回归",
        "status": "failed",
        "updatedAt": "2026-12-16T06:42:00Z",
        "summary": "情感回声中段在断句切换时出现标签漂移，已关联到失败测试与解析日志。",
        "tags": [
          "回声",
          "回归",
          "P1"
        ],
        "tests": [
          {
            "id": "T-AE-01",
            "name": "基线样本重放",
            "status": "passed",
            "durationMs": 412,
            "summary": "12 组合成样本全部匹配。"
          },
          {
            "id": "T-AE-02",
            "name": "断句切换一致性",
            "status": "failed",
            "durationMs": 528,
            "summary": "第 7 组在逗号边界输出不一致。"
          },
          {
            "id": "T-AE-03",
            "name": "空输入兜底",
            "status": "passed",
            "durationMs": 87,
            "summary": "空串与空白输入均返回安全默认值。"
          }
        ],
        "failures": [
          {
            "id": "F-AE-01",
            "testId": "T-AE-02",
            "logId": "L-AE-03",
            "location": "src/emotion/echo_parser.ts:142:17",
            "reason": "边界标签为 neutral，基线期望 soft（合成回归样本）。"
          }
        ]
      },
      {
        "id": "A-M-02",
        "line": "M",
        "title": "M 侧记忆摘要回放",
        "status": "running",
        "updatedAt": "2026-12-16T06:45:00Z",
        "summary": "按时间窗回放合成记忆条目，摘要稳定性与去重检查进行中。",
        "tags": [
          "记忆",
          "回放"
        ],
        "tests": [
          {
            "id": "T-AM-01",
            "name": "时间窗切片校验",
            "status": "passed",
            "durationMs": 156,
            "summary": "合成条目按 5 分钟窗口完整切片。"
          },
          {
            "id": "T-AM-02",
            "name": "摘要去重回放",
            "status": "running",
            "durationMs": 0,
            "summary": "正在比对第 3/5 个时间窗。"
          }
        ],
        "failures": []
      },
      {
        "id": "A-P-03",
        "line": "P",
        "title": "P 侧感知降级校验",
        "status": "passed",
        "updatedAt": "2026-12-16T06:38:00Z",
        "summary": "权限拒绝时返回安全空结果，合成屏幕输入用例全部通过。",
        "tags": [
          "感知",
          "降级"
        ],
        "tests": [
          {
            "id": "T-AP-01",
            "name": "权限拒绝空结果",
            "status": "passed",
            "durationMs": 64,
            "summary": "拒绝读取时返回空帧标记，不保留缓存。"
          },
          {
            "id": "T-AP-02",
            "name": "合成窗口降级",
            "status": "passed",
            "durationMs": 119,
            "summary": "3 组合成窗口内容均按降级策略返回。"
          }
        ],
        "failures": []
      },
      {
        "id": "A-04",
        "line": "A",
        "title": "A 线对话回归门禁核对",
        "status": "blocked",
        "updatedAt": "2026-12-16T06:36:00Z",
        "summary": "等待上游合成基线更新，门禁状态保持阻塞；工作台只读展示，不改变任何判断。",
        "tags": [
          "门禁",
          "基线"
        ],
        "tests": [
          {
            "id": "T-A04-01",
            "name": "对话短回放",
            "status": "passed",
            "durationMs": 203,
            "summary": "8 轮合成对话回放一致。"
          },
          {
            "id": "T-A04-02",
            "name": "基线差异确认",
            "status": "skipped",
            "durationMs": 0,
            "summary": "等待更新后的合成基线，跳过本次比对。"
          }
        ],
        "failures": []
      },
      {
        "id": "A-B-05",
        "line": "B",
        "title": "B 侧兼容性巡检",
        "status": "queued",
        "updatedAt": "2026-12-16T06:33:00Z",
        "summary": "兼容性巡检已排队，尚未生成测试结果。",
        "tags": [
          "兼容",
          "巡检"
        ],
        "tests": [],
        "failures": []
      },
      {
        "id": "R-06",
        "line": "R",
        "title": "AVATAR-STUDIO 动作重定向回归",
        "status": "failed",
        "updatedAt": "2026-12-16T06:46:00Z",
        "summary": "合成骨架重定向在肩部轴向出现偏差，已关联求解日志。",
        "tags": [
          "动作",
          "重定向"
        ],
        "tests": [
          {
            "id": "T-R06-01",
            "name": "静止姿态保持",
            "status": "passed",
            "durationMs": 132,
            "summary": "静止姿态误差在阈值内。"
          },
          {
            "id": "T-R06-02",
            "name": "肩部轴向重定向",
            "status": "failed",
            "durationMs": 476,
            "summary": "第 4 组合成骨架肩部轴向偏差 7.5°。"
          }
        ],
        "failures": [
          {
            "id": "F-R06-01",
            "testId": "T-R06-02",
            "logId": "L-R06-02",
            "location": "src/retarget/solve.ts:88:21",
            "reason": "肩部轴向偏差 7.5°，超过合成阈值 3.0°。"
          }
        ]
      },
      {
        "id": "R-07",
        "line": "R",
        "title": "材质预览缓存命中检查",
        "status": "passed",
        "updatedAt": "2026-12-16T06:31:00Z",
        "summary": "合成材质预览重复请求命中离线缓存，未产生额外构建。",
        "tags": [
          "材质",
          "缓存"
        ],
        "tests": [
          {
            "id": "T-R07-01",
            "name": "首次构建写入临时缓存",
            "status": "passed",
            "durationMs": 288,
            "summary": "合成材质包生成成功。"
          },
          {
            "id": "T-R07-02",
            "name": "重复请求命中缓存",
            "status": "passed",
            "durationMs": 41,
            "summary": "第二次请求命中内存缓存，返回结果一致。"
          }
        ],
        "failures": []
      },
      {
        "id": "H-08",
        "line": "H",
        "title": "多视角原画分层对齐检查",
        "status": "running",
        "updatedAt": "2026-12-16T06:48:00Z",
        "summary": "对合成多视角分层资产做标签一致性检查，第二轮对齐进行中。",
        "tags": [
          "原画",
          "分层"
        ],
        "tests": [
          {
            "id": "T-H08-01",
            "name": "分层命名一致性",
            "status": "passed",
            "durationMs": 95,
            "summary": "合成图层命名符合约定。"
          },
          {
            "id": "T-H08-02",
            "name": "视角边界对齐",
            "status": "running",
            "durationMs": 0,
            "summary": "正在比对第 2/3 个视角。"
          }
        ],
        "failures": []
      },
      {
        "id": "iOS-09",
        "line": "iOS",
        "title": "窄屏任务详情回归",
        "status": "queued",
        "updatedAt": "2026-12-16T06:32:00Z",
        "summary": "等待模拟器离线快照就绪，尚未开始测试。",
        "tags": [
          "窄屏",
          "详情"
        ],
        "tests": [],
        "failures": []
      }
    ],
    "logs": [
      {
        "id": "L-R07-01",
        "taskId": "R-07",
        "testId": "T-R07-01",
        "at": "2026-12-16T06:30:10Z",
        "level": "info",
        "message": "材质预览合成构建开始，缓存键=materials/sample-A。",
        "location": "tests/material/cache.spec.ts:12:5"
      },
      {
        "id": "L-R07-02",
        "taskId": "R-07",
        "testId": "T-R07-02",
        "at": "2026-12-16T06:31:00Z",
        "level": "info",
        "message": "缓存命中率=100%（合成样例，2/2）。",
        "location": "tests/material/cache.spec.ts:44:3"
      },
      {
        "id": "L-IOS-01",
        "taskId": "iOS-09",
        "testId": null,
        "at": "2026-12-16T06:32:00Z",
        "level": "info",
        "message": "任务已排队：等待合成窄屏快照就绪。",
        "location": null
      },
      {
        "id": "L-AB-01",
        "taskId": "A-B-05",
        "testId": null,
        "at": "2026-12-16T06:33:00Z",
        "level": "info",
        "message": "任务已入队，等待离线执行器空位。",
        "location": null
      },
      {
        "id": "L-A04-01",
        "taskId": "A-04",
        "testId": "T-A04-02",
        "at": "2026-12-16T06:35:20Z",
        "level": "warn",
        "message": "合成基线版本落后，跳过差异确认。",
        "location": "tests/dialogue/gate.spec.ts:73:5"
      },
      {
        "id": "L-A04-02",
        "taskId": "A-04",
        "testId": null,
        "at": "2026-12-16T06:36:00Z",
        "level": "info",
        "message": "任务标记为阻塞；需上游基线就绪后重新排队。",
        "location": null
      },
      {
        "id": "L-AP-01",
        "taskId": "A-P-03",
        "testId": "T-AP-01",
        "at": "2026-12-16T06:37:10Z",
        "level": "info",
        "message": "开始权限拒绝分支校验（合成输入）。",
        "location": "tests/perception/fallback.spec.ts:14:5"
      },
      {
        "id": "L-AP-02",
        "taskId": "A-P-03",
        "testId": "T-AP-02",
        "at": "2026-12-16T06:38:00Z",
        "level": "info",
        "message": "降级校验通过：2/2 测试，未触发真实桌面访问。",
        "location": "tests/perception/fallback.spec.ts:48:3"
      },
      {
        "id": "L-AE-01",
        "taskId": "A-E-01",
        "testId": "T-AE-01",
        "at": "2026-12-16T06:40:10Z",
        "level": "info",
        "message": "载入 12 组脱敏回声样本，开始基线重放。",
        "location": "tests/emotion/echo.spec.ts:18:5"
      },
      {
        "id": "L-AE-02",
        "taskId": "A-E-01",
        "testId": null,
        "at": "2026-12-16T06:41:02Z",
        "level": "debug",
        "message": "断句评估开始：模式=标点，样本数=12。",
        "location": null
      },
      {
        "id": "L-AE-03",
        "taskId": "A-E-01",
        "testId": "T-AE-02",
        "at": "2026-12-16T06:41:55Z",
        "level": "error",
        "message": "断言失败：第 7 组边界标签=neutral，期望=soft。",
        "location": "src/emotion/echo_parser.ts:142:17"
      },
      {
        "id": "L-AE-04",
        "taskId": "A-E-01",
        "testId": null,
        "at": "2026-12-16T06:42:00Z",
        "level": "warn",
        "message": "测试进程以非零码退出；已保留内存合成快照。",
        "location": "tests/emotion/echo.spec.ts:64:3"
      },
      {
        "id": "L-AM-01",
        "taskId": "A-M-02",
        "testId": "T-AM-01",
        "at": "2026-12-16T06:43:12Z",
        "level": "info",
        "message": "载入 40 条合成记忆摘要，时间窗=5 分钟。",
        "location": "tests/memory/replay.spec.ts:22:7"
      },
      {
        "id": "L-AM-02",
        "taskId": "A-M-02",
        "testId": "T-AM-02",
        "at": "2026-12-16T06:44:40Z",
        "level": "info",
        "message": "摘要去重回放进行中：已完成 2/5 窗口。",
        "location": "tests/memory/replay.spec.ts:57:9"
      },
      {
        "id": "L-R06-01",
        "taskId": "R-06",
        "testId": "T-R06-01",
        "at": "2026-12-16T06:45:10Z",
        "level": "info",
        "message": "开始动作重定向回归：4 组合成骨架。",
        "location": "tests/retarget/action.spec.ts:19:5"
      },
      {
        "id": "L-R06-02",
        "taskId": "R-06",
        "testId": "T-R06-02",
        "at": "2026-12-16T06:45:48Z",
        "level": "error",
        "message": "求解偏差超限：骨架=S-04，关节=肩部，偏差=7.5°。",
        "location": "src/retarget/solve.ts:88:21"
      },
      {
        "id": "L-R06-03",
        "taskId": "R-06",
        "testId": null,
        "at": "2026-12-16T06:46:00Z",
        "level": "warn",
        "message": "任务结束：1 通过，1 失败；保留合成输入摘要。",
        "location": "tests/retarget/action.spec.ts:70:3"
      },
      {
        "id": "L-H08-01",
        "taskId": "H-08",
        "testId": "T-H08-01",
        "at": "2026-12-16T06:47:20Z",
        "level": "info",
        "message": "载入 3 组合成多视角分层清单。",
        "location": "tests/character/layers.spec.ts:16:5"
      },
      {
        "id": "L-H08-02",
        "taskId": "H-08",
        "testId": "T-H08-02",
        "at": "2026-12-16T06:48:00Z",
        "level": "info",
        "message": "视角边界对齐进行中：已完成 1/3。",
        "location": "tests/character/layers.spec.ts:52:7"
      }
    ],
    "resources": {
      "samples": [
        {
          "at": "2026-12-16T05:55:00Z",
          "cpuPct": 38.4,
          "memoryMB": 1482
        },
        {
          "at": "2026-12-16T06:00:00Z",
          "cpuPct": 42.1,
          "memoryMB": 1518
        },
        {
          "at": "2026-12-16T06:05:00Z",
          "cpuPct": 55.6,
          "memoryMB": 1632
        },
        {
          "at": "2026-12-16T06:10:00Z",
          "cpuPct": 48.9,
          "memoryMB": 1590
        },
        {
          "at": "2026-12-16T06:15:00Z",
          "cpuPct": 51.2,
          "memoryMB": 1705
        },
        {
          "at": "2026-12-16T06:20:00Z",
          "cpuPct": 63.8,
          "memoryMB": 1880
        },
        {
          "at": "2026-12-16T06:25:00Z",
          "cpuPct": 71.4,
          "memoryMB": 2034
        },
        {
          "at": "2026-12-16T06:30:00Z",
          "cpuPct": 68.2,
          "memoryMB": 2210
        },
        {
          "at": "2026-12-16T06:35:00Z",
          "cpuPct": 76.5,
          "memoryMB": 2130
        },
        {
          "at": "2026-12-16T06:40:00Z",
          "cpuPct": 82.3,
          "memoryMB": 2320
        },
        {
          "at": "2026-12-16T06:45:00Z",
          "cpuPct": 61.3,
          "memoryMB": 2188
        },
        {
          "at": "2026-12-16T06:50:00Z",
          "cpuPct": 46.2,
          "memoryMB": 1968
        }
      ]
    }
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
