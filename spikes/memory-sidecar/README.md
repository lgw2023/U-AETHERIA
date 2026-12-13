# 本机候选检索对照

仅供 macOS 合成实验。脚本没有日用数据库入口。用项目的临时 Store 和模拟发现服务建立两组独立样本。每题另开空会话。比较现有检索候选、预算处理后的记忆投影、Mem0 原始前三名、逐项复核后仍获准的前三名。只把后两组当作排序诊断，不能直接用于对话。故意保留过期向量测试撤权和更正，实验结束后不复用索引。

用 Python 3.12 独立环境安装 mem0ai==2.2.1、onnxruntime==1.32.0、tokenizers==0.23.3、numpy==2.5.5 和 qdrant-client==1.20.1。从 Xenova/bge-small-zh-v1.5 修订 75c43b069aac4d136ba6bc1122f995fedcfd2781 取 tokenizer.json 和 onnx/model_quantized.onnx 平放在专用目录。脚本校验两个文件的 SHA-256。

在仓库根执行，三个路径都由测试者指定。临时目录应在外置盘，不指向任何现有资料库。

```sh
zsh spikes/memory-sidecar/run.zsh "$venv/bin/python" "$model_dir" "$scratch_parent" > "$results"
```

启动器清空环境，使用隔离 HOME，禁止网络和遥测。明确注入本地 ONNX 编码器并禁用语言模型，使用 infer=False 和本机 Qdrant。未安装 spaCy 和 fastembed 时会有警告，本实验不使用它们的分词、实体或 BM25 扩展。候选 ID 经私有映射绑定到入索引时的精确版本。所有原话都从当前 Store 的可用记录读取。当前实现只测排序和权限过滤，实际对话还需要处理歧义、阶段、关联来源、预算、派生历史和投递时的再次授权检查。测试脚本不调用投递。

每行 expected 为空表示应当不取。非空可按首位或前三命中统计，不能据前三包含目标就认定整组可以引用。baseline_ms 包含完整上下文构建，rank_ms 只含候选检索，gated_ms 含检索及重新检查。峰值内存包含整个测试进程。请勿以小样本估算长期规模。
