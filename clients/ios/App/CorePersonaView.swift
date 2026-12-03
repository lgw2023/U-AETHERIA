#if DEBUG && targetEnvironment(simulator)
    import AetheriaPreview
    import SwiftUI

    @MainActor
    struct CorePersonaView: View {
        @ObservedObject var store: CoreSessionStore
        @ObservedObject var client: CorePersonaClient
        @State private var sourceVersion: Int?
        @State private var pane = 0
        @State private var fieldID: String?
        @State private var group = "trait"
        @State private var confirmation: PersonaCommand?
        private enum Input { case value, scene }
        @FocusState private var editing: Input?
        @AccessibilityFocusState private var statusFocus: Bool

        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Section(store.state.displayName) {
                        if let current = client.current { Text("当前人格版本 \(current.version)") }
                        if let scope = client.scope { Text(scope.characterID).font(.caption) }
                    }
                    if let pending = client.pending {
                        Section("待核对的人工操作") {
                            Text("\(label(pending.change)) · 原版本 \(pending.stamp.personaVersion)")
                            Button("核对原请求") { Task { await client.recover() } }
                                .disabled(client.writing || client.scope == nil).accessibilityIdentifier(
                                    "persona.recover")
                        }
                    } else {
                        Button("刷新人格") { Task { await load() } }.accessibilityIdentifier("persona.refresh")
                        Picker("人格管理", selection: $pane) {
                            Text("当前人格").tag(0)
                            Text("成长建议").tag(1)
                            Text("版本历史").tag(2)
                        }.pickerStyle(.segmented)
                        if let doc = client.current {
                            switch pane {
                            case 0: fields(doc)
                            case 1: suggestions
                            default: versions
                            }
                        }
                    }
                    if client.reading || client.writing { ProgressView("正在核对") }
                    if !client.message.isEmpty {
                        Text(client.message).accessibilityIdentifier("persona.status").accessibilityFocused(
                            $statusFocus)
                    }
                    if let trace = store.personaTrace {
                        Text("本次人格读取记录").accessibilityIdentifier("persona.trace").accessibilityValue(
                            (try? trace.json()) ?? "invalid")
                    }
                }
                .padding()
            }
            .buttonStyle(.bordered)
            .textFieldStyle(.roundedBorder)
            .navigationTitle("角色人格")
            .scrollDismissesKeyboard(.interactively)
            .task(id: client.scope) { if client.scope != nil && client.pending == nil { await load() } }
            .onChange(of: pane) { _, _ in
                confirmation = nil
                Task { await load() }
            }
            .onChange(of: client.message) { _, value in statusFocus = !value.isEmpty }
            .onDisappear {
                confirmation = nil
                client.retire()
            }
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("收起键盘") { editing = nil }.accessibilityIdentifier("persona.keyboard")
                }
            }
            .alert(
                "确认人格修改",
                isPresented: Binding(get: { confirmation != nil }, set: { if !$0 { confirmation = nil } }),
                presenting: confirmation
            ) { cmd in
                Button("确认" + label(cmd.change)) {
                    Task { if store.canStartPersonaWrite { await client.confirm(cmd) } }
                }
                Button("取消", role: .cancel) {}
            } message: { cmd in
                Text("\(label(cmd.change)) · 人格版本 \(cmd.stamp.personaVersion)\n\(description(cmd.change))")
            }
        }

        private func load() async {
            await client.refresh()
            if pane == 1 { await client.listCandidates() }
            if pane == 2 {
                await client.listVersions()
                if let version = sourceVersion {
                    sourceVersion = nil
                    await client.preview(version)
                }
            }
        }

        private func value(_ v: PersonaValue?) -> String {
            v.map { "\($0.value)（\($0.scene)）" } ?? "未设置"
        }

        private func label(_ change: PersonaChange) -> String {
            switch change {
            case .edit(_, nil): "清除字段"
            case .edit: "保存字段"
            case .lock(_, let locked): locked ? "锁定字段" : "解锁字段"
            case .pause(let paused): paused ? "暂停自动成长" : "恢复自动成长"
            case .rollback: "回滚为新版本"
            case .accept: "接受建议"
            case .editCandidate: "保存候选编辑"
            case .reject: "拒绝建议"
            }
        }

        private func description(_ change: PersonaChange) -> String {
            switch change {
            case .edit(let id, let v): "\(id) → \(value(v))"
            case .lock(let id, _): id
            case .pause: "仅变更人格自动成长，其他后台调度按原设置运行。"
            case .rollback(let v): "从版本 \(v) 当前仍有效的字段创建新版本。"
            case .accept, .reject: client.candidate?.fieldId ?? ""
            case .editCandidate(_, _, let v): value(v)
            }
        }

        private func action(_ change: PersonaChange, enabled: Bool = true) -> some View {
            Button(label(change)) {
                editing = nil
                confirmation = client.prepare(change)
            }
            .disabled(!enabled || !store.canStartPersonaWrite || client.reading)
            .accessibilityIdentifier("persona.action." + change.action)
        }

        private var draft: PersonaValue {
            PersonaValue(value: client.draftValue, scene: client.draftScene)
        }

        @ViewBuilder private var editor: some View {
            TextField("字段值", text: $client.draftValue, axis: .vertical).focused($editing, equals: .value)
                .accessibilityIdentifier("persona.value")
            TextField("适用场景", text: $client.draftScene, axis: .vertical).focused($editing, equals: .scene)
                .accessibilityIdentifier("persona.scene")
            if !draft.valid { Text("请填写值和场景，并控制在 Core 的 240 字节 JSON 限额内。").font(.caption) }
        }

        @ViewBuilder private func fields(_ doc: PersonaDocument) -> some View {
            let groups = ["identity": "身份", "core": "核心人格", "trait": "特质", "dynamic": "动态", "relationship": "关系"]
            Picker("字段分组", selection: $group) {
                ForEach(["identity", "core", "trait", "dynamic", "relationship"], id: \.self) {
                    Text(groups[$0] ?? $0).tag($0)
                }
            }.pickerStyle(.menu).accessibilityIdentifier("persona.group")
            let rows = doc.fieldSchema.filter { $0.fieldGroup == group }
            ForEach(rows) { field in
                Button {
                    editing = nil
                    fieldID = field.id
                    client.beginDraft(target: field.id, value: doc.fields[field.id])
                } label: {
                    VStack(alignment: .leading) {
                        Text(field.id).font(.headline)
                        Text(value(doc.fields[field.id])).font(.body)
                    }
                }.accessibilityIdentifier("persona.field." + field.id)
            }
            if let field = rows.first(where: { $0.id == fieldID }) {
                Section(field.id) {
                    Text("当前值 " + value(doc.fields[field.id]))
                    Text("\(field.mutability) · \(field.locked ? "已锁定" : "未锁定")")
                    if let origin = doc.fieldOrigins[field.id] {
                        Button("查看来源版本 \(origin)") {
                            sourceVersion = origin
                            pane = 2
                        }
                    }
                    if field.editable && client.draftTarget == field.id {
                        editor
                        action(.edit(field.id, draft), enabled: draft.valid)
                        Button("清除字段") { confirmation = client.prepare(.edit(field.id, nil)) }
                            .disabled(!store.canStartPersonaWrite || doc.fields[field.id] == nil)
                            .accessibilityIdentifier("persona.clear")
                        action(.lock(field.id, !field.locked))
                    }
                }
            }
            Section("自动成长") {
                Text(doc.paused ? "已暂停" : "已启用").accessibilityIdentifier("persona.paused")
                action(.pause(!doc.paused))
                Text("此设置仅控制人格自动成长。锁定字段仍可由你手工编辑。").font(.footnote)
            }
        }

        @ViewBuilder private var suggestions: some View {
            Section("待审核建议") {
                if client.candidates.isEmpty { Text("本页没有待审核建议") }
                ForEach(client.candidates) { row in
                    Button("\(row.fieldId) · 候选版本 \(row.version)") { Task { await client.inspect(row.id) } }
                        .accessibilityIdentifier("persona.candidate." + row.id)
                }
                if client.nextCandidates != nil {
                    Button("下一页建议") { Task { await client.listCandidates(more: true) } }
                        .accessibilityIdentifier("persona.moreCandidates")
                }
            }
            if let row = client.candidate {
                Section("建议详情") {
                    Text("基于人格版本 \(row.basePersonaVersion) · \(row.extractor)")
                    Text("修改前 " + value(row.before))
                    Text("建议值 " + value(row.after))
                    if let reason = row.reason { Text(reason) }
                    ForEach(row.evidenceRefs ?? []) { ref in
                        VStack(alignment: .leading) {
                            if let number = ref.previewNumber {
                                Text("送审来源 \(number) · \(ref.modelCited == true ? "模型已引用" : "模型未引用")")
                            }
                            Text("会话 \(ref.conversationId) · 来源 \(ref.sourceEventId)")
                            Text("记忆 \(ref.memoryId) · v\(ref.memoryVersion)")
                            if let quote = ref.quote { Text("原文 " + quote) }
                            if let content = ref.content { Text("审核内容 " + content) }
                        }.font(.callout)
                    }
                    if row.status == "pending" && row.after != nil {
                        editor
                        action(.editCandidate(row.id, row.version, draft), enabled: draft.valid && !row.locked)
                        action(.accept(row.id, row.version), enabled: !row.locked)
                        action(.reject(row.id, row.version))
                        Text("接受仅更新本地人格。模型外发许可单独管理。").font(.caption)
                    }
                }
            }
        }

        @ViewBuilder private var versions: some View {
            Section("人格版本") {
                ForEach(client.versions) { row in
                    Button("版本 \(row.version) · \(row.action)") { Task { await client.preview(row.version) } }
                        .accessibilityIdentifier("persona.version.\(row.version)")
                }
                if client.nextVersions != nil {
                    Button("下一页版本") { Task { await client.listVersions(more: true) } }
                }
            }
            if let doc = client.history {
                Section("版本 \(doc.version) · 当前有效字段") {
                    if doc.fields.isEmpty { Text("没有有效字段") }
                    ForEach(doc.fields.keys.sorted(), id: \.self) { key in
                        Text("\(key) · \(value(doc.fields[key])) · 来源 v\(doc.fieldOrigins[key] ?? doc.version)")
                    }
                    if let source = doc.restoredFrom { Text("回滚来源版本 \(source)") }
                    ForEach(doc.fieldChanges ?? [], id: \.fieldId) { diff in
                        Text("\(diff.fieldId) · \(value(diff.before)) → \(value(diff.after))")
                    }
                    if let reason = doc.reason { Text(reason) }
                    if doc.version != client.current?.version { action(.rollback(doc.version)) }
                }
            }
        }
    }
#endif
