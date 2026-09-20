import SwiftUI

/// The confirmation for "Scrub with Recommended Settings": exactly which toggles
/// the run would turn on, before it runs.
///
/// A recommendation that silently rewrote the user's settings and started a scrub
/// would be two surprises at once, so this sheet is the whole feature's honesty:
/// every setting it would enable is listed by its sheet label, the
/// sensitivity-label opt-in is its own checkbox (R4), and persisting the choice is
/// a third, off-by-default checkbox -- without it the run is a one-time override
/// and the saved settings are untouched.
struct RecommendedScrubSheet: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            content
            Divider()
            footer
        }
        .frame(width: 520, height: 520)
    }

    private var proposal: Binding<MetadataExplorerViewModel.RecommendedScrubProposal>? {
        guard viewModel.recommendedScrub != nil else { return nil }
        return Binding(
            get: { viewModel.recommendedScrub ?? .init(observations: [], base: .default) },
            set: { viewModel.recommendedScrub = $0 }
        )
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Scrub with Recommended Settings")
                .font(.title3.weight(.semibold))
            Text(
                "Derived from what this report found still in the document. "
                    + "Settings you already have on stay on; nothing is turned off."
            )
            .font(.callout)
            .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(20)
    }

    @ViewBuilder
    private var content: some View {
        if let proposal {
            let derivation = proposal.wrappedValue.derivation
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if derivation.enabledKeys.isEmpty {
                        Text("Nothing to change: every setting this report would recommend is already on.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("explorer.recommended.empty")
                    } else {
                        Text("Turns on \(derivation.enabledKeys.count) setting(s):")
                            .font(.callout.weight(.semibold))
                        ForEach(derivation.enabledFields) { field in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(field.label).font(.system(size: 13))
                                if !field.fieldDescription.isEmpty {
                                    Text(field.fieldDescription)
                                        .font(.system(size: 11))
                                        .foregroundStyle(.secondary)
                                }
                                if let warning = field.warning {
                                    Text(warning)
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundStyle(.orange)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }

                    if !proposal.wrappedValue.derivationMentionsSensitivityLabels {
                        EmptyView()
                    } else {
                        Divider()
                        Toggle(isOn: proposal.includeSensitivityLabels) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Also remove the sensitivity label")
                                Text(
                                    "Removing a Microsoft Information Protection label strips the document's "
                                        + "own classification, which your organization's policy may require."
                                )
                                .font(.system(size: 11))
                                .foregroundStyle(.orange)
                            }
                        }
                        .toggleStyle(.checkbox)
                        .accessibilityIdentifier("explorer.recommended.includeLabels")
                    }

                    if !derivation.unmapped.isEmpty {
                        Divider()
                        Text("\(derivation.unmapped.count) finding(s) this version cannot turn into a setting change.")
                            .font(.system(size: 11))
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("explorer.recommended.unmapped")
                    }
                }
                .padding(20)
            }
        } else {
            Spacer()
        }
    }

    @ViewBuilder
    private var footer: some View {
        if let proposal {
            VStack(alignment: .leading, spacing: 12) {
                Toggle("Save these as my settings", isOn: proposal.saveAsMySettings)
                    .toggleStyle(.checkbox)
                    .accessibilityIdentifier("explorer.recommended.persist")
                HStack {
                    Button("Cancel") {
                        viewModel.recommendedScrub = nil
                        dismiss()
                    }
                    .keyboardShortcut(.cancelAction)
                    Spacer()
                    Button("Scrub") {
                        viewModel.confirmRecommendedScrub()
                        dismiss()
                    }
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier("explorer.recommended.scrub")
                }
            }
            .padding(20)
        }
    }
}

extension MetadataExplorerViewModel.RecommendedScrubProposal {
    /// Whether the report found a sensitivity label at all -- the checkbox only
    /// makes sense when there is one to remove. Derived with the opt-in *off*, so
    /// checking the box does not make the box disappear.
    var derivationMentionsSensitivityLabels: Bool {
        if includeSensitivityLabels {
            return true
        }
        return !derivation.optInOnlyKeys.isEmpty
    }
}
