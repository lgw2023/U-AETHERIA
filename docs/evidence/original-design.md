# **DSH Companion 技术设计方案（TDD）**

> 2026-11-20 的《仓库功能总结》导出正文。后续采用的方案以[架构决策记录](../decisions/README.md)为准。

架构选型已确定 · 跨平台 · Live2D 优先

**项目定位：** 基于 DeepSeek Harness 的跨平台、长期记忆、主动感知、人格成长型 AI 桌面伴侣。

**设计目标：** 保留 DSH 的 Agent 能力，同时实现 N.E.K.O. 级别的陪伴体验，并进一步强化自由人格、关系成长、角色定制和成人向交互。

我先给出一个关键决定：

> 不把 DSH Companion 做成一个庞大的 DSH 插件，而是做成一个独立运行的桌面伴侣应用，DSH 作为可插拔的 Agent 后端。

这样可以独立管理 Live2D、长期记忆、环境感知和主动行为，不必让这些能力受 DSH Web UI 的生命周期约束。

---

## **1. 总体技术选型**

### **1.1 技术栈**

我建议采用 TypeScript + Python 的混合架构。

| 层次 | 技术 | 选择理由 |
|----|----|----|
| 桌面应用 | Electron | 跨 Windows/macOS，桌面窗口和系统 API 成熟 |
| 前端 UI | Vue 3 + TypeScript | 适合复杂设置界面、角色编辑器 |
| Live2D | PixiJS + Cubism SDK | 2D 实时角色渲染 |
| 后端服务 | Python + FastAPI | 记忆、AI 编排、视觉理解和数据处理 |
| Agent | DSH Adapter | 接入 DSH，不绑定单一模型 |
| 数据库 | SQLite | 本地持久化、事务和关系状态 |
| 向量检索 | sqlite-vec 或独立向量索引 | 长期记忆检索 |
| 事件通信 | WebSocket + 内部 Event Bus | 桌面端与后台服务通信 |
| 跨平台感知 | Rust 原生模块 + OS API | 窗口、进程、系统事件 |
| 语音 | 可插拔 ASR / TTS | 支持本地和云端 |
| 配置 | TOML / JSON | 可读、可迁移 |

为什么不全部用 TypeScript？

因为 DSH 本身基于 TypeScript，而 N.E.K.O. 的记忆、视觉与部分 Agent 逻辑采用 Python。采用混合架构可以保留两边的优势。

为什么不全部用 Python？

桌面窗口、Live2D 渲染、前端交互和系统托盘采用 Electron 会更合适。

### **1.2 进程架构**

建议采用四个独立进程。

**Electron Main Process**

桌面窗口 · 系统托盘 · 生命周期 · 权限管理

**Renderer Process**

Vue 3 · Live2D · 聊天 · 角色编辑器

**Companion Core**

Python · 人格 · 记忆 · 关系 · 决策

**Perception Service**

屏幕 · 窗口 · 应用 · 环境事件

**Agent Adapter**

DSH · MCP · 模型 API · 工具执行

**Shared Data Layer**

SQLite · 文件存储 · 向量索引 · 事件日志

各进程职责必须明确：

| 进程           | 是否常驻 | 主要职责       |
|----------------|----------|----------------|
| Electron Main  | 是       | 窗口、系统集成 |
| Renderer       | 是       | 角色渲染、交互 |
| Companion Core | 是       | 人格和记忆     |
| Perception     | 可配置   | 环境感知       |
| Agent Adapter  | 按需     | DSH 和模型调用 |

其中 Perception 可以由 Core 启动和管理，但我建议保留独立进程边界，以免屏幕捕获或视觉分析阻塞角色对话。

---

## **2. 模块边界与职责设计**

整个项目划分为 12 个核心模块。

### **2.1 Personality Core：人格系统**

核心模块 P0

负责角色的稳定人格、行为倾向和自我认知。

建议分成四个文件：

    persona/
    ├── identity.yaml
    ├── personality.yaml
    ├── behavior.yaml
    └── self_model.json

各文件职责：

| 文件             | 内容                           |
|------------------|--------------------------------|
| identity.yaml    | 姓名、年龄（成年）、背景、外形 |
| personality.yaml | 性格、价值观、兴趣、习惯       |
| behavior.yaml    | 表达方式、社交倾向、行为边界   |
| self_model.json  | 经历形成的自我认知             |

特别重要的是人格不能只靠 Prompt 维持。

建议将人格属性分成三类：

- Immutable：固定核心，例如角色的基本价值观。

- Slowly Mutable：缓慢演化，例如兴趣和习惯。

- Dynamic：实时变化，例如情绪、疲劳、当前心情。

模型每次回复都读取人格状态，但不能随意重写人格数据。

人格更新需要经过 Reflection 模块确认。

### **2.2 Memory Core：长期记忆**

核心模块 P0

参考 N.E.K.O. 的五层记忆：

Recent → Summary → Fact → Reflection → Model。

建议具体实现为：

| 记忆层     | 内容                             | 生命周期 |
|------------|----------------------------------|----------|
| Recent     | 最近对话、最近事件               | 短期     |
| Summary    | 一段时间的交互总结               | 中期     |
| Fact       | 稳定事实、偏好、重要日期         | 长期     |
| Reflection | 从经历中形成的理解               | 长期     |
| Model      | 角色自我模型、用户模型、关系模型 | 持续演化 |

这里需要一个独立的 Memory Pipeline：对话、屏幕事件、共同经历

Memory Extractor

提取人物、事实、偏好、事件

Memory Evaluator

可信度、重要性、时间、重复、矛盾

Reflection Engine

形成新认知、修正旧认知

Memory Store

SQLite + 向量索引 + 版本记录

关键设计：记忆提取和记忆写入分离。

LLM 可以提出记忆候选，但由程序检查重复、来源、冲突和用户确认状态后，才能进入长期记忆。

这样避免模型一次误解就永久改变人物认知。

### **2.3 Relationship Core：关系引擎**

核心模块 P0

借鉴 Adult Tension，但去掉强制世界和剧情结构。

建议不使用单一好感度，而是采用多维关系：

