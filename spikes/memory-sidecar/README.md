# 本机候选检索对照

仅供 macOS 合成实验。脚本没有日用数据库入口。用项目的临时 Store 和模拟发现服务建立三组独立样本。每题另开空会话。比较现有检索候选、预算处理后的记忆投影、Mem0 原始前三名、逐项复核后仍获准的前三名。只把后两组当作排序诊断，不能直接用于对话。故意保留过期向量测试撤权和更正，实验结束后不复用索引。

用 Python 3.12 独立环境安装 mem0ai==2.2.1、onnxruntime==1.32.0、tokenizers==0.23.3、numpy==2.5.5 和 qdrant-client==1.20.1。从 Xenova/bge-small-zh-v1.5 修订 75c43b069aac4d136ba6bc1122f995fedcfd2781 取 tokenizer.json 和 onnx/model_quantized.onnx 平放在专用目录。脚本校验两个文件的 SHA-256。

在仓库根执行，三个路径都由测试者指定。临时目录应在外置盘，不指向任何现有资料库。

```sh
zsh spikes/memory-sidecar/run.zsh "$venv/bin/python" "$model_dir" "$scratch_parent" > "$results"
```

启动器清空环境，使用隔离 HOME，禁止网络和遥测。明确注入本地 ONNX 编码器并禁用语言模型，使用 infer=False 和本机 Qdrant。未安装 spaCy 和 fastembed 时会有警告，本实验不使用它们的分词、实体或 BM25 扩展。候选 ID 经私有映射绑定到入索引时的精确版本。所有原话都从当前 Store 的可用记录读取。基础对照测排序和权限过滤，实际对话还需要处理歧义、阶段、关联来源、预算、派生历史和投递时的再次授权检查。测试脚本不调用投递。

每行 expected 为空表示应当不取。非空可按首位或前三命中统计，不能据前三包含目标就认定整组可以引用。baseline_ms 包含完整上下文构建，rank_ms 只含候选检索，gated_ms 含检索及重新检查。峰值内存包含整个测试进程。请勿以小样本估算长期规模。

## A71 拒取对照

旧两库 40 题之外，reserved.py 提供第三个合成库及 22 题。另有 5 题 stress 检查共用字导致的错配。仅第三库申请 8 次模拟发现，按条独立审核及授权。selected 是在 checked 之后按本地可用原话核对的零至一个 ID。只匹配部分明确的物件、意愿、缺席及其原因。候选之外仍有兼容原话时也放弃，不把撤权后的下一名当成答案。无向量分数阈值。词形、称谓、同名及动作先后仍会误判。实验对小库做全量歧义排查，不能外推到更大的库。

selective_ms 包含检索、许可和相关性检查。rechecked_ms 另计再次读取当前版本。sources 只在实验结果中列出栖光库内当时可用的合成对照原话。outbound 恒为空，脚本没有聊天投递入口，未模拟最后一刻出站。保留本地隔离，不能以此决定自动引用。

## A72 同名与动作方向

transfer.py 新增第四个独立合成库，含 4 条来源、14 题。给同名人物分配不同关系与动作，反转多人行动顺序，撤回其中一条后继续询问。按称谓、动作和宾语一起核对。多人动作要求文本中存在同向的连续关系。对不支持的语序和省略形式仍会漏取。首次结果与修正后同题复测应分开报告，保留原 67 题对照。

## A73 省略称谓和原因改述

contrast.py 增加第五个隔离库。省略称谓时，仍须由姓名、谓词、宾语和物件在完整可用集里唯一定位。顺序明确的多人动作保持方向。对无人物的简短原因和名称展开，用同一个本地编码器另比短语，相似度只在有字面锚点时参与判断。0.70 和 0.80 为实验阈值，未经大库校准。重查必须返回相同的整个可用集。embeddings 包含额外短语编码，缓存只在隔离进程内存在。拒取和误匹配需要分别审阅，不能把候选投给聊天。

## A74 描述与类别

descriptive.py 是第六个独立库，共 6 条合成来源、19 题。量词、前置属性和物件类别分别比对，短语相似度只用于有明确属性的物件和已核实阶段与时间的活动泛称。整句的向量排名无法解决同类不同物件、相邻展览和方向相反的行动。0.63 与 0.75 是本地小样本实验值，未校准。近义词可能与同类但不同的物件混淆。保留多项相容时的拒取与二次授权核对。所有结果仅供离线分析。

attribution.py 第七库独立首测在第六库调试之后冻结。首次出现同名错配和关系冲突仍取回。现在直接从来源取出姓名前的关系，检查完整施事和动作宾语。无明确施事的反向问题只在事件与行动紧邻时接受省略的本人。首测后该库纳入回归。缩略物名仍可能漏检。

## A75 物件简称

新增 abbreviations.py 第八库。完整名称没有匹配时，尝试用当前获准集合里的同类物件解释简称。保留量词、区分属性和类别尾字，要求有另一条不同属性的同类证据。同简称在可用集合有歧义则放弃。展开后仍须通过原来的语义条件、排序和二次授权校验。此假设只适用于短描述，不应用为通用同义词或稳定身份，撤权后不保留别名表。

### 追加的顺序对照

本地实验分支保留前 151 题，追加 21 道迁移题与 11 道新题。生成结果后分别核对
`independent` 和 `fresh` 的 expected、selected 与 excluded。脚本正常退出只代表
执行完成。逆序片段用于保守拒取，不能据此肯定人物身份或动作方向。正确的转述
也可能调换顺序。该原型没有接入应用。

### A76 isolated role and phase comparison

Run the same sandboxed command with a fresh scratch parent. The three new libraries
contain 25, 12 and 10 synthetic probes. Inspect both abstentions and incorrect
selections. Source-bound matching covers a limited subset of fronting and
explicit reasons. Resultative complements are retained, even at a recall cost.
The added fixtures are developer-authored. No service integration or delivery.

### A77 isolated comparison

The relay and crossing fixtures exercise explicit participants, omitted
speakers and directed actions. The first library was used for development.
The second ran after freezing the selector. Directional 去 is accepted only
at an aligned inner action with both participants intact. Fronted patients
are resolved before the direct form. No application integration.

### A78 isolated comparison

The intended and handover fixtures separate a prior obligation from a later
absence. Keep the inner verb and ordered participants when resolving a
reason. Test kinship, namesakes and object fronting on the second library
after freezing the selector. All cases are authored locally. No routing
into conversation, persistent memory or delivery.

### A79 isolated comparison

Resolve the patient and the inner predicate before comparing the full
reason for missing an event. A causal question can change word order
without reversing participants. Retrieval of the original explanation
does not establish completion of the inner action. The pottery cases
were used in development. The play reading set was written after freezing
the selector. Both are synthetic and use the same offline harness.
