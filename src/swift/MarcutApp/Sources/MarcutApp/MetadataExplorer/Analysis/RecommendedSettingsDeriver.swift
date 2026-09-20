import Foundation

/// Turns an inventory into the settings change that would have removed what it
/// found: "scrub again, with these toggles on".
///
/// The rule is deliberately narrow and one-directional.
///
/// * Only `preserved` and `report_only` observations are acted on. Those are the
///   two actions that mean "this is still in the document"; `removed`/`replaced`/
///   `anonymized` already dealt with it, `not_present` never had it, and
///   `unsupported`/`failed` describe a parser outcome no setting can change.
/// * Only `medium` severity and above. A `low`/`info` observation turning a
///   setting on by itself would make the recommendation the None-preset-inverse
///   of every document, which is not a recommendation.
/// * It never turns a setting **off**. The user's own choices only ever get more
///   aggressive here, so accepting a recommendation can never quietly re-enable a
///   leak they had deliberately closed.
/// * `clean_sensitivity_labels` is excluded unless the caller opts in. Removing a
///   Microsoft Information Protection label strips the document's own
///   classification, which downstream DLP may be enforcing -- a policy decision,
///   not a privacy default (R4). It is reported separately so the confirmation
///   sheet can offer it as its own checkbox.
/// * An observation this build cannot turn into a setting change is reported as
///   `unmapped` rather than dropped: an inventory written by a newer engine than
///   this app mirrors would otherwise silently recommend nothing for it. That
///   covers both a `setting` name with no Swift mirror and a `severity` string this
///   build does not recognize, which decodes as `.unknown` and sorts *below*
///   `.info`, so the severity gate would quietly discard it (S6 review F3).
enum RecommendedSettingsDeriver {
    /// The minimum severity an observation needs before it may turn a setting on.
    static let minimumSeverity: InventorySeverity = .medium

    /// The one setting held back from the recommendation unless explicitly opted
    /// into (R4).
    static let optInOnlyKey = "clean_sensitivity_labels"

    struct Derivation {
        /// `base` with the recommended toggles turned on, and nothing turned off.
        var settings: MetadataCleaningSettings
        /// The Python setting names this recommendation would newly enable, in the
        /// order the inventory reported them (most severe first). A setting the
        /// base already has on is not listed: there is nothing to change.
        var enabledKeys: [String]
        /// Qualifying observations this build cannot turn into a setting change:
        /// their `setting` has no Swift mirror, or their `severity` decoded as
        /// `.unknown` so no severity gate can judge them (S6 review F3).
        var unmapped: [InventoryObservation]
        /// Qualifying observations that named the opt-in-only setting while it was
        /// not opted into. Non-empty means the sheet should offer the checkbox.
        var optInOnlyKeys: [String]

        var isEmpty: Bool {
            enabledKeys.isEmpty && optInOnlyKeys.isEmpty
        }

        /// The registry rows for `enabledKeys`, for a sheet that wants labels
        /// rather than Python names.
        var enabledFields: [MetadataSettingField] {
            enabledKeys.compactMap { MetadataCleaningSettings.field(forPythonKey: $0) }
        }
    }

    /// - Parameters:
    ///   - inventory: the report to read. Only its `observations` are used.
    ///   - base: the settings the recommendation starts from -- the user's current
    ///     ones, never a preset, so their own choices are the floor.
    ///   - includingSensitivityLabels: opt in to `clean_sensitivity_labels` (R4).
    static func derive(
        from inventory: MetadataInventory,
        base: MetadataCleaningSettings,
        includingSensitivityLabels: Bool = false
    ) -> Derivation {
        derive(
            from: inventory.observations,
            base: base,
            includingSensitivityLabels: includingSensitivityLabels
        )
    }

    static func derive(
        from observations: [InventoryObservation],
        base: MetadataCleaningSettings,
        includingSensitivityLabels: Bool = false
    ) -> Derivation {
        var settings = base
        var enabledKeys: [String] = []
        var optInOnly: [String] = []
        var unmapped: [InventoryObservation] = []
        var seenEnabled: Set<String> = []
        var seenOptIn: Set<String> = []

        for observation in observations {
            // Deliberately not `action.leavesDataInPlace`, which is the Overview's
            // wider "what remains" question and also covers `unsupported`/`failed`/
            // `introduced` -- outcomes no setting can change.
            guard observation.action == .preserved || observation.action == .reportOnly
            else { continue }

            // A severity string this build does not know decodes as `.unknown`, which
            // sorts after `.info` and so fails `>= minimumSeverity` -- the one case
            // where the gate discards a finding because the app is older than the
            // engine, not because the finding is minor. Report it as unmapped so the
            // sheet says the recommendation does not cover it (S6 review F3).
            guard observation.severity != .unknown else {
                unmapped.append(observation)
                continue
            }

            guard observation.severity >= minimumSeverity,
                  let key = observation.setting, !key.isEmpty
            else { continue }

            guard let field = MetadataCleaningSettings.field(forPythonKey: key) else {
                unmapped.append(observation)
                continue
            }

            if key == optInOnlyKey, !includingSensitivityLabels {
                if seenOptIn.insert(key).inserted {
                    optInOnly.append(key)
                }
                continue
            }

            // Already on: the scrub ran with it and the data survived anyway, or
            // this is an inspect-only report. Either way there is no toggle to
            // recommend, and listing it would make the sheet look like it was
            // about to change something it is not.
            guard !settings[keyPath: field.keyPath] else { continue }

            settings[keyPath: field.keyPath] = true
            if seenEnabled.insert(key).inserted {
                enabledKeys.append(key)
            }
        }

        return Derivation(
            settings: settings,
            enabledKeys: enabledKeys,
            unmapped: unmapped,
            optInOnlyKeys: optInOnly
        )
    }
}