| 属性        | 范围  | 说明         |
|-------------|-------|--------------|
| familiarity | 0–100 | 熟悉程度     |
| trust       | 0–100 | 信任程度     |
| intimacy    | 0–100 | 亲密程度     |
| attachment  | 0–100 | 情感依恋     |
| respect     | 0–100 | 尊重程度     |
| tension     | 0–100 | 当前关系张力 |

这些数值是内部状态，不应直接显示成游戏数值。

例如：

- 熟悉程度高，不代表亲密程度高。

- 亲密程度高，不代表角色失去独立人格。

- 信任降低，不代表所有历史记忆消失。

- 角色可以有不愉快的共同经历，但依然保持长期关系。

另外增加 Relationship Event：

    {
      "type": "relationship_changed",
      "dimension": "trust",
      "delta": -3,
      "reason": "promise_broken",
      "source_event_id": "event_123"
    }

每次关系变化都保留事件来源，便于解释、回滚和审计。

### **2.4 Emotion Core：情绪系统**

核心模块 P1

角色需要有连续的情绪，而不是每次生成回复时临时选择一个表情。

建议建立：

- valence：愉快程度。

- arousal：兴奋程度。

- energy：精力。

- stress：压力。

- social_need：社交需求。

- current_mood：当前情绪类别。

情绪有时间衰减和事件影响。

例如，连续工作事件可能让角色形成担忧；收到积极反馈后，角色可以逐步恢复愉快情绪。

Emotion Core 输出的状态将同时提供给：

1.  Personality Core：决定说话方式。

2.  Proactive Core：决定是否主动搭话。

3.  Visual Core：决定表情和动作。

4.  Memory Core：决定哪些情绪经历值得记录。

### **2.5 Perception Core：环境感知**

核心模块 P0

建议抽象成统一的 Provider 接口：class PerceptionProvider: async def start(self): ... async def stop(self): ... async def get_snapshot(self): ... async def subscribe(self, callback): ...

具体 Provider：

| Provider       | Windows                  | macOS                       |
|----------------|--------------------------|-----------------------------|
| ActiveWindow   | Win32 API                | NSWorkspace / Accessibility |
| ProcessMonitor | Windows Process API      | NSRunningApplication        |
| ScreenCapture  | Windows Graphics Capture | ScreenCaptureKit            |
| IdleDetector   | GetLastInputInfo         | 系统空闲时间 API            |
| AppActivity    | 窗口事件                 | Accessibility API           |

跨平台实现时不要让业务逻辑直接调用 Win32 或 Cocoa API。

应当通过 Rust 或原生适配层统一输出：

    {
      "event_id": "evt_001",
      "type": "window_changed",
      "timestamp": "2026-11-20T10:20:00+08:00",
      "application": "Visual Studio Code",
      "window_title": "main.py",
      "confidence": 0.98
    }

环境感知分三个等级：

- L1：应用、窗口和时间信息。

- L2：经过用户授权的屏幕截图理解。

- L3：鼠标键盘操作模式与工作状态分析。

建议默认启用 L1，L2、L3 由用户分别控制。

特别要设计敏感窗口排除列表，例如密码管理器、支付页面和私人通信窗口。

### **2.6 Proactive Core：主动行为**

核心模块 P0

这是将环境感知转化为陪伴体验的关键。

建议采用事件驱动 + 决策策略，而不是定时器直接调用 LLM。

决策过程：

    Event
      ↓
    Event Classifier
      ↓
    Context Builder
      ↓
    Policy Engine
      ↓
    Interruption Scorer
      ↓
    LLM Response Planner
      ↓
    Dialogue / Animation / Silence

例如：

| 事件             | 策略                   |
|------------------|------------------------|
| 打开 IDE         | 暂不打扰，记录工作状态 |
| 连续工作 45 分钟 | 判断是否适合提醒       |
| 编译失败         | 判断是否值得询问       |
| 任务完成         | 可以主动表达反馈       |
| 用户正在语音通话 | 禁止主动语音           |
| 长时间空闲       | 可以发起自然话题       |

建议主动决策输出统一结构：

    {
      "action": "speak",
      "priority": 0.72,
      "reason": "long_work_session",
      "message_intent": "gentle_check_in",
      "visual_state": "concerned",
      "cooldown_seconds": 1800
    }

需要加入冷却、重复话题去重、用户忙碌状态识别和安静模式。

### **2.7 Visual Core：Live2D 表现系统**

核心模块 P0

建议把 Visual Core 独立成渲染服务。

核心技术：

- PixiJS。

- Live2D Cubism SDK。

- Vue 3。

- WebGL。

- Electron transparent window。

Live2D 角色需要一个统一的控制协议。

例如：

    interface AvatarCommand {
      expression?: string;
      motion?: string;
      outfit?: string;
      intensity?: number;
      duration?: number;
      priority?: number;
    }

动作优先级：

| 优先级 | 类型        | 示例                     |
|--------|-------------|--------------------------|
| 1      | Idle        | 呼吸、眨眼               |
| 2      | Emotion     | 开心、害羞               |
| 3      | Interaction | 点击、触摸               |
| 4      | Dialogue    | 说话、口型               |
| 5      | Special     | 特殊动作、剧情外事件表现 |

这里有一个重要细节：不要让 LLM 直接输出任意 Live2D 参数。

LLM 只输出语义动作，例如 `shy`、`happy`、`wave`，再由 Visual Core 映射到模型实际支持的参数、表情和动作文件。

这样换模型时不用修改人格逻辑。

### **2.8 Appearance Core：外观和服饰**

建议单独管理，不要把服装塞进人格 Prompt。

角色资源结构：

    avatar/
    └── character-id/
        ├── model/
        │   ├── model3.json
        │   ├── textures/
        │   └── motions/
        ├── expressions/
        ├── outfits/
        ├── thumbnails/
        └── manifest.json

服装管理需要考虑 Live2D 模型本身是否包含对应的可切换服装部件。

因此应支持两种形式：

1.  同一模型内的可切换服装参数。

2.  多套独立模型资源的切换。

第一种更流畅，但要求模型制作者提前制作好服装部件。

第二种兼容性更高，但切换时需要重新加载模型。

### **2.9 Dialogue Core：对话引擎**

负责统一组装模型上下文。

输入包括：

- 当前对话。

- 核心人格。

- 当前情绪。

- 关系状态。

- 相关长期记忆。

- 当前环境摘要。

- 角色自己的目标和近期计划。

