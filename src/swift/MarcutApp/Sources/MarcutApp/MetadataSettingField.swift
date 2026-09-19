import Foundation

/// One `MetadataCleaningSettings` field, described well enough to move between the
/// Python contract, the Swift model and the settings sheet without a second
/// hand-maintained table.
///
/// `anchorID` is the accessibility identifier `MetadataGroupView` already assigns to
/// that field's toggle (`metadata.<group>.item.<label>`), so "jump to setting" can
/// scroll to a row the sheet has always identified this way rather than requiring a
/// new identifier scheme.
struct MetadataSettingField: Identifiable, Hashable {
    /// The authoritative Python field name (`clean_author`), which is what the
    /// inventory's `observation.setting` carries.
    let pythonKey: String
    /// The Swift `CodingKeys` case (`cleanAuthor`).
    let codingKey: String
    let keyPath: WritableKeyPath<MetadataCleaningSettings, Bool>
    /// The sheet group this field renders in (`MetadataGroupView.groupKey`).
    let group: String
    /// The sheet's visible label for this field.
    let label: String

    var id: String {
        pythonKey
    }

    var anchorID: String {
        "metadata.\(group).item.\(label)"
    }

    static func == (lhs: MetadataSettingField, rhs: MetadataSettingField) -> Bool {
        lhs.pythonKey == rhs.pythonKey
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(pythonKey)
    }
}

