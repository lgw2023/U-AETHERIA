/*
 * W03 内置合成运行组（由 tools/embed-runs.mjs 从 samples/runs/run-*.json 生成）。
 * 全部任务、测试、日志与资源数值均为合成数据；仅用于离线对比体验。
 */
window.W03_COMPARE_RUNS = [
  {
    "file": "samples/runs/run-1.json",
    "dataset": {
      "schemaVersion": "1.0",
      "meta": {
        "title": "合成运行组 · 第 1 次（基线）",
        "source": "synthetic",
        "generatedAt": "2026-12-16T09:00:00Z",
        "timezone": "Asia/Shanghai",
        "note": "W03 合成对比运行组第 1 次（基线）；全部任务、测试、日志与资源均为合成数据。"
      },
      "tasks": [
        {
          "id": "A-E-R1",
          "line": "E",
          "title": "回声一致性回归",
          "status": "passed",
          "updatedAt": "2026-12-16T08:58:00Z",
          "summary": "合成回声一致性与边界回归任务。",
          "tags": [
            "回声",
            "回归"
          ],
          "tests": [
            {
              "id": "T-ECHO-01",
              "name": "基线样本重放",
              "status": "passed",
              "durationMs": 300,
              "summary": "基线样本重放一致（合成）。"
            },
            {
              "id": "T-ECHO-02",
              "name": "断句切换一致性",
              "status": "passed",
              "durationMs": 400,
              "summary": "断句边界一致性检查通过。"
            },
            {
              "id": "T-ECHO-03",
              "name": "空输入兜底",
              "status": "passed",
              "durationMs": 80,
              "summary": "空输入兜底通过。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            },
            {
              "id": "T-LEGACY-01",
              "name": "旧版回声采样",
              "status": "passed",
              "durationMs": 90,
              "summary": "旧版回声采样检查通过。"
            }
          ],
          "failures": []
        },
        {
          "id": "A-M-R2",
          "line": "M",
          "title": "记忆回放重建",
          "status": "failed",
          "updatedAt": "2026-12-16T08:58:00Z",
          "summary": "合成记忆摘要回放与索引压缩任务。",
          "tags": [
            "记忆",
            "回放"
          ],
          "tests": [
            {
              "id": "T-MEM-01",
              "name": "时间窗切片",
              "status": "passed",
              "durationMs": 200,
              "summary": "时间窗切片检查通过。"
            },
            {
              "id": "T-MEM-02",
              "name": "摘要去重回放",
              "status": "failed",
              "durationMs": 600,
              "summary": "摘要去重回放失败。"
            },
            {
              "id": "T-MEM-03",
              "name": "索引压缩校验",
              "status": "failed",
              "durationMs": 300,
              "summary": "索引压缩块边界校验失败。"
            }
          ],
          "failures": [
            {
              "id": "F-MEM-02-R1",
              "testId": "T-MEM-02",
              "logId": "L-MEM-02-R1",
              "location": "src/memory/dedupe.ts:34:7",
              "reason": "摘要去重时间窗键不一致（合成运行 R1）。"
            },
            {
              "id": "F-MEM-03-R1",
              "testId": "T-MEM-03",
              "logId": "L-MEM-03-R1",
              "location": "src/memory/compact.ts:91:5",
              "reason": "索引压缩块边界校验失败（合成运行 R1）。"
            }
          ]
        },
        {
          "id": "R-R3",
          "line": "R",
          "title": "渲染材质缓存",
          "status": "passed",
          "updatedAt": "2026-12-16T08:58:00Z",
          "summary": "合成材质预览缓存预热与冒烟任务。",
          "tags": [
            "材质",
            "缓存"
          ],
          "tests": [
            {
              "id": "T-MAT-01",
              "name": "简单冒烟",
              "status": "passed",
              "durationMs": 100,
              "summary": "材质缓存冒烟通过。"
            },
            {
              "id": "T-MAT-02",
              "name": "材质预热",
              "status": "running",
              "durationMs": 0,
              "summary": "材质预热进行中。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            }
          ],
          "failures": []
        },
        {
          "id": "iOS-R0",
          "line": "iOS",
          "title": "旧版窄屏回归",
          "status": "passed",
          "updatedAt": "2026-12-16T08:58:00Z",
          "summary": "旧版合成窄屏布局检查任务（后续运行已移除）。",
          "tags": [
            "窄屏",
            "旧版"
          ],
          "tests": [
            {
              "id": "T-IOS-OLD",
              "name": "旧版布局检查",
              "status": "passed",
              "durationMs": 75,
              "summary": "旧版窄屏布局检查通过。"
            }
          ],
          "failures": []
        }
      ],
      "logs": [
        {
          "id": "L-INFO-R1",
          "taskId": "R-R3",
          "testId": "T-MAT-01",
          "at": "2026-12-16T08:30:00Z",
          "level": "info",
          "message": "材质缓存预热开始（合成运行 R1）。",
          "location": "tests/material/cache.spec.ts:12:5"
        },
        {
          "id": "L-MEM-02-R1",
          "taskId": "A-M-R2",
          "testId": "T-MEM-02",
          "at": "2026-12-16T08:48:00Z",
          "level": "error",
          "message": "摘要去重失败：重复键不一致（合成运行 R1）。",
          "location": "src/memory/dedupe.ts:34:7"
        },
        {
          "id": "L-MEM-03-R1",
          "taskId": "A-M-R2",
          "testId": "T-MEM-03",
          "at": "2026-12-16T08:50:00Z",
          "level": "error",
          "message": "索引压缩失败：块边界校验不一致（合成运行 R1）。",
          "location": "src/memory/compact.ts:91:5"
        },
        {
          "id": "L-WARN-R1",
          "taskId": "A-E-R1",
          "testId": null,
          "at": "2026-12-16T08:54:30Z",
          "level": "warn",
          "message": "调度队列延迟轻微上升（合成运行 R1）。",
          "location": "tests/emotion/echo.spec.ts:64:3"
        }
      ],
      "resources": {
        "samples": [
          {
            "at": "2026-12-16T08:25:00Z",
            "cpuPct": 38,
            "memoryMB": 1500
          },
          {
            "at": "2026-12-16T08:30:00Z",
            "cpuPct": 42,
            "memoryMB": 1600
          },
          {
            "at": "2026-12-16T08:35:00Z",
            "cpuPct": 45,
            "memoryMB": 1700
          },
          {
            "at": "2026-12-16T08:40:00Z",
            "cpuPct": 48,
            "memoryMB": 1800
          },
          {
            "at": "2026-12-16T08:45:00Z",
            "cpuPct": 44,
            "memoryMB": 1750
          },
          {
            "at": "2026-12-16T08:50:00Z",
            "cpuPct": 46,
            "memoryMB": 1900
          },
          {
            "at": "2026-12-16T08:55:00Z",
            "cpuPct": 50,
            "memoryMB": 1850
          },
          {
            "at": "2026-12-16T09:00:00Z",
            "cpuPct": 43,
            "memoryMB": 1950
          }
        ]
      }
    }
  },
  {
    "file": "samples/runs/run-2.json",
    "dataset": {
      "schemaVersion": "1.0",
      "meta": {
        "title": "合成运行组 · 第 2 次",
        "source": "synthetic",
        "generatedAt": "2026-12-16T09:45:00Z",
        "timezone": "Asia/Shanghai",
        "note": "W03 合成对比运行组第 2 次；全部任务、测试、日志与资源均为合成数据。"
      },
      "tasks": [
        {
          "id": "A-E-R1",
          "line": "E",
          "title": "回声一致性回归",
          "status": "passed",
          "updatedAt": "2026-12-16T09:43:00Z",
          "summary": "合成回声一致性与边界回归任务。",
          "tags": [
            "回声",
            "回归"
          ],
          "tests": [
            {
              "id": "T-ECHO-01",
              "name": "基线样本重放",
              "status": "passed",
              "durationMs": 310,
              "summary": "基线样本重放一致（合成）。"
            },
            {
              "id": "T-ECHO-02",
              "name": "断句切换一致性",
              "status": "passed",
              "durationMs": 430,
              "summary": "断句边界一致性检查通过。"
            },
            {
              "id": "T-ECHO-03",
              "name": "空输入兜底",
              "status": "skipped",
              "durationMs": 0,
              "summary": "跳过：合成运行未启用空输入兜底。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            }
          ],
          "failures": []
        },
        {
          "id": "A-M-R2",
          "line": "M",
          "title": "记忆回放重建",
          "status": "failed",
          "updatedAt": "2026-12-16T09:43:00Z",
          "summary": "合成记忆摘要回放与索引压缩任务。",
          "tags": [
            "记忆",
            "回放"
          ],
          "tests": [
            {
              "id": "T-MEM-01",
              "name": "时间窗切片",
              "status": "passed",
              "durationMs": 210,
              "summary": "时间窗切片检查通过。"
            },
            {
              "id": "T-MEM-02",
              "name": "摘要去重回放",
              "status": "failed",
              "durationMs": 610,
              "summary": "摘要去重回放失败。"
            },
            {
              "id": "T-MEM-03",
              "name": "索引压缩校验",
              "status": "failed",
              "durationMs": 310,
              "summary": "索引压缩块边界校验失败。"
            }
          ],
          "failures": [
            {
              "id": "F-MEM-02-R2",
              "testId": "T-MEM-02",
              "logId": "L-MEM-02-R2",
              "location": "src/memory/dedupe.ts:34:7",
              "reason": "摘要去重时间窗键不一致（合成运行 R2）。"
            },
            {
              "id": "F-MEM-03-R2",
              "testId": "T-MEM-03",
              "logId": "L-MEM-03-R2",
              "location": "src/memory/compact.ts:91:5",
              "reason": "索引压缩块边界校验失败（合成运行 R2）。"
            }
          ]
        },
        {
          "id": "R-R3",
          "line": "R",
          "title": "渲染材质缓存",
          "status": "passed",
          "updatedAt": "2026-12-16T09:43:00Z",
          "summary": "合成材质预览缓存预热与冒烟任务。",
          "tags": [
            "材质",
            "缓存"
          ],
          "tests": [
            {
              "id": "T-MAT-01",
              "name": "简单冒烟",
              "status": "passed",
              "durationMs": 100,
              "summary": "材质缓存冒烟通过。"
            },
            {
              "id": "T-MAT-02",
              "name": "材质预热",
              "status": "passed",
              "durationMs": 150,
              "summary": "材质预热检查通过。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            }
          ],
          "failures": []
        },
        {
          "id": "H-R4",
          "line": "H",
          "title": "多视角分层对齐",
          "status": "passed",
          "updatedAt": "2026-12-16T09:43:00Z",
          "summary": "合成多视角分层命名一致性检查任务。",
          "tags": [
            "原画",
            "分层"
          ],
          "tests": [
            {
              "id": "T-H-R4-01",
              "name": "分层命名检查",
              "status": "passed",
              "durationMs": 140,
              "summary": "分层命名一致性检查通过。"
            }
          ],
          "failures": []
        }
      ],
      "logs": [
        {
          "id": "L-INFO-R2",
          "taskId": "R-R3",
          "testId": "T-MAT-01",
          "at": "2026-12-16T09:15:00Z",
          "level": "info",
          "message": "材质缓存预热开始（合成运行 R2）。",
          "location": "tests/material/cache.spec.ts:12:5"
        },
        {
          "id": "L-MEM-02-R2",
          "taskId": "A-M-R2",
          "testId": "T-MEM-02",
          "at": "2026-12-16T09:33:00Z",
          "level": "error",
          "message": "摘要去重失败：重复键不一致（合成运行 R2）。",
          "location": "src/memory/dedupe.ts:34:7"
        },
        {
          "id": "L-MEM-03-R2",
          "taskId": "A-M-R2",
          "testId": "T-MEM-03",
          "at": "2026-12-16T09:35:00Z",
          "level": "error",
          "message": "索引压缩失败：块边界校验不一致（合成运行 R2）。",
          "location": "src/memory/compact.ts:91:5"
        },
        {
          "id": "L-WARN-R2",
          "taskId": "A-E-R1",
          "testId": null,
          "at": "2026-12-16T09:39:30Z",
          "level": "warn",
          "message": "调度队列延迟轻微上升（合成运行 R2）。",
          "location": "tests/emotion/echo.spec.ts:64:3"
        }
      ],
      "resources": {
        "samples": [
          {
            "at": "2026-12-16T09:10:00Z",
            "cpuPct": 40,
            "memoryMB": 1550
          },
          {
            "at": "2026-12-16T09:15:00Z",
            "cpuPct": 44,
            "memoryMB": 1650
          },
          {
            "at": "2026-12-16T09:20:00Z",
            "cpuPct": 47,
            "memoryMB": 1750
          },
          {
            "at": "2026-12-16T09:25:00Z",
            "cpuPct": 49,
            "memoryMB": 1850
          },
          {
            "at": "2026-12-16T09:30:00Z",
            "cpuPct": 46,
            "memoryMB": 1800
          },
          {
            "at": "2026-12-16T09:35:00Z",
            "cpuPct": 50,
            "memoryMB": 1950
          },
          {
            "at": "2026-12-16T09:40:00Z",
            "cpuPct": 56,
            "memoryMB": 2000
          },
          {
            "at": "2026-12-16T09:45:00Z",
            "cpuPct": 47,
            "memoryMB": 2120
          }
        ]
      }
    }
  },
  {
    "file": "samples/runs/run-3.json",
    "dataset": {
      "schemaVersion": "1.0",
      "meta": {
        "title": "合成运行组 · 第 3 次（候选）",
        "source": "synthetic",
        "generatedAt": "2026-12-16T10:30:00Z",
        "timezone": "Asia/Shanghai",
        "note": "W03 合成对比运行组第 3 次（候选）；全部任务、测试、日志与资源均为合成数据。"
      },
      "tasks": [
        {
          "id": "A-E-R1",
          "line": "E",
          "title": "回声一致性回归",
          "status": "failed",
          "updatedAt": "2026-12-16T10:28:00Z",
          "summary": "合成回声一致性与边界回归任务。",
          "tags": [
            "回声",
            "回归"
          ],
          "tests": [
            {
              "id": "T-ECHO-01",
              "name": "基线样本重放",
              "status": "passed",
              "durationMs": 320,
              "summary": "基线样本重放一致（合成）。"
            },
            {
              "id": "T-ECHO-02",
              "name": "断句切换一致性",
              "status": "failed",
              "durationMs": 460,
              "summary": "第 7 组断句边界不一致。"
            },
            {
              "id": "T-ECHO-03",
              "name": "空输入兜底",
              "status": "skipped",
              "durationMs": 0,
              "summary": "跳过：合成运行未启用空输入兜底。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            },
            {
              "id": "T-ECHO-04",
              "name": "新增边界检查",
              "status": "passed",
              "durationMs": 120,
              "summary": "新增边界检查通过。"
            }
          ],
          "failures": [
            {
              "id": "F-ECHO-02-R3",
              "testId": "T-ECHO-02",
              "logId": "L-ECHO-02-R3",
              "location": "src/emotion/echo_split.ts:52:9",
              "reason": "第 7 组断句边界期望与实际不一致（合成运行 R3）。"
            }
          ]
        },
        {
          "id": "A-M-R2",
          "line": "M",
          "title": "记忆回放重建",
          "status": "failed",
          "updatedAt": "2026-12-16T10:28:00Z",
          "summary": "合成记忆摘要回放与索引压缩任务。",
          "tags": [
            "记忆",
            "回放"
          ],
          "tests": [
            {
              "id": "T-MEM-01",
              "name": "时间窗切片",
              "status": "passed",
              "durationMs": 520,
              "summary": "时间窗切片耗时上升（合成运行 R3）。"
            },
            {
              "id": "T-MEM-02",
              "name": "摘要去重回放",
              "status": "passed",
              "durationMs": 580,
              "summary": "摘要去重回放通过（合成运行 R3）。"
            },
            {
              "id": "T-MEM-03",
              "name": "索引压缩校验",
              "status": "failed",
              "durationMs": 320,
              "summary": "索引压缩块边界校验失败。"
            }
          ],
          "failures": [
            {
              "id": "F-MEM-03-R3",
              "testId": "T-MEM-03",
              "logId": "L-MEM-03-R3",
              "location": "src/memory/compact.ts:91:5",
              "reason": "索引压缩块边界校验失败（合成运行 R3）。"
            }
          ]
        },
        {
          "id": "R-R3",
          "line": "R",
          "title": "渲染材质缓存",
          "status": "passed",
          "updatedAt": "2026-12-16T10:28:00Z",
          "summary": "合成材质预览缓存预热与冒烟任务。",
          "tags": [
            "材质",
            "缓存"
          ],
          "tests": [
            {
              "id": "T-MAT-01",
              "name": "简单冒烟",
              "status": "passed",
              "durationMs": 100,
              "summary": "材质缓存冒烟通过。"
            },
            {
              "id": "T-MAT-02",
              "name": "材质预热",
              "status": "passed",
              "durationMs": 160,
              "summary": "材质预热检查通过。"
            },
            {
              "id": "T-COMMON-01",
              "name": "通用冒烟校验",
              "status": "passed",
              "durationMs": 50,
              "summary": "通用冒烟校验通过（合成）。"
            }
          ],
          "failures": []
        },
        {
          "id": "H-R4",
          "line": "H",
          "title": "多视角分层对齐",
          "status": "passed",
          "updatedAt": "2026-12-16T10:28:00Z",
          "summary": "合成多视角分层命名一致性检查任务。",
          "tags": [
            "原画",
            "分层"
          ],
          "tests": [
            {
              "id": "T-H-R4-01",
              "name": "分层命名检查",
              "status": "passed",
              "durationMs": 145,
              "summary": "分层命名一致性检查通过。"
            }
          ],
          "failures": []
        }
      ],
      "logs": [
        {
          "id": "L-INFO-R3",
          "taskId": "R-R3",
          "testId": "T-MAT-01",
          "at": "2026-12-16T10:00:00Z",
          "level": "info",
          "message": "材质缓存预热开始（合成运行 R3）。",
          "location": "tests/material/cache.spec.ts:12:5"
        },
        {
          "id": "L-ECHO-02-R3",
          "taskId": "A-E-R1",
          "testId": "T-ECHO-02",
          "at": "2026-12-16T10:05:00Z",
          "level": "error",
          "message": "断句边界一致性检查失败（合成运行 R3）。",
          "location": "src/emotion/echo_split.ts:52:9"
        },
        {
          "id": "L-MEM-03-R3",
          "taskId": "A-M-R2",
          "testId": "T-MEM-03",
          "at": "2026-12-16T10:06:00Z",
          "level": "error",
          "message": "索引压缩失败：块边界校验不一致（合成运行 R3）。",
          "location": "src/memory/compact.ts:91:5"
        },
        {
          "id": "L-WARN-R3",
          "taskId": "A-E-R1",
          "testId": null,
          "at": "2026-12-16T10:24:30Z",
          "level": "warn",
          "message": "调度队列延迟轻微上升（合成运行 R3）。",
          "location": "tests/emotion/echo.spec.ts:64:3"
        }
      ],
      "resources": {
        "samples": [
          {
            "at": "2026-12-16T09:55:00Z",
            "cpuPct": 45,
            "memoryMB": 1650
          },
          {
            "at": "2026-12-16T10:00:00Z",
            "cpuPct": 50,
            "memoryMB": 1750
          },
          {
            "at": "2026-12-16T10:05:00Z",
            "cpuPct": 55,
            "memoryMB": 1850
          },
          {
            "at": "2026-12-16T10:10:00Z",
            "cpuPct": 58,
            "memoryMB": 2000
          },
          {
            "at": "2026-12-16T10:15:00Z",
            "cpuPct": 56,
            "memoryMB": 2100
          },
          {
            "at": "2026-12-16T10:20:00Z",
            "cpuPct": 60,
            "memoryMB": 2300
          },
          {
            "at": "2026-12-16T10:25:00Z",
            "cpuPct": 65,
            "memoryMB": 2250
          },
          {
            "at": "2026-12-16T10:30:00Z",
            "cpuPct": 52,
            "memoryMB": 2350
          }
        ]
      }
    }
  }
];