输出应当包含两部分：

    {
      "dialogue": {
        "text": "你今天已经工作很久了，要不要休息一下？"
      },
      "performance": {
        "emotion": "concerned",
        "expression": "gentle_concern",
        "motion": "slight_head_tilt",
        "voice_style": "soft"
      },
      "memory_candidates": [],
      "relationship_events": []
    }

建议采用两阶段生成：

第一阶段产生回复内容和语义表现意图。

第二阶段由程序验证动作、状态和记忆候选，再执行。

### **2.10 Agent Core：DSH 适配**

DSH 不应该成为 Companion 的唯一大脑。

建议建立：

    AgentProvider
    ├── DSHProvider
    ├── OpenAICompatibleProvider
    ├── LocalModelProvider
    └── MockProvider

其中 DSHProvider 负责：

- 向 DSH 发送任务。

- 接收任务事件。

- 读取任务状态。

- 调用允许的工具。

- 接收 Agent 执行结果。

不要直接读取 DSH 内部数据库作为唯一数据来源。

应优先利用公开插件接口和事件接口，并在 DSH 插件侧建立一个薄适配器。

### **2.11 Voice Core：语音系统**

建议单独管理：

- ASR。

- TTS。

- VAD。

- Wake Word。

- Speaker Verification。

- 口型同步。

语音系统不应该阻塞文字对话，也不应该与 Live2D 渲染直接耦合。

### **2.12 Safety & Permission Core：权限管理**

环境感知、文件访问、Agent 工具和成人互动设置都应有独立配置。

特别是：

- 哪些应用允许感知。

- 是否允许截图。

- 是否保存截图。

- 是否允许主动语音。

- 哪些文件夹禁止访问。

- 哪些工具需要二次确认。

- 成人内容是否启用。

- 角色是否允许主动发起亲密互动。

这些设置不能只靠 Prompt 来约束，应当由运行时权限层执行。

## **3. 系统通信协议与事件总线**

这是整套架构能否长期扩展的关键。

我建议采用统一事件总线（Event Bus），所有模块只交换标准化事件，不直接互相调用内部实现。

### **3.1 通信关系**

| 来源           | 目标           | 通信方式              |
|----------------|----------------|-----------------------|
| Electron       | Companion Core | 本地 WebSocket        |
| Vue Renderer   | Electron Main  | IPC                   |
| Vue Renderer   | Companion Core | WebSocket             |
| Perception     | Companion Core | Event Bus             |
| DSH Plugin     | Companion Core | 本地 HTTP / WebSocket |
| Companion Core | LLM Provider   | HTTP Streaming        |
| Companion Core | SQLite         | Repository 层         |

建议统一采用 JSON Schema 定义消息格式。

例如： { id: string; type: string; version: number; timestamp: string; source: string; characterId?: string; correlationId?: string; payload: T; }" class=CodeBlock-zu1QM3\>

    interface CompanionEvent<T = unknown> {
      id: string;
      type: string;
      version: number;
      timestamp: string;
      source: string;
      characterId?: string;
      correlationId?: string;
      payload: T;
    }

每个事件都要有唯一 ID、时间戳和来源，避免多进程之间重复处理。

### **3.2 核心事件类型**

| 事件类别     | 事件                                         |
|--------------|----------------------------------------------|
| Dialogue     | `dialogue.started`、`dialogue.completed`     |
| Memory       | `memory.candidate`、`memory.confirmed`       |
| Relationship | `relationship.changed`                       |
| Emotion      | `emotion.changed`                            |
| Perception   | `window.changed`、`screen.snapshot`          |
| Agent        | `agent.task.started`、`agent.task.completed` |
| Proactive    | `proactive.candidate`、`proactive.delivered` |
| Avatar       | `avatar.expression`、`avatar.motion`         |
| Appearance   | `appearance.outfit.changed`                  |
| System       | `system.sleep`、`system.resume`              |

例如，用户完成一项 DSH 任务：

    {
      "id": "evt-0001",
      "type": "agent.task.completed",
      "version": 1,
      "timestamp": "2026-11-20T10:30:00+08:00",
      "source": "dsh-adapter",
      "payload": {
        "task_type": "coding",
        "status": "completed",
        "workspace": "project-alpha"
      }
    }

之后由不同模块分别处理：

- Memory：判断是否形成值得保存的共同经历。

- Emotion：更新角色当前状态。

- Proactive：判断是否主动祝贺。

- Dialogue：生成自然语言。

- Visual：执行开心表情和庆祝动作。

这几个模块不需要互相知道对方的具体实现。

### **3.3 事件总线的可靠性**

我建议采用：

- 事件唯一 ID。

- 消费者独立游标。

- 幂等处理。

- 失败重试。

- 死信队列。

- 事件版本管理。

- 重要事件持久化。

尤其是 `memory`、`relationship` 和 `promise` 相关事件，不能只存在于内存中。

建议采用 Outbox Pattern：

1.  数据库事务内保存业务数据。

2.  同一事务写入待发布事件。

3.  后台发布器将事件发送到 Event Bus。

4.  消费者完成处理后记录消费状态。

这样程序意外退出后，可以恢复未完成的操作。

---

## **4. 数据库设计**

建议以 SQLite 作为唯一权威数据源。

初期不要把 PostgreSQL、Redis、向量数据库都引进来。你需要的是可靠的本地单用户系统，而不是分布式服务集群。

推荐：

- SQLite WAL 模式。

- 外键约束。

- 数据库版本迁移。

- FTS5 全文检索。

- 可插拔 Embedding Provider。

- 向量检索作为可选扩展。

最重要的原则：

**所有持久化写入统一由 Companion Core 管理，其他进程不得直接修改 SQLite 文件。**

### **4.1 数据库实体关系**

**Character**

角色基本身份

**Persona**

人格版本

**Relationship**

关系状态

**Memory**

长期记忆

**Emotion**

情绪状态

**Avatar**

Live2D 资源

**Events**

事件历史

**Conversation / Messages**

聊天和交互历史

### **4.2 核心表设计**

建议第一版建立以下 18 张表。

