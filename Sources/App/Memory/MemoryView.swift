import SwiftUI
import VisionCore

/// Этап 2: долговровременная память — просмотр, поиск, ручное добавление, архивация.
/// Факты реально хранятся в SQLite и попадают в контекст модели чата.
struct MemoryView: View {
    @Environment(AppModel.self) private var app

    @State private var facts: [MemoryFact] = []
    @State private var searchQuery = ""
    @State private var mode: Mode = .active
    @State private var errorMessage: String?
    @State private var showAdd = false
    @State private var draftText = ""
    @State private var draftCategory: MemoryCategory = .fact
    @State private var confirmDelete: MemoryFact?

    enum Mode: String, CaseIterable {
        case active = "Активные"
        case archived = "Архив"
    }

    var body: some View {
        NavigationStack {
            Form {
                if let errorMessage {
                    Section {
                        Text(errorMessage)
                            .font(.footnote)
                            .foregroundStyle(DesignSystem.warning)
                    }
                }

                extractionSection
                searchSection
                listSection
            }
            .scrollContentBackground(.hidden)
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Память")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showAdd = true
                    } label: {
                        Image(systemName: "plus")
                    }
                }
            }
            .sheet(isPresented: $showAdd) { addForm }
            .confirmationDialog(
                "Удалить факт «\(confirmDelete?.text ?? "")»?",
                isPresented: Binding(
                    get: { confirmDelete != nil },
                    set: { if !$0 { confirmDelete = nil } }
                )
            ) {
                Button("Удалить", role: .destructive) {
                    if let fact = confirmDelete {
                        perform { try app.memory.delete(id: fact.id) }
                    }
                }
                Button("Отмена", role: .cancel) {}
            }
            .onAppear { reload() }
            .onChange(of: mode) { _, _ in reload() }
            .onChange(of: searchQuery) { _, _ in reload() }
        }
    }

    // MARK: - Секции

    private var extractionSection: some View {
        Section {
            Toggle("Извлекать факты автоматически", isOn: Binding(
                get: { app.settings.autoExtractMemory },
                set: { app.settings.autoExtractMemory = $0 }
            ))
        } header: {
            Text("Автоматическое извлечение")
        } footer: {
            Text("Каждые 3 ваших сообщения выбранная модель выделяет устойчивые факты (предпочтения, проекты, обстоятельства) и сохраняет их сюда. На локальной модели — бесплатно; у облачной — за счёт её бесплатного лимита. Факты добавляются в контекст ответов.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var searchSection: some View {
        Section {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass")
                    .foregroundStyle(DesignSystem.textSecondary)
                TextField("Поиск по памяти…", text: $searchQuery)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                if !searchQuery.isEmpty {
                    Button {
                        searchQuery = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                }
            }
            Picker("Показывать", selection: $mode) {
                ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var listSection: some View {
        Section {
            if visibleFacts.isEmpty {
                Text(emptyText)
                    .font(.subheadline)
                    .foregroundStyle(DesignSystem.textSecondary)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.vertical, 12)
            } else {
                ForEach(visibleFacts) { fact in
                    MemoryFactRow(fact: fact) {
                        perform { try app.memory.setArchived(!fact.archived, id: fact.id) }
                    } onDelete: {
                        confirmDelete = fact
                    }
                }
            }
        } header: {
            Text(headerText)
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Форма добавления

    private var addForm: some View {
        NavigationStack {
            Form {
                Section("Новый факт") {
                    TextField("Например: предпочитает короткие ответы", text: $draftText, axis: .vertical)
                        .lineLimit(3...6)
                    Picker("Категория", selection: $draftCategory) {
                        ForEach(MemoryCategory.allCases, id: \.self) { category in
                            Label(category.title, systemImage: category.systemImage).tag(category)
                        }
                    }
                }
                Section {
                    Text("Факт сразу попадёт в контекст чата.")
                        .font(.caption)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            .navigationTitle("Добавить в память")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Отмена") {
                        showAdd = false
                        draftText = ""
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Сохранить") {
                        let text = draftText
                        let category = draftCategory
                        perform {
                            try app.memory.add(text: text, category: category.rawValue)
                        }
                        draftText = ""
                        showAdd = false
                    }
                    .disabled(draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }

    // MARK: - Данные

    private var visibleFacts: [MemoryFact] {
        if mode == .archived {
            return facts.filter(\.archived)
        }
        return facts.filter { !$0.archived }
    }

    private var headerText: String {
        if !searchQuery.isEmpty { return "Результаты поиска" }
        return mode == .active ? "Сохранённые факты" : "Архив"
    }

    private var emptyText: String {
        if !searchQuery.isEmpty {
            return "Ничего не найдено по запросу «\(searchQuery)»."
        }
        return mode == .active
            ? "Пока фактов нет. Говорите о своих предпочтениях и проектах — или добавьте вручную кнопкой «+»."
            : "Архив пуст."
    }

    private func reload() {
        do {
            if searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                facts = try app.memory.facts(includeArchived: true)
            } else {
                facts = try app.memory.search(query: searchQuery)
            }
            errorMessage = nil
        } catch {
            errorMessage = "Не удалось прочитать память: \(error.localizedDescription)"
        }
    }

    private func perform(_ operation: () throws -> Void) {
        do {
            try operation()
            reload()
        } catch {
            errorMessage = "Не удалось изменить память: \(error.localizedDescription)"
        }
    }
}

// MARK: - Строка факта

private struct MemoryFactRow: View {
    let fact: MemoryFact
    let onToggleArchive: () -> Void
    let onDelete: () -> Void

    private var category: MemoryCategory {
        MemoryCategory(rawValue: fact.category) ?? .fact
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: category.systemImage)
                    .font(.caption)
                    .foregroundStyle(DesignSystem.accent)
                Text(category.title)
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(DesignSystem.textSecondary)
                if fact.archived {
                    Text("в архиве")
                        .font(.caption2)
                        .foregroundStyle(DesignSystem.textSecondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(DesignSystem.textSecondary.opacity(0.15), in: Capsule())
                }
                Spacer()
                Text(fact.createdAt.formatted(date: .abbreviated, time: .omitted))
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.textSecondary)
            }
            Text(fact.text)
                .font(.subheadline)
                .foregroundStyle(DesignSystem.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 2)
        .swipeActions(edge: .trailing) {
            Button(role: .destructive, action: onDelete) {
                Label("Удалить", systemImage: "trash")
            }
            Button(action: onToggleArchive) {
                Label(
                    fact.archived ? "Вернуть" : "В архив",
                    systemImage: fact.archived ? "arrow.uturn.backward" : "archivebox"
                )
            }
            .tint(DesignSystem.accent)
        }
    }
}