extension MetadataCleaningSettings {
    /// Every setting the sheet renders, in sheet order.
    ///
    /// 71 entries -- one per Python `MetadataCleaningSettings` field Swift mirrors.
    /// The 72nd `CodingKeys` case, `cleanReviewComments`, is deliberately absent: it
    /// is a Swift-only legacy convenience key that sets both review-comment flags at
    /// once and has no Python field and no sheet row (`tests/test_settings_swift_parity.py`
    /// records it as `SWIFT_ONLY_KEYS`).
    ///
    /// Python's phases run ahead of Swift's, so an inventory can name a setting this
    /// registry does not have yet (`normalize_container` and
    /// `anonymize_revision_authors` land in S6). `field(forPythonKey:)` returns nil
    /// for those and the explorer shows "setting not available in this version"
    /// rather than pretending the jump worked.
    static let fieldRegistry: [MetadataSettingField] = [
        MetadataSettingField(
            pythonKey: "clean_company",
            codingKey: "cleanCompany",
            keyPath: \.cleanCompany,
            group: "appProperties",
            label: "Company"
        ),
        MetadataSettingField(
            pythonKey: "clean_manager",
            codingKey: "cleanManager",
            keyPath: \.cleanManager,
            group: "appProperties",
            label: "Manager"
        ),
        MetadataSettingField(
            pythonKey: "clean_total_editing_time",
            codingKey: "cleanTotalEditingTime",
            keyPath: \.cleanTotalEditingTime,
            group: "appProperties",
            label: "Total Editing Time"
        ),
        MetadataSettingField(
            pythonKey: "clean_application",
            codingKey: "cleanApplication",
            keyPath: \.cleanApplication,
            group: "appProperties",
            label: "Application"
        ),
        MetadataSettingField(
            pythonKey: "clean_app_version",
            codingKey: "cleanAppVersion",
            keyPath: \.cleanAppVersion,
            group: "appProperties",
            label: "App Version"
        ),
        MetadataSettingField(
            pythonKey: "clean_template",
            codingKey: "cleanTemplate",
            keyPath: \.cleanTemplate,
            group: "appProperties",
            label: "Template"
        ),
        MetadataSettingField(
            pythonKey: "clean_hyperlink_base",
            codingKey: "cleanHyperlinkBase",
            keyPath: \.cleanHyperlinkBase,
            group: "appProperties",
            label: "Hyperlink Base"
        ),
        MetadataSettingField(
            pythonKey: "clean_statistics",
            codingKey: "cleanStatistics",
            keyPath: \.cleanStatistics,
            group: "appProperties",
            label: "Document Statistics"
        ),
        MetadataSettingField(
            pythonKey: "clean_doc_security",
            codingKey: "cleanDocSecurity",
            keyPath: \.cleanDocSecurity,
            group: "appProperties",
            label: "Document Security"
        ),
        MetadataSettingField(
            pythonKey: "clean_scale_crop",
            codingKey: "cleanScaleCrop",
            keyPath: \.cleanScaleCrop,
            group: "appProperties",
            label: "Thumbnail Settings"
        ),
        MetadataSettingField(
            pythonKey: "clean_shared_doc",
            codingKey: "cleanSharedDoc",
            keyPath: \.cleanSharedDoc,
            group: "appProperties",
            label: "Shared Document Flag"
        ),
        MetadataSettingField(
            pythonKey: "clean_links_up_to_date",
            codingKey: "cleanLinksUpToDate",
            keyPath: \.cleanLinksUpToDate,
            group: "appProperties",
            label: "Links Up-to-Date Flag"
        ),
        MetadataSettingField(
            pythonKey: "clean_hyperlinks_changed",
            codingKey: "cleanHyperlinksChanged",
            keyPath: \.cleanHyperlinksChanged,
            group: "appProperties",
            label: "Hyperlinks Changed Flag"
        ),
        MetadataSettingField(
            pythonKey: "clean_author",
            codingKey: "cleanAuthor",
            keyPath: \.cleanAuthor,
            group: "coreProperties",
            label: "Author"
        ),
        MetadataSettingField(
            pythonKey: "clean_last_modified_by",
            codingKey: "cleanLastModifiedBy",
            keyPath: \.cleanLastModifiedBy,
            group: "coreProperties",
            label: "Last Modified By"
        ),
        MetadataSettingField(
            pythonKey: "clean_title",
            codingKey: "cleanTitle",
            keyPath: \.cleanTitle,
            group: "coreProperties",
            label: "Title"
        ),
        MetadataSettingField(
            pythonKey: "clean_subject",
            codingKey: "cleanSubject",
            keyPath: \.cleanSubject,
            group: "coreProperties",
            label: "Subject"
        ),
        MetadataSettingField(
            pythonKey: "clean_keywords",
            codingKey: "cleanKeywords",
            keyPath: \.cleanKeywords,
            group: "coreProperties",
            label: "Keywords"
        ),
        MetadataSettingField(
            pythonKey: "clean_comments",
            codingKey: "cleanComments",
            keyPath: \.cleanComments,
            group: "coreProperties",
            label: "Comments"
        ),
        MetadataSettingField(
            pythonKey: "clean_category",
            codingKey: "cleanCategory",
            keyPath: \.cleanCategory,
            group: "coreProperties",
            label: "Category"
        ),
        MetadataSettingField(
            pythonKey: "clean_content_status",
            codingKey: "cleanContentStatus",
            keyPath: \.cleanContentStatus,
            group: "coreProperties",
            label: "Content Status"
        ),
        MetadataSettingField(
            pythonKey: "clean_created_date",
            codingKey: "cleanCreatedDate",
            keyPath: \.cleanCreatedDate,
            group: "coreProperties",
            label: "Created Date"
        ),
        MetadataSettingField(
            pythonKey: "clean_modified_date",
            codingKey: "cleanModifiedDate",
            keyPath: \.cleanModifiedDate,
            group: "coreProperties",
            label: "Modified Date"
        ),
        MetadataSettingField(
            pythonKey: "clean_last_printed",
            codingKey: "cleanLastPrinted",
            keyPath: \.cleanLastPrinted,
            group: "coreProperties",
            label: "Last Printed"
        ),
        MetadataSettingField(
            pythonKey: "clean_revision_number",
            codingKey: "cleanRevisionNumber",
            keyPath: \.cleanRevisionNumber,
            group: "coreProperties",
            label: "Revision Number"
        ),
        MetadataSettingField(
            pythonKey: "clean_identifier",
            codingKey: "cleanIdentifier",
            keyPath: \.cleanIdentifier,
            group: "coreProperties",
            label: "Identifier"
        ),
        MetadataSettingField(
            pythonKey: "clean_language",
            codingKey: "cleanLanguage",
            keyPath: \.cleanLanguage,
            group: "coreProperties",
            label: "Language"
        ),
        MetadataSettingField(
            pythonKey: "clean_version",
            codingKey: "cleanVersion",
            keyPath: \.cleanVersion,
            group: "coreProperties",
            label: "Version"
        ),
        MetadataSettingField(
            pythonKey: "clean_custom_properties",
            codingKey: "cleanCustomProperties",
            keyPath: \.cleanCustomProperties,
            group: "customProperties",
            label: "Custom Properties & Custom XML"
        ),
        MetadataSettingField(
            pythonKey: "clean_review_comments_visible",
            codingKey: "cleanReviewCommentsVisible",
            keyPath: \.cleanReviewCommentsVisible,
            group: "documentStructure",
            label: "Visible Review Comments"
        ),
        MetadataSettingField(
            pythonKey: "clean_review_comments_hidden",
            codingKey: "cleanReviewCommentsHidden",
            keyPath: \.cleanReviewCommentsHidden,
            group: "documentStructure",
            label: "Hidden/Resolved Review Comments"
        ),
        MetadataSettingField(
            pythonKey: "clean_track_changes",
            codingKey: "cleanTrackChanges",
            keyPath: \.cleanTrackChanges,
            group: "documentStructure",
            label: "Track Changes"
        ),
        MetadataSettingField(
            pythonKey: "clean_rsids",
            codingKey: "cleanRSIDs",
            keyPath: \.cleanRSIDs,
            group: "documentStructure",
            label: "RSIDs"
        ),
        MetadataSettingField(
            pythonKey: "clean_document_guid",
            codingKey: "cleanDocumentGUID",
            keyPath: \.cleanDocumentGUID,
            group: "documentStructure",
            label: "Document GUID"
        ),
        MetadataSettingField(
            pythonKey: "clean_spell_grammar_state",
            codingKey: "cleanSpellGrammarState",
            keyPath: \.cleanSpellGrammarState,
            group: "documentStructure",
            label: "Spell/Grammar State"
        ),
        MetadataSettingField(
            pythonKey: "clean_document_variables",
            codingKey: "cleanDocumentVariables",
            keyPath: \.cleanDocumentVariables,
            group: "documentStructure",
            label: "Document Variables"
        ),
        MetadataSettingField(
            pythonKey: "clean_mail_merge",
            codingKey: "cleanMailMerge",
            keyPath: \.cleanMailMerge,
            group: "documentStructure",
            label: "Mail Merge Data"
        ),
        MetadataSettingField(
            pythonKey: "clean_data_bindings",
            codingKey: "cleanDataBindings",
            keyPath: \.cleanDataBindings,
            group: "documentStructure",
            label: "Data Bindings"
        ),
        MetadataSettingField(
            pythonKey: "clean_document_versions",
            codingKey: "cleanDocumentVersions",
            keyPath: \.cleanDocumentVersions,
            group: "documentStructure",
            label: "Document Versions"
        ),
        MetadataSettingField(
            pythonKey: "clean_ink_annotations",
            codingKey: "cleanInkAnnotations",
            keyPath: \.cleanInkAnnotations,
            group: "documentStructure",
            label: "Ink Annotations"
        ),
        MetadataSettingField(
            pythonKey: "clean_hidden_text",
            codingKey: "cleanHiddenText",
            keyPath: \.cleanHiddenText,
            group: "documentStructure",
            label: "Hidden Text"
        ),
        MetadataSettingField(
            pythonKey: "clean_invisible_objects",
            codingKey: "cleanInvisibleObjects",
            keyPath: \.cleanInvisibleObjects,
            group: "documentStructure",
            label: "Invisible Objects"
        ),
        MetadataSettingField(
            pythonKey: "clean_headers_footers",
            codingKey: "cleanHeadersFooters",
            keyPath: \.cleanHeadersFooters,
            group: "documentStructure",
            label: "Headers & Footers"
        ),
        MetadataSettingField(
            pythonKey: "clean_watermarks",
            codingKey: "cleanWatermarks",
            keyPath: \.cleanWatermarks,
            group: "documentStructure",
            label: "Watermarks"
        ),
        MetadataSettingField(
            pythonKey: "clean_thumbnail",
            codingKey: "cleanThumbnail",
            keyPath: \.cleanThumbnail,
            group: "embeddedContent",
            label: "Thumbnail Image"
        ),
        MetadataSettingField(
            pythonKey: "clean_hyperlink_urls",
            codingKey: "cleanHyperlinkURLs",
            keyPath: \.cleanHyperlinkURLs,
            group: "embeddedContent",
            label: "Hyperlink URLs"
        ),
        MetadataSettingField(
            pythonKey: "clean_alt_text",
            codingKey: "cleanAltText",
            keyPath: \.cleanAltText,
            group: "embeddedContent",
            label: "Alt Text on Images"
        ),
        MetadataSettingField(
            pythonKey: "clean_ole_objects",
            codingKey: "cleanOLEObjects",
            keyPath: \.cleanOLEObjects,
            group: "embeddedContent",
            label: "OLE Objects"
        ),
        MetadataSettingField(
            pythonKey: "clean_vba_macros",
            codingKey: "cleanVBAMacros",
            keyPath: \.cleanVBAMacros,
            group: "embeddedContent",
            label: "VBA Macros"
        ),
        MetadataSettingField(
            pythonKey: "clean_digital_signatures",
            codingKey: "cleanDigitalSignatures",
            keyPath: \.cleanDigitalSignatures,
            group: "embeddedContent",
            label: "Digital Signatures"
        ),
        MetadataSettingField(
            pythonKey: "clean_printer_settings",
            codingKey: "cleanPrinterSettings",
            keyPath: \.cleanPrinterSettings,
            group: "embeddedContent",
            label: "Printer Settings"
        ),
        MetadataSettingField(
            pythonKey: "clean_embedded_fonts",
            codingKey: "cleanEmbeddedFonts",
            keyPath: \.cleanEmbeddedFonts,
            group: "embeddedContent",
            label: "Embedded Fonts"
        ),
        MetadataSettingField(
            pythonKey: "clean_glossary",
            codingKey: "cleanGlossary",
            keyPath: \.cleanGlossary,
            group: "embeddedContent",
            label: "Glossary/AutoText"
        ),
        MetadataSettingField(
            pythonKey: "clean_fast_save_data",
            codingKey: "cleanFastSaveData",
            keyPath: \.cleanFastSaveData,
            group: "embeddedContent",
            label: "Fast Save Data"
        ),
        MetadataSettingField(
            pythonKey: "clean_external_links",
            codingKey: "cleanExternalLinks",
            keyPath: \.cleanExternalLinks,
            group: "advancedHardening",
            label: "External Link Paths"
        ),
        MetadataSettingField(
            pythonKey: "clean_unc_paths",
            codingKey: "cleanUNCPaths",
            keyPath: \.cleanUNCPaths,
            group: "advancedHardening",
            label: "Network (UNC) Paths"
        ),
        MetadataSettingField(
            pythonKey: "clean_user_paths",
            codingKey: "cleanUserPaths",
            keyPath: \.cleanUserPaths,
            group: "advancedHardening",
            label: "User Profile Paths"
        ),
        MetadataSettingField(
            pythonKey: "clean_internal_urls",
            codingKey: "cleanInternalURLs",
            keyPath: \.cleanInternalURLs,
            group: "advancedHardening",
            label: "Internal URLs"
        ),
        MetadataSettingField(
            pythonKey: "clean_ole_sources",
            codingKey: "cleanOLESources",
            keyPath: \.cleanOLESources,
            group: "advancedHardening",
            label: "OLE Source Paths"
        ),
        MetadataSettingField(
            pythonKey: "clean_image_exif",
            codingKey: "cleanImageEXIF",
            keyPath: \.cleanImageEXIF,
            group: "advancedHardening",
            label: "Image EXIF Data"
        ),
        MetadataSettingField(
            pythonKey: "clean_style_names",
            codingKey: "cleanStyleNames",
            keyPath: \.cleanStyleNames,
            group: "advancedHardening",
            label: "Custom Style Names"
        ),
        MetadataSettingField(
            pythonKey: "clean_chart_labels",
            codingKey: "cleanChartLabels",
            keyPath: \.cleanChartLabels,
            group: "advancedHardening",
            label: "Chart Labels"
        ),
        MetadataSettingField(
            pythonKey: "clean_form_defaults",
            codingKey: "cleanFormDefaults",
            keyPath: \.cleanFormDefaults,
            group: "advancedHardening",
            label: "Form Field Defaults"
        ),
        MetadataSettingField(
            pythonKey: "clean_language_settings",
            codingKey: "cleanLanguageSettings",
            keyPath: \.cleanLanguageSettings,
            group: "advancedHardening",
            label: "Language Settings"
        ),
        MetadataSettingField(
            pythonKey: "clean_activex",
            codingKey: "cleanActiveX",
            keyPath: \.cleanActiveX,
            group: "advancedHardening",
            label: "ActiveX Controls"
        ),
        MetadataSettingField(
            pythonKey: "clean_custom_xml_parts",
            codingKey: "cleanCustomXMLParts",
            keyPath: \.cleanCustomXMLParts,
            group: "advancedHardening",
            label: "Nuclear Option: Custom XML Parts"
        ),
        MetadataSettingField(
            pythonKey: "clean_nonstandard_xml",
            codingKey: "cleanNonstandardXML",
            keyPath: \.cleanNonstandardXML,
            group: "advancedHardening",
            label: "Nuclear Option: Non-Standard XML Namespaces"
        ),
        MetadataSettingField(
            pythonKey: "clean_microsoft_extension_xml",
            codingKey: "cleanMicrosoftExtensionXML",
            keyPath: \.cleanMicrosoftExtensionXML,
            group: "advancedHardening",
            label: "Nuclear Option: Microsoft Extension Namespaces"
        ),
        MetadataSettingField(
            pythonKey: "clean_unknown_relationships",
            codingKey: "cleanUnknownRelationships",
            keyPath: \.cleanUnknownRelationships,
            group: "advancedHardening",
            label: "Nuclear Option: Unknown Relationships"
        ),
        MetadataSettingField(
            pythonKey: "clean_orphaned_parts",
            codingKey: "cleanOrphanedParts",
            keyPath: \.cleanOrphanedParts,
            group: "advancedHardening",
            label: "Nuclear Option: Orphaned Package Parts"
        ),
        MetadataSettingField(
            pythonKey: "clean_alternate_content",
            codingKey: "cleanAlternateContent",
            keyPath: \.cleanAlternateContent,
            group: "advancedHardening",
            label: "Nuclear Option: Alternate Content Blocks"
        ),
    ]

    /// Index by the Python setting name the inventory carries.
    static let fieldRegistryByPythonKey: [String: MetadataSettingField] = Dictionary(
        uniqueKeysWithValues: fieldRegistry.map { ($0.pythonKey, $0) }
    )

    static func field(forPythonKey key: String) -> MetadataSettingField? {
        fieldRegistryByPythonKey[key]
    }
}