| 表名                | 主要字段                                  | 用途         |
|---------------------|-------------------------------------------|--------------|
| characters          | id, name, status                          | 角色         |
| persona_versions    | id, character_id, version, content        | 人格版本     |
| self_models         | character_id, content, version            | 角色自我认知 |
| conversations       | id, character_id, started_at              | 对话会话     |
| messages            | id, conversation_id, role, content        | 对话消息     |
| memory_items        | id, type, content, importance, confidence | 记忆         |
| memory_links        | source_id, target_id, relation            | 记忆关联     |
| memory_embeddings   | memory_id, model, vector                  | 向量索引     |
| relationship_state  | character_id, dimension, value            | 当前关系状态 |
| relationship_events | id, dimension, delta, reason              | 关系变化     |
| emotion_state       | character_id, state_json                  | 当前情绪     |
| emotion_events      | id, state_json, trigger                   | 情绪历史     |
| perception_events   | id, event_type, payload                   | 环境事件     |
| proactive_decisions | id, action, reason, result                | 主动行为     |
| avatar_models       | id, character_id, model_path              | Live2D 模型  |
| avatar_outfits      | id, avatar_id, outfit_path                | 服装         |
| commitments         | id, content, due_at, status               | 承诺和约定   |
| event_outbox        | id, event_type, payload, published_at     | 事件发布     |

还需要 `settings`、`permissions`、`llm_runs`、`event_consumers` 和数据库迁移记录等辅助表。

### **4.3 核心 SQL Schema**

以下是第一版可直接采用的数据库定义方向。

    PRAGMA journal_mode = WAL;
    PRAGMA foreign_keys = ON;

    CREATE TABLE characters (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE persona_versions (
        id TEXT PRIMARY KEY,
        character_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        content_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(character_id)
          REFERENCES characters(id),
        UNIQUE(character_id, version)
    );

    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        character_id TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        FOREIGN KEY(character_id)
          REFERENCES characters(id)
    );

    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        metadata_json TEXT,
        FOREIGN KEY(conversation_id)
          REFERENCES conversations(id)
    );

    CREATE TABLE memory_items (
        id TEXT PRIMARY KEY,
        character_id TEXT NOT NULL,
        memory_type TEXT NOT NULL,
        content TEXT NOT NULL,
        importance REAL NOT NULL DEFAULT 0.5,
        confidence REAL NOT NULL DEFAULT 0.5,
        evidence_count INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending',
        source_event_id TEXT,
        occurred_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(character_id)
          REFERENCES characters(id)
    );

    CREATE TABLE relationship_state (
        character_id TEXT NOT NULL,
        dimension TEXT NOT NULL,
        value REAL NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY(character_id, dimension),
        FOREIGN KEY(character_id)
          REFERENCES characters(id)
    );

    CREATE TABLE relationship_events (
        id TEXT PRIMARY KEY,
        character_id TEXT NOT NULL,
        dimension TEXT NOT NULL,
        old_value REAL NOT NULL,
        new_value REAL NOT NULL,
        reason TEXT NOT NULL,
        source_event_id TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(character_id)
          REFERENCES characters(id)
    );

    CREATE TABLE perception_events (
        id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        source TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        sensitivity TEXT NOT NULL DEFAULT 'normal',
        created_at TEXT NOT NULL
    );

    CREATE TABLE event_outbox (
        id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        published_at TEXT,
        retry_count INTEGER NOT NULL DEFAULT 0
    );

    CREATE INDEX idx_memory_character
    ON memory_items(character_id, memory_type);

    CREATE INDEX idx_messages_conversation
    ON messages(conversation_id, created_at);

    CREATE INDEX idx_perception_created
    ON perception_events(created_at);

    CREATE INDEX idx_outbox_pending
    ON event_outbox(published_at);

这里有两个设计需要保留：

第一，`persona_versions` 不覆盖旧人格，而是保存版本。角色人格变化可以追溯。

第二，`relationship_events` 保存变化原因，不只是保存最新数值。以后你可以让角色回顾关系发展过程。

### **4.4 记忆检索策略**

不建议每次对话把所有历史记忆塞进 Prompt。

采用混合检索：
``` math
Score(m)=
w_1 R_{\text{semantic}}+
w_2 R_{\text{keyword}}+
w_3 I_{\text{importance}}+
w_4 R_{\text{recency}}+
w_5 R_{\text{relationship}}
```

其中：

- 语义相关性：当前问题与记忆的相似程度。

- 关键词相关性：BM25。

- 重要性：记忆本身的重要程度。

- 时间相关性：近期经历的优先级。

- 关系相关性：是否与当前人物关系或共同经历相关。

推荐初始参数：

| 权重         | 初始值 |
|--------------|--------|
| 语义相关性   | 0.30   |
| 关键词相关性 | 0.25   |
| 重要性       | 0.20   |
| 时间相关性   | 0.10   |
| 关系相关性   | 0.15   |

这些参数应当通过真实对话测试调整，而不是作为固定理论值。

另外，记忆需要支持：

- 合并重复记忆。

- 矛盾检测。

- 事实过期。

- 用户纠正。

- 记忆删除。

- 记忆来源追踪。

不要让向量搜索直接决定人格变化。检索只负责找到候选，认知更新必须经过独立评估。

## **5. 项目仓库结构**

建议建立一个 Monorepo，统一管理桌面端、Python 服务、DSH 插件、Live2D 资源和公共协议。

仓库名称建议：

`dsh-companion`

