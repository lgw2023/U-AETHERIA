#if DEBUG && targetEnvironment(simulator)
    import AetheriaPreview
    import SwiftUI

    @MainActor
    struct CoreMemoryView: View {
        @ObservedObject var store: CoreSessionStore
        @ObservedObject var client: CoreMemoryClient
        @State private var candidates = true
        @State private var query = CoreMemoryQuery()
        @State private var confirmation: CoreMemoryCommand?
        private enum Field { case keyword, subject, draft }
        @FocusState private var editing: Field?
        @AccessibilityFocusState(for: .voiceOver) private var statusFocused: Bool

        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    GroupBox("所属角色") {
                        Text(store.state.displayName)
                        if let scope = client.scope {
                            Text(scope.characterID).font(.caption).textSelection(.enabled)
                        }
                    }
                    if let pending = client.pending {
                        GroupBox("待核对的审核") {
                            Text("原目标 " + pending.target)
                            Button("核对原请求") { Task { await client.recover() } }
                                .disabled(client.scope == nil || client.writing)
                                .accessibilityIdentifier("memory.recover")
                        }
                    } else {
                        VStack(alignment: .leading, spacing: 12) {
                            Picker("记忆列表", selection: $candidates) {
                                Text("待审候选").tag(true)
                                Text("有效记忆").tag(false)
                            }.pickerStyle(.segmented)
                            if !candidates {
                                TextField("关键词", text: $query.keyword).focused($editing, equals: .keyword)
                                Picker("类型", selection: $query.type) {
                                    Text("全部").tag(CoreMemoryKind?.none)
                                    ForEach(CoreMemoryKind.allCases, id: \.self) {
                                        Text($0.rawValue).tag(Optional($0))
                                    }
                                }
                                TextField(
                                    "主体 ID",
                                    text: Binding(
                                        get: { query.subject ?? "" }, set: { query.subject = $0.isEmpty ? nil : $0 }
                                    )
                                )
                                .focused($editing, equals: .subject).textInputAutocapitalization(.never)
                            }
                            Button(candidates ? "读取候选" : "检索有效记忆") { load() }
                                .accessibilityIdentifier("memory.refresh")
                                .disabled(client.scope == nil || client.writing)
                        }
                        if client.reading { ProgressView("正在核对") }
                        if !client.rows.isEmpty || client.permission != nil {
                            GroupBox(candidates ? "候选列表" : "检索结果") {
                                if client.rows.isEmpty { Text("没有符合条件的记忆") }
                                ForEach(client.rows) { row in
                                    Button {
                                        Task { await client.select(row) }
                                    } label: {
                                        VStack(alignment: .leading) {
                                            Text(row.content ?? "正文受限")
                                            Text("\(row.memoryType.rawValue) · v\(row.version)").font(.caption)
                                        }
                                    }.accessibilityIdentifier("memory.row." + row.id)
                                }
                                if client.next != nil { Button("下一页") { load(more: true) } }
                            }
                        }
                        if let row = client.selected { detail(row) }
                    }
                    if !client.message.isEmpty {
                        Text(client.message).accessibilityIdentifier("memory.status").accessibilityFocused(
                            $statusFocused)
                    }
                    if let trace = store.memoryTrace {
                        Text("本次记忆读取记录").accessibilityIdentifier("memory.trace")
                            .accessibilityValue((try? trace.json()) ?? "invalid")
                    }
                }.padding()
            }
            .buttonStyle(.bordered)
            .textFieldStyle(.roundedBorder)
            .navigationTitle("角色长期记忆")
            .onChange(of: candidates) { _, _ in
                confirmation = nil
                client.retire()
                load()
            }
            .onChange(of: query) { _, _ in
                confirmation = nil
                client.retire()
            }
            .onChange(of: store.bindingLease) { _, _ in confirmation = nil }
            .onChange(of: client.message) { _, value in statusFocused = !value.isEmpty }
            .onDisappear {
                confirmation = nil
                client.retire()
            }
            .scrollDismissesKeyboard(.interactively)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("收起键盘") { editing = nil }.accessibilityIdentifier("memory.keyboard")
                }
            }
            .alert(
                "确认" + label(confirmation?.action),
                isPresented: Binding(get: { confirmation != nil }, set: { if !$0 { confirmation = nil } }),
                presenting: confirmation
            ) { cmd in
                Button("确认" + label(cmd.action), role: cmd.action == .forget ? .destructive : nil) {
                    guard store.canStartMemoryWrite else { return }
                    Task { if store.canStartMemoryWrite { await client.confirm(cmd) } }
                }
                Button("取消", role: .cancel) {}
            } message: { cmd in
                if cmd.action == .forget {
                    Text("停止使用后，该记忆及受影响的来源将按 Core 的现有规则退出本机记忆检索和上下文使用。原始聊天记录仍然保留。")
                } else {
                    Text("版本 \(cmd.version)\n" + (cmd.content ?? client.selected?.content ?? "正文受限"))
                }
            }
        }

        @ViewBuilder private func detail(_ row: CoreMemoryRow) -> some View {
            GroupBox("版本 \(row.version) · \(row.memoryType.rawValue)") {
                Text(row.content ?? "正文受限")
                    .accessibilityIdentifier("memory.detail.content")
                Text("主体 " + (row.subjectActorId ?? "尚未确定"))
                ForEach(row.blocks ?? [], id: \.self) { Text("阻断原因 " + $0) }
                ForEach(Array((row.conflicts ?? []).enumerated()), id: \.offset) { _, conflict in
                    Text("冲突 " + conflict.kind + " · " + (conflict.memoryId ?? conflict.candidateId ?? ""))
                }
                Button("查看来源证据") { Task { await client.evidence() } }
                    .disabled(row.content == nil || client.reading).accessibilityIdentifier("memory.evidence")
                ForEach(client.sources) { source in
                    VStack(alignment: .leading) {
                        Text("会话 " + source.conversationId)
                        Text("消息 #\(source.historySeq) · \(source.sourceKind) · \(source.actorId)")
                        if let quote = source.quote { Text(quote) }
                    }.font(.callout)
                }
                if client.nextSource != nil {
                    Button("下一页来源") { Task { await client.evidence(more: true) } }.accessibilityIdentifier(
                        "memory.moreSources")
                }
            }
            GroupBox("人工审核") {
                if row.content != nil {
                    TextField("编辑文字", text: $client.draft, axis: .vertical)
                        .focused($editing, equals: .draft).accessibilityIdentifier("memory.draft")
                    Button("清空编辑文字") {
                        client.draft = ""
                        editing = .draft
                    }
                    .disabled(client.draft.isEmpty).accessibilityIdentifier("memory.clearDraft")
                }
                ForEach(row.candidate ? [.accept, .reject, .edit, .update] : [.correct, .forget], id: \.self) {
                    (action: CoreMemoryAction) in
                    Button(label(action)) {
                        editing = nil
                        confirmation = try? client.prepare(action)
                    }.disabled(!store.canStartMemoryWrite || !client.canPrepare(action))
                        .accessibilityIdentifier("memory.action." + action.rawValue)
                }
            }
        }

        private func load(more: Bool = false) {
            editing = nil
            Task { await client.list(candidates: candidates, query: query, more: more) }
        }

        private func label(_ action: CoreMemoryAction?) -> String {
            switch action {
            case .accept: return "接受"
            case .edit: return "保存候选编辑"
            case .reject: return "拒绝"
            case .update: return "更新同题记忆"
            case .correct: return "纠正记忆"
            case .forget: return "停止使用"
            case nil: return "审核"
            }
        }
    }
#endif