### **5.1 完整目录结构**

    dsh-companion/
    │
    ├── apps/
    │   ├── desktop/
    │   │   ├── electron/
    │   │   │   ├── main.ts
    │   │   │   ├── preload.ts
    │   │   │   ├── windows/
    │   │   │   └── ipc/
    │   │   ├── renderer/
    │   │   │   ├── src/
    │   │   │   └── index.html
    │   │   └── package.json
    │   │
    │   ├── web-panel/
    │   │   └── src/
    │   │
    │   └── avatar-preview/
    │       └── src/
    │
    ├── services/
    │   ├── companion-core/
    │   │   ├── src/
    │   │   │   └── companion/
    │   │   │       ├── api/
    │   │   │       ├── personality/
    │   │   │       ├── memory/
    │   │   │       ├── relationship/
    │   │   │       ├── emotion/
    │   │   │       ├── dialogue/
    │   │   │       ├── proactive/
    │   │   │       ├── agent/
    │   │   │       ├── voice/
    │   │   │       ├── database/
    │   │   │       └── event_bus/
    │   │   └── tests/
    │   │
    │   ├── perception/
    │   │   ├── providers/
    │   │   │   ├── windows/
    │   │   │   ├── macos/
    │   │   │   └── shared/
    │   │   ├── capture/
    │   │   ├── classifiers/
    │   │   └── tests/
    │   │
    │   └── embedding-worker/
    │
    ├── packages/
    │   ├── shared-types/
    │   ├── event-contracts/
    │   ├── avatar-engine/
    │   ├── live2d-adapter/
    │   ├── outfit-manager/
    │   ├── dsh-adapter/
    │   ├── model-adapters/
    │   └── ui-components/
    │
    ├── plugins/
    │   ├── dsh-companion-host/
    │   ├── dsh-companion-client/
    │   └── dsh-companion-tools/
    │
    ├── assets/
    │   ├── characters/
    │   ├── live2d/
    │   ├── expressions/
    │   ├── motions/
    │   ├── outfits/
    │   ├── voices/
    │   └── effects/
    │
    ├── config/
    │   ├── default.yaml
    │   ├── permissions.yaml
    │   ├── models.yaml
    │   └── perception.yaml
    │
    ├── migrations/
    │   ├── 001_initial.sql
    │   ├── 002_memory.sql
    │   └── 003_relationship.sql
    │
    ├── docs/
    │   ├── architecture/
    │   ├── database/
    │   ├── api/
    │   ├── development/
    │   ├── deployment/
    │   └── decisions/
    │
    ├── scripts/
    │   ├── build-all.ts
    │   ├── dev.ts
    │   ├── package.ts
    │   └── migrate.ts
    │
    ├── tests/
    │   ├── integration/
    │   ├── e2e/
    │   ├── cross-platform/
    │   └── performance/
    │
    ├── pnpm-workspace.yaml
    ├── package.json
    ├── pyproject.toml
    ├── tsconfig.json
    ├── LICENSE
    └── README.md

### **5.2 为什么要分成这些目录？**

| 目录       | 设计原则                 |
|------------|--------------------------|
| apps       | 用户直接运行的应用       |
| services   | 独立运行的后台服务       |
| packages   | 可复用的功能库           |
| plugins    | 与 DSH 的适配接口        |
| assets     | 不参与业务逻辑的角色资源 |
| config     | 用户可调整的运行参数     |
| migrations | 数据库版本演进           |
| docs       | 架构和开发文档           |

这样可以避免未来出现一个问题：修改桌宠动画，却必须重新编译人格系统。

### **5.3 建议使用的开发工具**

| 用途              | 工具                         |
|-------------------|------------------------------|
| TypeScript 包管理 | pnpm                         |
| Python 环境管理   | uv                           |
| Python 测试       | pytest                       |
| 前端测试          | Vitest                       |
| E2E               | Playwright                   |
| Electron 打包     | electron-builder             |
| Python 打包       | PyInstaller 或独立运行时方案 |
| 数据库迁移        | Alembic 或版本化 SQL         |
| 代码检查          | Ruff + ESLint                |
| 类型检查          | mypy / Pyright + TypeScript  |

Electron 与 Python 服务的发布包应由统一构建脚本组装。开发模式可以分开运行，发布模式必须有明确的启动、健康检查和退出协议。

---

## **6. DSH 集成方案**

这部分需要结合 DSH 当前的真实架构来决定，而不是按照旧版 DSH 插件经验设计。

我查阅了官方仓库的架构文档。当前 DSH 使用 Cordis 插件树：

- 插件可以贡献 Service、事件和可撤销的注册行为。

- 模型适配器、工具注册、Session Log 和 Agent Loop 本身也是插件。

- Web、Headless、SDK、Desktop 使用不同 Profile 组合。

- Host 和 Client 插件有不同的运行环境。

- 插件通过配置和 Profile 组合，而不是直接修改整个 Harness 核心。

官方资料：

- [DSH Architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)

- [DSH Development Guide](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/development.md)

- [DSH Plugin Development](https://github.com/deepseek-ai/deepseek-harness/tree/master/docs)

因此，我建议采用三层集成。

### **6.1 第一层：DSH Host Plugin**

仓库：

`plugins/dsh-companion-host/`

职责：

- 连接 Companion Core。

- 监听 DSH Session 事件。

- 监听 Agent 执行事件。

- 提供 Companion 相关工具。

- 发送工作区和任务状态。

- 提供用户主动调用 Companion 的入口。

例如，监听：

    session/event
    agent/*
    tool/*

这里优先使用 DSH 正式提供的事件和服务接口，不直接修改 DSH 源码。

特别是 DSH 的 Session 是追加式事件日志，聊天记录由事件重新派生，而不是另存一份独立的 LLM 消息历史。

所以我们可以利用 Session 事件构建 Companion 自己的事件流，而不需要复制整个 DSH Session 数据库。

### **6.2 第二层：DSH Client Plugin**

仓库：

`plugins/dsh-companion-client/`

职责：

- 在 DSH Web 和 Desktop 中显示角色状态。

- 展示最近记忆。

- 提供 Companion 设置入口。

- 显示当前环境状态。

- 提供打开独立桌宠窗口的入口。

这里不建议重写 DSH Sidebar 和 Conversation。

Whale Galgame 已经展示了如何接入 DSH 的角色界面，但我们应该只保留一个轻量入口，避免与其他插件争夺 UI 插槽。

### **6.3 第三层：DSH Tools Plugin**

仓库：

`plugins/dsh-companion-tools/`

让 DSH Agent 可以调用 Companion 能力。

例如：

| Tool                    | 功能           |
|-------------------------|----------------|
| `companion_recall`      | 查询角色记忆   |
| `companion_status`      | 查询关系和情绪 |
| `companion_reflect`     | 提交经历供反思 |
| `companion_speak`       | 让角色主动说话 |
| `companion_animate`     | 播放角色动作   |
| `companion_get_context` | 获取陪伴上下文 |

这样 DSH 的 Agent 可以主动与 Companion 协作。

例如，你让 DSH 完成一个项目，Agent 可以在结束后提交事件：

    任务完成
      ↓
    DSH Host Plugin
      ↓
    Companion Core
      ↓
    记忆提取
      ↓
    关系与情绪更新
      ↓
    角色主动反馈

### **6.4 如何与 dsh-pet 复用？**

我建议将 dsh-pet 的接口当成一种参考协议，而不是直接把它当成主桌宠。

它现有 API 已经有：

- `/state`：读取桌宠状态。

- `/chat`：发起对话。

- `/whisper`：生成碎碎念。

- `/anim`：播放动画。

- `/broadcast`：外部投递气泡。

- `/lock`：协调第三方演出。

- `/playback`：查询动画播放结果。

这些接口很适合作为 Avatar Controller 的设计参考。

但是，Live2D 是我们的主视觉，所以应该重新实现一个统一的 Avatar API，而不是同时保留 dsh-pet 的视频动画渲染引擎。

---

## **7. 跨平台实现策略**

你的选择是 Windows + macOS，所以必须从第一天就进行跨平台设计。

不能先把 Windows 版本做完，再想办法迁移到 macOS。

### **7.1 平台支持矩阵**

| 能力         | Windows                  | macOS            |
|--------------|--------------------------|------------------|
| 桌面窗口     | Electron                 | Electron         |
| Live2D       | PixiJS                   | PixiJS           |
| 透明置顶     | Electron                 | Electron         |
| 系统托盘     | Electron                 | Electron         |
| 前台应用监测 | Win32                    | NSWorkspace      |
| 屏幕截图     | Windows Graphics Capture | ScreenCaptureKit |
| 语音         | 可插拔引擎               | 可插拔引擎       |
| SQLite       | SQLite                   | SQLite           |
| DSH 接入     | Host Plugin              | Host Plugin      |

### **7.2 Windows 重点**

建议支持：

- Windows 10 及以上。

- 前台窗口监听。

- 应用进程识别。

- 空闲时间检测。

- 用户授权的屏幕捕获。

- 透明桌宠窗口。

- 开机启动和系统托盘。

系统层实现可以使用 Rust + Windows API。

### **7.3 macOS 重点**

需要处理：

- Screen Recording 权限。

- Accessibility 权限。

- 应用切换事件。

- 登录启动。

- App Sandbox 和签名公证。

- 多显示器与不同缩放比例。

尤其是屏幕监测：macOS 的屏幕录制权限需要由系统授权，不能将 Windows 的权限设计直接复制过去。

### **7.4 Live2D 跨平台**

这里建议使用相同的 Renderer 代码。

    Live2D Controller
           │
           ▼
    PixiJS Renderer
           │
           ▼
    Cubism SDK
           │
      ┌────┴────┐
      │         │
    Windows   macOS

这样角色表现逻辑不需要区分操作系统。

但需要单独测试：

- WebGL 上下文恢复。

- 多屏幕 DPI。

- 透明窗口合成。

- GPU 占用。

- 睡眠恢复。

- 窗口隐藏和恢复。

- 长时间运行的内存增长。

---

## **8. 主动陪伴的完整运行逻辑**

这是整个产品最能体现差异化的部分。

我建议设计一个独立的 Companion Life Loop。

它不是传统游戏循环，而是角色持续运行的认知循环。

                  ┌──────────────────┐
                  │   用户与电脑环境  │
                  └────────┬─────────┘
                           │
                           ▼
                  ┌──────────────────┐
                  │  Perception Core │
                  │  环境事件理解     │
                  └────────┬─────────┘
                           │
                           ▼
                  ┌──────────────────┐
                  │   Context Builder│
                  │  构建当前情境     │
                  └────────┬─────────┘
                           │
                           ▼
                  ┌──────────────────┐
                  │   Personality    │
                  │   + Memory       │
                  │   + Relationship │
                  │   + Emotion      │
                  └────────┬─────────┘
                           │
                           ▼
                  ┌──────────────────┐
                  │  Proactive Core  │
                  │  是否主动互动？  │
                  └────────┬─────────┘
                           │
                   ┌───────┴────────┐
                   │                │
                  是                否
                   │                │
                   ▼                ▼
             生成互动意图       继续观察
                   │
                   ▼
             Dialogue Core
                   │
                   ▼
             Visual Core
                   │
                   ▼
             用户与角色互动
                   │
                   ▼
             Memory Reflection
                   │
                   ▼
             角色持续成长

需要特别区分三个行为：

1.  角色在观察：获取当前环境，但不必说话。

2.  角色在思考：将事件与记忆、人格和关系联系起来。

3.  角色在行动：主动聊天、播放动作、提醒或者保持安静。

这三个状态不应该都调用大模型。

例如，窗口切换可以直接由规则处理；只有出现值得理解的复杂事件，才调用视觉模型或语言模型。

这样既降低运行成本，也减少无意义的主动发言。

## **9. 角色成长与人格演化机制**

我建议把它作为一个单独的认知系统设计，而不是简单依赖长期记忆。

真正的成长应该包含三个过程：

**经历 → 认知变化 → 行为变化。**

### **9.1 人格演化流程**

例如，用户连续几次在工作遇到问题时，都希望角色陪伴而不是直接给解决方案。

系统可以经历：

| 阶段     | 系统行为                           |
|----------|------------------------------------|
| 经历     | 记录用户遇到困难时的互动           |
| 记忆     | 记住用户偏好的陪伴方式             |
| 反思     | 形成用户更喜欢情绪支持的判断       |
| 人格认知 | 将其更新为长期社交认知             |
| 行为     | 下次遇到类似情况先询问是否需要帮助 |

这与传统的角色卡不同。

角色卡决定角色初始是什么样的人，成长系统决定角色经历事情之后变成什么样的人。

### **9.2 加入独立目标系统**

还建议给角色增加自己的目标（Goals）。

例如：

- 想了解你正在做的项目。

- 想学习某项技能。

- 想完成自己的日记。

- 想与你一起完成某个长期计划。

- 想改善某种关系状态。

目标应有：

    goal_id
    character_id
    description
    motivation
    priority
    status
    progress
    created_at
    updated_at

目标不需要预设剧情，也不需要强制玩家推进。

它是角色持续生活的内部状态。

不过，角色目标必须和实际可执行能力区分。它可以主动表达想法，但不能假装已经在用户不知情的情况下完成现实世界中的事情。

---

## **10. 成人互动系统的模块设计**

成人互动应该是 Relationship Core 和 Dialogue Core 的扩展能力，而不是一套独立的剧情游戏。

建议增加：

    services/companion-core/
    └── src/companion/
        └── intimacy/
            ├── boundaries.py
            ├── consent.py
            ├── intimacy_state.py
            ├── interaction_policy.py
            └── intimacy_memory.py

职责：

| 模块               | 功能                 |
|--------------------|----------------------|
| boundaries         | 用户与角色的互动边界 |
| consent            | 同意状态和撤回机制   |
| intimacy_state     | 亲密关系状态         |
| interaction_policy | 互动行为规则         |
| intimacy_memory    | 亲密经历的长期记忆   |

我建议将以下数据独立存储：

- 互动偏好。

- 允许和禁止的内容。

- 角色当前是否愿意进行亲密互动。

- 关系变化。

- 用户的明确同意和撤回。

- 重要亲密经历。

特别注意：角色的亲密程度不能被设计成用户购买或积累某种数值之后就自动解锁一切。

它仍然需要保留角色的独立意愿和边界。

成人模式关闭时，相关模块不参与对话上下文和主动行为决策。

---

## **11. 资源、授权和代码复用审查**

这一步非常重要。你选择了 hybrid，意味着可能需要直接复制或修改其他仓库的代码。

我检查了目前几个仓库的公开许可信息。

| 仓库                | 仓库许可证情况           | 复用建议             |
|---------------------|--------------------------|----------------------|
| DSH                 | MIT                      | 可以按许可证要求复用 |
| N.E.K.O.            | Apache 2.0               | 可以按许可证要求复用 |
| dsh-pet             | MIT                      | 可以复用代码         |
| Digital Sweet Heart | MIT                      | 可以复用代码         |
| Adult Tension       | 未发现仓库根目录 LICENSE | 暂不复制代码         |
| Whale Galgame       | 未发现仓库根目录 LICENSE | 暂不复制代码         |

这里需要区分：没有 LICENSE 不代表作者禁止所有使用，但意味着不能默认拥有修改、分发和商业使用的许可。

因此，Adult Tension 和 Whale Galgame 目前建议采取：

- 学习其公开架构。

- 根据功能需求重新实现。

- 如果需要复制源码，先取得作者明确授权。

另外，N.E.K.O. 的 Apache 2.0 许可证并不意味着它所依赖的所有资源也都是 Apache 2.0。

Live2D Cubism SDK、角色模型、语音和美术素材需要分别审核授权。尤其是 Cubism Core，N.E.K.O. 自己的开发文档也明确指出它是闭源组件，不能随意修改或反编译。

参考：

- [N.E.K.O. LICENSE](https://github.com/Project-N-E-K-O/N.E.K.O/blob/main/LICENSE)

- [N.E.K.O. Avatar Rendering Notes](https://github.com/Project-N-E-K-O/N.E.K.O/tree/main/.agent/skills/avatar-rendering)

- [dsh-pet LICENSE](https://github.com/PC2005-cloud/dsh-pet/blob/main/LICENSE)

- [Digital Sweet Heart LICENSE](https://github.com/dalintian/dsh-means-digital-sweet-heart/blob/main/LICENSE)

- [DSH LICENSE](https://github.com/deepseek-ai/deepseek-harness/blob/master/LICENSE)

### **11.1 一个特别值得注意的技术问题**

N.E.K.O. 的 Live2D 开发文档中有不少实际踩坑记录：

- 空闲状态需要真正停止不必要的动画帧请求，而不是简单降低 FPS。

- 全屏透明窗口的 WebGL 画布会增加 GPU 成本。

- Live2D 的待机动作与高优先级动作必须有不同的调度策略。

- 模型切换需要防止异步加载竞态。

- 不应该在多个页面中重复接管同一个全局渲染循环。

因此我建议你从第一版就实现 Avatar Performance Manager：

    Avatar Performance Manager
    ├── Frame Scheduler
    ├── Motion Scheduler
    ├── Expression Manager
    ├── Model Lifecycle
    ├── Idle Optimizer
    └── GPU Resource Manager

不要等角色越来越多、动画越来越复杂以后再处理性能问题。

---

## **12. 实施路线图**

你选择了 `complete`，所以我建议先确定全系统架构和模块契约，再分阶段交付。

下面是推荐的开发顺序。

## **开发里程碑**

以下是工程估算，不是现有项目的开发周期承诺。

1.  **M0：架构和工程基础**第一项

    预计 1–2 周

    - Monorepo 建立

    - TypeScript / Python 环境

    - 跨进程通信

    - 统一事件协议

    - SQLite 数据层

    - 数据库迁移机制

    - CI 和基础测试

    - DSH 插件最小接入

2.  **M1：人格、记忆、关系核心**

    预计 3–4 周

    - Personality Core

    - Memory Pipeline

    - 五层记忆

    - Relationship Core

    - Emotion Core

    - Dialogue Core

    - 自由角色创建

    - 记忆检索与纠错

    验收：角色能够跨会话记住经历，保持稳定人格，并根据经历改变认知。

3.  **M2：Live2D 桌面角色**

    预计 3–4 周

    - Electron 桌面窗口

    - PixiJS + Cubism

    - 模型加载

    - 表情和动作调度

    - 口型同步

    - 服装资源管理

    - 桌面拖动和交互

    - GPU 空闲优化

    验收：角色可以在桌面常驻，具有稳定的动画、表情和说话表现。

4.  **M3：环境感知**

    预计 2–4 周

    - Windows Provider

    - macOS Provider

    - 前台窗口监听

    - 进程识别

    - 截图权限

    - 屏幕内容理解

    - 环境事件分类

    - DSH 任务事件接入

    验收：两个操作系统都能输出统一格式的环境事件。

5.  **M4：主动行为与语音**

    预计 2–3 周

    - Proactive Core

    - 决策策略

    - 打扰控制

    - 话题去重

    - 语音输入

    - TTS

    - 角色主动动作

    验收：角色能够根据工作状态和共同记忆主动搭话，而不是随机定时发言。

6.  **M5：深度陪伴和完整交付**

    预计 2–4 周

    - 人格演化

    - 角色自主目标

    - 成人互动模块

    - 角色编辑器

    - 完整备份与恢复

    - 安装包

    - Windows / macOS 实机测试

    - 性能和稳定性测试

    验收：从安装、创建角色、长期使用到数据迁移，形成完整产品流程。

---

**总计估算**

# **14–21 周**

按一名有经验的全栈开发者为主要实施者、借助 AI 辅助开发估算。两至三人团队可并行缩短部分周期，但 Live2D、跨平台和系统集成仍有串行依赖。

### **12.1 哪些工作可以并行？**

建议这样安排：

| 工作流 A    | 工作流 B          |
|-------------|-------------------|
| 人格与记忆  | Live2D 渲染       |
| 关系与情绪  | Electron 桌面窗口 |
| 主动决策    | Windows 感知      |
| DSH Adapter | macOS 感知        |
| 记忆测试    | 服装与角色编辑器  |

前提是 M0 先确定接口协议。

否则两组开发者可能分别设计出不同的数据格式，后面又要花时间整合。

---

## **13. 质量验收标准**

不能仅以「能启动」「能聊天」「有立绘」作为完成标准。

我建议建立五组验收指标。

| 领域     | 验收指标                           |
|----------|------------------------------------|
| 人格     | 多轮对话后核心性格保持一致         |
| 记忆     | 跨会话正确召回共同经历             |
| 关系     | 相同事件不会重复结算关系变化       |
| 感知     | Windows/macOS 输出统一事件         |
| 主动行为 | 能正确区分值得搭话和应该安静的场景 |
| 视觉     | 角色动作、表情与语音同步           |
| 稳定性   | 服务重启后恢复角色和事件状态       |
| 数据     | 完整备份后可在另一台电脑恢复       |

建议另外设置几个具体测试场景：

**场景 A：长期记忆**

第一天告诉角色自己正在开发一个项目，第三天询问项目时，角色能够关联之前的对话。

**场景 B：人格成长**

反复发生某类共同经历后，角色的反应方式发生可追踪的变化，但核心人格保持稳定。

**场景 C：主动搭话**

打开 IDE、连续工作、遇到错误、完成任务，角色能做出不同的反应。

**场景 D：角色表现**

角色情绪变化能够同步映射到 Live2D 表情、动作和语音。

**场景 E：系统恢复**

强制结束程序并重启，记忆、关系、服装、角色状态和待处理事件不出现重复或丢失。

**场景 F：跨平台**

Windows 创建角色，在 macOS 恢复角色档案，能够保留记忆和人格，模型资源可以重新映射。

---

## **14. 最终架构决策记录（ADR）**

为了防止开发过程中不断改变方向，我建议先固定以下决策。

| 决策     | 最终方案                   |
|----------|----------------------------|
| 产品形态 | 独立 Companion 桌面应用    |
| DSH 定位 | Agent 后端和任务事件来源   |
| 桌面技术 | Electron                   |
| UI       | Vue 3                      |
| 角色渲染 | PixiJS + Live2D Cubism     |
| 后端     | Python FastAPI             |
| 数据库   | SQLite                     |
| 记忆     | 五层记忆 + 混合检索        |
| 关系     | 多维关系状态机             |
| 人格     | 版本化人格模型             |
| 情绪     | 连续情绪状态               |
| 主动行为 | 事件驱动决策引擎           |
| 环境感知 | Rust 原生适配层            |
| 通信     | 本地 WebSocket + Event Bus |
| 插件     | DSH Host / Client / Tools  |
| 成人互动 | 独立可配置模块             |
| 剧情系统 | 不作为核心依赖             |

### **14.1 还需要确定的两个工程问题**

这两个问题不影响当前架构，但会明显影响实际实现成本。

**第一，Live2D 模型来源。**

建议第一版采用已有的、获得合法使用授权的 Cubism 模型。先完成模型加载、动作调度和服装管理，再做模型编辑工具。不要一开始就自研 Live2D 制作工具。

**第二，LLM 运行模式。**

建议采用 Provider 抽象，允许 DSH、OpenAI 兼容 API 和本地模型切换。记忆和关系状态必须与具体模型无关。

---

## **15. 我的最终建议：先建立一个真正可开发的工程基线**

现在架构已经明确，下一步不应该继续增加概念模块，而是开始落地。

我建议第一轮开发直接创建以下六个基础交付物：

## **第一轮工程交付清单**

工程准备进度

## **0/6**

- [ ] 建立 dsh-companion Monorepo 和完整目录结构

- [ ] 编写 architecture.md，固定进程边界和模块职责

- [ ] 编写 event-contracts，定义所有核心事件 JSON Schema

- [ ] 实现 SQLite 初始 Schema 和数据库迁移

- [ ] 实现 Companion Core 最小运行框架及 WebSocket API

- [ ] 实现 DSH Host Plugin 最小连接和事件转发

**我的建议是把** `dsh-companion` **作为一个独立的新仓库，而不是 Fork N.E.K.O. 或者直接 Fork dsh-pet。**

原因很简单：

- N.E.K.O. 已经有自己的整体产品架构，直接 Fork 会继承大量你不需要的产品设计。

- dsh-pet 的核心是桌宠，而不是完整人格与认知系统。

- Adult Tension 和 Whale Galgame 的价值主要在关系和事件机制。

- DSH 本身已经有插件化架构，可以通过适配器连接，不需要修改核心运行时。

这样你拥有自己的产品架构、数据格式和扩展方向，同时保留成熟项目中值得复用的能力。

**最终希望实现的不是一个会聊天的 Live2D 桌宠，而是一个能持续观察、记忆、思考、行动和成长，并且拥有自己视觉形象的个人 AI 生命体。**

官方参考仓库：

1.  [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)

2.  [N.E.K.O.](https://github.com/Project-N-E-K-O/N.E.K.O)

3.  [dsh-pet](https://github.com/PC2005-cloud/dsh-pet)

4.  [dsh-whale-galgame](https://github.com/JAdpp/dsh-whale-galgame)

5.  [dsh-adult-tension](https://github.com/daha1216/dsh-adult-tension)

6.  [Digital Sweet Heart](https://github.com/dalintian/dsh-means-digital-sweet-heart)

这份方案可以作为后续建立 GitHub 项目的架构基线。下一步应当先落地 Monorepo、数据库、事件协议和 DSH 适配器，再并行开发人格记忆与 Live2D 两条主线。
