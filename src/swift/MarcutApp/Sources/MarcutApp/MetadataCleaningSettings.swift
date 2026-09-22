import SwiftUI

/// Represents the preset cleaning profiles for metadata
enum MetadataCleaningPreset: String, CaseIterable, Identifiable {
    case maximum
    case balanced
    case none
    case custom

    var id: String {
        rawValue
    }

    var displayName: String {
        switch self {
        case .maximum: "Maximum Privacy"
        case .balanced: "Balanced"
        case .none: "None"
        case .custom: "Custom"
        }
    }

    var description: String {
        switch self {
        case .maximum: "Clears all metadata fields for maximum privacy"
        case .balanced: "Clears identifying info while preserving document formatting"
        case .none: "No metadata cleaning (keep all original metadata)"
        case .custom: "Use your custom selection below"
        }
    }
}

/// Settings for controlling which metadata fields are cleaned during redaction
struct MetadataCleaningSettings: Codable, Equatable {
    // MARK: - App Properties (docProps/app.xml)

    var cleanCompany: Bool = true
    var cleanManager: Bool = true
    var cleanTotalEditingTime: Bool = true
    var cleanApplication: Bool = true
    var cleanAppVersion: Bool = true
    var cleanTemplate: Bool = true
    var cleanHyperlinkBase: Bool = true
    var cleanStatistics: Bool = true // chars, words, lines, paragraphs, pages
    var cleanDocSecurity: Bool = true
    var cleanScaleCrop: Bool = true
    var cleanLinksUpToDate: Bool = true
    var cleanSharedDoc: Bool = true
    var cleanHyperlinksChanged: Bool = true

    // MARK: - Core Properties (docProps/core.xml)

    var cleanAuthor: Bool = true
    var cleanLastModifiedBy: Bool = true
    var cleanTitle: Bool = true
    var cleanSubject: Bool = true
    var cleanKeywords: Bool = true
    var cleanComments: Bool = true
    var cleanCategory: Bool = true
    var cleanContentStatus: Bool = true
    var cleanCreatedDate: Bool = false // Default OFF per user request
    var cleanModifiedDate: Bool = false // Default OFF per user request
    var cleanLastPrinted: Bool = true
    var cleanRevisionNumber: Bool = true
    var cleanIdentifier: Bool = true
    var cleanLanguage: Bool = true
    var cleanVersion: Bool = true

    // MARK: - Custom Properties

    var cleanCustomProperties: Bool = true

    // MARK: - Document Structure

    var cleanReviewCommentsVisible: Bool = true
    var cleanReviewCommentsHidden: Bool = true
    var cleanTrackChanges: Bool = true
    var cleanRSIDs: Bool = true
    var cleanDocumentGUID: Bool = true
    var cleanSpellGrammarState: Bool = true
    var cleanDocumentVariables: Bool = true
    var cleanMailMerge: Bool = true
    var cleanDataBindings: Bool = true
    var cleanDocumentVersions: Bool = true
    var cleanInkAnnotations: Bool = true
    var cleanHiddenText: Bool = true
    var cleanInvisibleObjects: Bool = true
    var cleanHeadersFooters: Bool = true
    var cleanWatermarks: Bool = true

    // MARK: - Embedded Content

    var cleanThumbnail: Bool = true
    var cleanHyperlinkURLs: Bool = true
    var cleanAltText: Bool = true
    var cleanOLEObjects: Bool = true
    var cleanVBAMacros: Bool = true
    var cleanDigitalSignatures: Bool = true
    var cleanPrinterSettings: Bool = true
    var cleanEmbeddedFonts: Bool = true
    var cleanGlossary: Bool = true
    var cleanFastSaveData: Bool = true

    // MARK: - Advanced Hardening (Path Leakage)

    var cleanExternalLinks: Bool = true
    var cleanUNCPaths: Bool = true
    var cleanUserPaths: Bool = true
    var cleanInternalURLs: Bool = true
    var cleanOLESources: Bool = true

    // MARK: - Image EXIF

    var cleanImageEXIF: Bool = true

    // MARK: - Style and Formatting (can affect document appearance)

    var cleanStyleNames: Bool = true
    var cleanChartLabels: Bool = true
    var cleanFormDefaults: Bool = true
    var cleanLanguageSettings: Bool = true

    // MARK: - ActiveX and Controls

    var cleanActiveX: Bool = true

    // MARK: - Nuclear Options (Non-Standard / Hidden Data)

    var cleanCustomXMLParts: Bool = true
    var cleanNonstandardXML: Bool = true
    var cleanMicrosoftExtensionXML: Bool = true
    var cleanUnknownRelationships: Bool = true
    var cleanOrphanedParts: Bool = true
    var cleanAlternateContent: Bool = true

    // MARK: - Fingerprints & Identifiers (metadata inventory v2, P5/P6)

    /// `word/people.xml` -- the comment/revision author roster, whose `presenceInfo`
    /// carries an Azure AD user id rather than a display name.
    var cleanPeopleIdentities: Bool = true
    /// Author, initials and date on every tracked change and comment that survives
    /// the scrub.
    var anonymizeRevisionAuthors: Bool = true
    /// The named editor on a `w:permStart` editing range; the range itself survives.
    var cleanEditorPermissions: Bool = true
    /// `w14:paraId`/`w14:textId`, renumbered when comments are retained and removed
    /// when they are not.
    var cleanParaIDs: Bool = true
    /// `w:nsid`/`w:tmpl` in `numbering.xml`, which tie a pasted list to its original.
    var cleanNumberingIDs: Bool = true
    /// View, zoom, proofing locale, shape-id map and track-changes state. Off in
    /// Balanced: the view and zoom are how the document opens for the reader.
    var cleanEditorState: Bool = true
    /// Latent styles, per-style rsids, personal mail styles, unreferenced custom
    /// styles. Off in Balanced: pruning a style table is a formatting change.
    var cleanStyleFingerprint: Bool = true
    /// `w:sig`/`w:panose1` and fonts nothing references. Off in Balanced.
    var cleanFontFingerprint: Bool = true
    /// Theme/scheme names, `thm15:themeFamily` and custom colour names.
    var cleanThemeIdentity: Bool = true
    /// Word's own `_GoBack`/`_Hlk*`/unreferenced `_Toc*` bookmarks.
    var cleanBookmarksAuto: Bool = true
    /// Field codes that name a user, template, path or external source.
    var cleanIdentityFields: Bool = true
    /// Cached DATE/SAVEDATE/EDITTIME/REVNUM results. Off in Balanced: the cache is
    /// visible document text.
    var cleanFieldCaches: Bool = true
    /// What a paste left behind: `w:divs`, inline smart tags, content-control
    /// alias/tag, embedded web-video HTML.
    var cleanHiddenPasteProvenance: Bool = true
    /// The original filename a picture carries, and external image links.
    var cleanOriginalFilenames: Bool = true
    /// The Dublin Core properties beyond creator/title/subject.
    var cleanDublinCoreExtended: Bool = true
    /// `docMetadata/LabelInfo.xml` and `MSIP_Label_*`. Off in *every* preset and
    /// opt-in: removing an information-protection label is a policy decision, not a
    /// privacy default (R4).
    var cleanSensitivityLabels: Bool = false

    // MARK: - Container & Nested Content (metadata inventory v2, P2/P3/P4/P6)

    /// Rewrite the output package into Marcut's canonical shape.
    var normalizeContainer: Bool = true
    /// Scrub inside a retained embedded object, including a nested Office package.
    var scrubNestedPackages: Bool = true
    /// A chart's source: `c:f` formulas, `c:externalData`, `c:userShapes` externals.
    /// Off in Balanced. The value cache is kept so the chart still renders.
    var cleanChartCaches: Bool = true
    /// Office add-in state: `webextensions/*`, `taskpanes.xml`, `intelligence*.xml`,
    /// `documentTasks*.xml`.
    var cleanWebExtensions: Bool = true
    /// `w:altChunk` imported content and its `afchunk` part. Off in Balanced: this
    /// deletes text the reader can see.
    var cleanAltChunks: Bool = true
    /// `w:subDoc` master-document links: the element, its `subDocument`
    /// relationship and an internal target part nothing else references. Off in
    /// Balanced: the master stops showing that chapter in Word.
    var cleanSubDocuments: Bool = true
    /// Replace an image Marcut could not parse with a `[REDACTED IMAGE]` run. Off in
    /// every preset -- a fidelity trade the operator opts into.
    var replaceUnparseableMedia: Bool = false

    // MARK: - Preset Application

    init() {}

    /// Returns settings for the Maximum Privacy preset (all ON)
    static var maximumPrivacy: MetadataCleaningSettings {
        var settings = MetadataCleaningSettings()
        // All fields ON for maximum privacy
        settings.cleanCreatedDate = true
        settings.cleanModifiedDate = true
        return settings
    }

    /// Returns settings for the Balanced preset
    /// Clears identifying metadata but preserves document formatting/hierarchy
    static var balanced: MetadataCleaningSettings {
        var settings = MetadataCleaningSettings()

        // === KEEP OFF (preserve document formatting) ===
        settings.cleanStatistics = false
        settings.cleanCreatedDate = false
        settings.cleanModifiedDate = false
        settings.cleanLinksUpToDate = true
        settings.cleanHyperlinksChanged = false

        // Preserve visual formatting
        settings.cleanAltText = true // Accessibility
        settings.cleanEmbeddedFonts = false // Document appearance
        settings.cleanStyleNames = false // Style hierarchy
        settings.cleanChartLabels = false // Chart readability
        settings.cleanFormDefaults = false // Form functionality
        settings.cleanLanguageSettings = false // Locale/proofing
        settings.cleanHyperlinkURLs = false // Link functionality
        settings.cleanLanguage = false // Proofing language

        // Keep structure intact
        settings.cleanGlossary = false // Building blocks
        settings.cleanScaleCrop = false // Visual appearance
        settings.cleanSharedDoc = true // Document state
        settings.cleanSpellGrammarState = false // Proofing state
        settings.cleanDocumentVariables = false // Functionality
        settings.cleanMailMerge = false // Avoid altering field content
        settings.cleanHeadersFooters = false // Visible content
        settings.cleanWatermarks = false // Visible content
        settings.cleanInkAnnotations = false // Visible markup
        settings.cleanHiddenText = true // Hidden content
        settings.cleanInvisibleObjects = true // Hidden objects
        settings.cleanCustomXMLParts = false // Nuclear options off
        settings.cleanNonstandardXML = false
        settings.cleanMicrosoftExtensionXML = false
        settings.cleanUnknownRelationships = false
        settings.cleanOrphanedParts = false
        settings.cleanAlternateContent = false

        // Comments & track changes defaults
        settings.cleanReviewCommentsVisible = false
        settings.cleanReviewCommentsHidden = true
        settings.cleanTrackChanges = false

        // Fingerprint and container settings that change how the document reads or
        // renders (P5/P6). Mirrors Python's `from_preset("balanced")` exactly.
        settings.cleanEditorState = false
        settings.cleanStyleFingerprint = false
        settings.cleanFontFingerprint = false
        settings.cleanFieldCaches = false
        settings.cleanChartCaches = false
        settings.cleanAltChunks = false
        settings.cleanSubDocuments = false

        // === LEAVE ON (identify info - cleaned) ===
        // Author, company, manager, last modified by - ON (cleaned)
        // Custom properties, GUID, RSIDs - ON (cleaned)
        // Track changes - OFF by default; hidden review comments removed
        // Digital signatures, VBA macros - ON (cleaned)
        // EXIF data, external links, UNC paths - ON (cleaned)
        // User paths, internal URLs - ON (cleaned)

        return settings
    }

    /// Returns settings for the None preset (all OFF - no metadata cleaning)
    static var none: MetadataCleaningSettings {
        var settings = MetadataCleaningSettings()
        // Set all fields to false
        settings.cleanCompany = false
        settings.cleanManager = false
        settings.cleanTotalEditingTime = false
        settings.cleanApplication = false
        settings.cleanAppVersion = false
        settings.cleanTemplate = false
        settings.cleanHyperlinkBase = false
        settings.cleanStatistics = false
        settings.cleanDocSecurity = false
        settings.cleanScaleCrop = false
        settings.cleanLinksUpToDate = false
        settings.cleanSharedDoc = false
        settings.cleanHyperlinksChanged = false
        settings.cleanAuthor = false
        settings.cleanLastModifiedBy = false
        settings.cleanTitle = false
        settings.cleanSubject = false
        settings.cleanKeywords = false
        settings.cleanComments = false
        settings.cleanCategory = false
        settings.cleanContentStatus = false
        settings.cleanCreatedDate = false
        settings.cleanModifiedDate = false
        settings.cleanLastPrinted = false
        settings.cleanRevisionNumber = false
        settings.cleanIdentifier = false
        settings.cleanLanguage = false
        settings.cleanVersion = false
        settings.cleanCustomProperties = false
        settings.cleanReviewCommentsVisible = false
        settings.cleanReviewCommentsHidden = false
        settings.cleanTrackChanges = false
        settings.cleanRSIDs = false
        settings.cleanDocumentGUID = false
        settings.cleanSpellGrammarState = false
        settings.cleanDocumentVariables = false
        settings.cleanMailMerge = false
        settings.cleanDataBindings = false
        settings.cleanDocumentVersions = false
        settings.cleanInkAnnotations = false
        settings.cleanHiddenText = false
        settings.cleanInvisibleObjects = false
        settings.cleanHeadersFooters = false
        settings.cleanWatermarks = false
        settings.cleanThumbnail = false
        settings.cleanHyperlinkURLs = false
        settings.cleanAltText = false
        settings.cleanOLEObjects = false
        settings.cleanVBAMacros = false
        settings.cleanDigitalSignatures = false
        settings.cleanPrinterSettings = false
        settings.cleanEmbeddedFonts = false
        settings.cleanGlossary = false
        settings.cleanFastSaveData = false
        settings.cleanExternalLinks = false
        settings.cleanUNCPaths = false
        settings.cleanUserPaths = false
        settings.cleanInternalURLs = false
        settings.cleanOLESources = false
        settings.cleanImageEXIF = false
        settings.cleanStyleNames = false
        settings.cleanChartLabels = false
        settings.cleanFormDefaults = false
        settings.cleanLanguageSettings = false
        settings.cleanActiveX = false
        settings.cleanCustomXMLParts = false
        settings.cleanNonstandardXML = false
        settings.cleanMicrosoftExtensionXML = false
        settings.cleanUnknownRelationships = false
        settings.cleanOrphanedParts = false
        settings.cleanAlternateContent = false
        settings.cleanPeopleIdentities = false
        settings.anonymizeRevisionAuthors = false
        settings.cleanEditorPermissions = false
        settings.cleanParaIDs = false
        settings.cleanNumberingIDs = false
        settings.cleanEditorState = false
        settings.cleanStyleFingerprint = false
        settings.cleanFontFingerprint = false
        settings.cleanThemeIdentity = false
        settings.cleanBookmarksAuto = false
        settings.cleanIdentityFields = false
        settings.cleanFieldCaches = false
        settings.cleanHiddenPasteProvenance = false
        settings.cleanOriginalFilenames = false
        settings.cleanDublinCoreExtended = false
        settings.cleanSensitivityLabels = false
        settings.normalizeContainer = false
        settings.scrubNestedPackages = false
        settings.cleanChartCaches = false
        settings.cleanWebExtensions = false
        settings.cleanAltChunks = false
        settings.cleanSubDocuments = false
        settings.replaceUnparseableMedia = false
        return settings
    }

    /// Default settings - Balanced preset (identifying info ON, dates/stats OFF)
    static var `default`: MetadataCleaningSettings {
        .balanced
    }

    /// Detects which preset matches the current settings
    func detectPreset() -> MetadataCleaningPreset {
        if self == .maximumPrivacy {
            .maximum
        } else if self == .balanced {
            .balanced
        } else if self == .none {
            .none
        } else {
            .custom
        }
    }

    /// The settings value a preset stands for. Custom means "whatever Balanced is":
    /// a custom profile has no preset shape to inherit from, and Balanced is the
    /// app's default.
    static func settings(for preset: MetadataCleaningPreset) -> MetadataCleaningSettings {
        switch preset {
        case .maximum: .maximumPrivacy
        case .balanced: .balanced
        case .none: .none
        case .custom: .balanced
        }
    }

    /// Which preset a value matches when only the 71 pre-P5/P6 fields are compared.
    ///
    /// `detectPreset()` compares the whole struct, which is what the sheet wants. The
    /// decoder needs the weaker question (R2): a profile saved before the 22
    /// inventory-v2 settings existed has nothing to say about them, so the preset it
    /// was saved as has to be read off the fields it does carry.
    static func legacyPreset(of candidate: MetadataCleaningSettings) -> MetadataCleaningPreset {
        let legacyKeyPaths = fieldRegistry
            .filter { !MetadataSettingField.inventoryV2Groups.contains($0.group) }
            .map(\.keyPath)
        for preset: MetadataCleaningPreset in [.maximum, .balanced, .none] {
            let reference = settings(for: preset)
            if legacyKeyPaths.allSatisfy({ candidate[keyPath: $0] == reference[keyPath: $0] }) {
                return preset
            }
        }
        return .custom
    }

    enum CodingKeys: String, CodingKey {
        case cleanCompany
        case cleanManager
        case cleanTotalEditingTime
        case cleanApplication
        case cleanAppVersion
        case cleanTemplate
        case cleanHyperlinkBase
        case cleanStatistics
        case cleanDocSecurity
        case cleanScaleCrop
        case cleanLinksUpToDate
        case cleanSharedDoc
        case cleanHyperlinksChanged
        case cleanAuthor
        case cleanLastModifiedBy
        case cleanTitle
        case cleanSubject
        case cleanKeywords
        case cleanComments
        case cleanCategory
        case cleanContentStatus
        case cleanCreatedDate
        case cleanModifiedDate
        case cleanLastPrinted
        case cleanRevisionNumber
        case cleanIdentifier
        case cleanLanguage
        case cleanVersion
        case cleanCustomProperties
        case cleanReviewCommentsVisible
        case cleanReviewCommentsHidden
        case cleanReviewComments
        case cleanTrackChanges
        case cleanRSIDs
        case cleanDocumentGUID
        case cleanSpellGrammarState
        case cleanDocumentVariables
        case cleanMailMerge
        case cleanDataBindings
        case cleanDocumentVersions
        case cleanInkAnnotations
        case cleanHiddenText
        case cleanInvisibleObjects
        case cleanHeadersFooters
        case cleanWatermarks
        case cleanThumbnail
        case cleanHyperlinkURLs
        case cleanAltText
        case cleanOLEObjects
        case cleanVBAMacros
        case cleanDigitalSignatures
        case cleanPrinterSettings
        case cleanEmbeddedFonts
        case cleanGlossary
        case cleanFastSaveData
        case cleanExternalLinks
        case cleanUNCPaths
        case cleanUserPaths
        case cleanInternalURLs
        case cleanOLESources
        case cleanImageEXIF
        case cleanStyleNames
        case cleanChartLabels
        case cleanFormDefaults
        case cleanLanguageSettings
        case cleanActiveX
        case cleanCustomXMLParts
        case cleanNonstandardXML
        case cleanMicrosoftExtensionXML
        case cleanUnknownRelationships
        case cleanOrphanedParts
        case cleanAlternateContent
        case cleanPeopleIdentities
        case anonymizeRevisionAuthors
        case cleanEditorPermissions
        case cleanParaIDs
        case cleanNumberingIDs
        case cleanEditorState
        case cleanStyleFingerprint
        case cleanFontFingerprint
        case cleanThemeIdentity
        case cleanBookmarksAuto
        case cleanIdentityFields
        case cleanFieldCaches
        case cleanHiddenPasteProvenance
        case cleanOriginalFilenames
        case cleanDublinCoreExtended
        case cleanSensitivityLabels
        case normalizeContainer
        case scrubNestedPackages
        case cleanChartCaches
        case cleanWebExtensions
        case cleanAltChunks
        case cleanSubDocuments
        case replaceUnparseableMedia
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        var legacy = MetadataCleaningSettings.balanced

        legacy.cleanCompany = try container.decodeIfPresent(Bool.self, forKey: .cleanCompany) ?? legacy.cleanCompany
        legacy.cleanManager = try container.decodeIfPresent(Bool.self, forKey: .cleanManager) ?? legacy.cleanManager
        legacy.cleanTotalEditingTime = try container
            .decodeIfPresent(Bool.self, forKey: .cleanTotalEditingTime) ?? legacy
            .cleanTotalEditingTime
        legacy.cleanApplication = try container.decodeIfPresent(Bool.self, forKey: .cleanApplication) ?? legacy
            .cleanApplication
        legacy.cleanAppVersion = try container.decodeIfPresent(Bool.self, forKey: .cleanAppVersion) ?? legacy
            .cleanAppVersion
        legacy.cleanTemplate = try container.decodeIfPresent(Bool.self, forKey: .cleanTemplate) ?? legacy.cleanTemplate
        legacy.cleanHyperlinkBase = try container.decodeIfPresent(Bool.self, forKey: .cleanHyperlinkBase) ?? legacy
            .cleanHyperlinkBase
        legacy.cleanStatistics = try container.decodeIfPresent(Bool.self, forKey: .cleanStatistics) ?? legacy
            .cleanStatistics
        legacy.cleanDocSecurity = try container.decodeIfPresent(Bool.self, forKey: .cleanDocSecurity) ?? legacy
            .cleanDocSecurity
        legacy.cleanScaleCrop = try container.decodeIfPresent(Bool.self, forKey: .cleanScaleCrop) ?? legacy
            .cleanScaleCrop
        legacy.cleanLinksUpToDate = try container.decodeIfPresent(Bool.self, forKey: .cleanLinksUpToDate) ?? legacy
            .cleanLinksUpToDate
        legacy.cleanSharedDoc = try container.decodeIfPresent(Bool.self, forKey: .cleanSharedDoc) ?? legacy
            .cleanSharedDoc
        legacy.cleanHyperlinksChanged = try container
            .decodeIfPresent(Bool.self, forKey: .cleanHyperlinksChanged) ?? legacy
            .cleanHyperlinksChanged

        legacy.cleanAuthor = try container.decodeIfPresent(Bool.self, forKey: .cleanAuthor) ?? legacy.cleanAuthor
        legacy.cleanLastModifiedBy = try container.decodeIfPresent(Bool.self, forKey: .cleanLastModifiedBy) ?? legacy
            .cleanLastModifiedBy
        legacy.cleanTitle = try container.decodeIfPresent(Bool.self, forKey: .cleanTitle) ?? legacy.cleanTitle
        legacy.cleanSubject = try container.decodeIfPresent(Bool.self, forKey: .cleanSubject) ?? legacy.cleanSubject
        legacy.cleanKeywords = try container.decodeIfPresent(Bool.self, forKey: .cleanKeywords) ?? legacy.cleanKeywords
        legacy.cleanComments = try container.decodeIfPresent(Bool.self, forKey: .cleanComments) ?? legacy.cleanComments
        legacy.cleanCategory = try container.decodeIfPresent(Bool.self, forKey: .cleanCategory) ?? legacy.cleanCategory
        legacy.cleanContentStatus = try container.decodeIfPresent(Bool.self, forKey: .cleanContentStatus) ?? legacy
            .cleanContentStatus
        legacy.cleanCreatedDate = try container.decodeIfPresent(Bool.self, forKey: .cleanCreatedDate) ?? legacy
            .cleanCreatedDate
        legacy.cleanModifiedDate = try container.decodeIfPresent(Bool.self, forKey: .cleanModifiedDate) ?? legacy
            .cleanModifiedDate
        legacy.cleanLastPrinted = try container.decodeIfPresent(Bool.self, forKey: .cleanLastPrinted) ?? legacy
            .cleanLastPrinted
        legacy.cleanRevisionNumber = try container.decodeIfPresent(Bool.self, forKey: .cleanRevisionNumber) ?? legacy
            .cleanRevisionNumber
        legacy.cleanIdentifier = try container.decodeIfPresent(Bool.self, forKey: .cleanIdentifier) ?? legacy
            .cleanIdentifier
        legacy.cleanLanguage = try container.decodeIfPresent(Bool.self, forKey: .cleanLanguage) ?? legacy.cleanLanguage
        legacy.cleanVersion = try container.decodeIfPresent(Bool.self, forKey: .cleanVersion) ?? legacy.cleanVersion

        legacy.cleanCustomProperties = try container
            .decodeIfPresent(Bool.self, forKey: .cleanCustomProperties) ?? legacy
            .cleanCustomProperties

        let legacyReviewComments = try container.decodeIfPresent(Bool.self, forKey: .cleanReviewComments)
        legacy.cleanReviewCommentsVisible = try container.decodeIfPresent(
            Bool.self,
            forKey: .cleanReviewCommentsVisible
        )
            ?? legacyReviewComments
            ?? legacy.cleanReviewCommentsVisible
        legacy.cleanReviewCommentsHidden = try container.decodeIfPresent(Bool.self, forKey: .cleanReviewCommentsHidden)
            ?? legacyReviewComments
            ?? legacy.cleanReviewCommentsHidden
        legacy.cleanTrackChanges = try container.decodeIfPresent(Bool.self, forKey: .cleanTrackChanges) ?? legacy
            .cleanTrackChanges
        legacy.cleanRSIDs = try container.decodeIfPresent(Bool.self, forKey: .cleanRSIDs) ?? legacy.cleanRSIDs
        legacy.cleanDocumentGUID = try container.decodeIfPresent(Bool.self, forKey: .cleanDocumentGUID) ?? legacy
            .cleanDocumentGUID
        legacy.cleanSpellGrammarState = try container
            .decodeIfPresent(Bool.self, forKey: .cleanSpellGrammarState) ?? legacy
            .cleanSpellGrammarState
        legacy.cleanDocumentVariables = try container
            .decodeIfPresent(Bool.self, forKey: .cleanDocumentVariables) ?? legacy
            .cleanDocumentVariables
        legacy.cleanMailMerge = try container.decodeIfPresent(Bool.self, forKey: .cleanMailMerge) ?? legacy
            .cleanMailMerge
        legacy.cleanDataBindings = try container.decodeIfPresent(Bool.self, forKey: .cleanDataBindings) ?? legacy
            .cleanDataBindings
        legacy.cleanDocumentVersions = try container
            .decodeIfPresent(Bool.self, forKey: .cleanDocumentVersions) ?? legacy
            .cleanDocumentVersions
        legacy.cleanInkAnnotations = try container.decodeIfPresent(Bool.self, forKey: .cleanInkAnnotations) ?? legacy
            .cleanInkAnnotations
        legacy.cleanHiddenText = try container.decodeIfPresent(Bool.self, forKey: .cleanHiddenText) ?? legacy
            .cleanHiddenText
        legacy.cleanInvisibleObjects = try container
            .decodeIfPresent(Bool.self, forKey: .cleanInvisibleObjects) ?? legacy
            .cleanInvisibleObjects
        legacy.cleanHeadersFooters = try container.decodeIfPresent(Bool.self, forKey: .cleanHeadersFooters) ?? legacy
            .cleanHeadersFooters
        legacy.cleanWatermarks = try container.decodeIfPresent(Bool.self, forKey: .cleanWatermarks) ?? legacy
            .cleanWatermarks

        legacy.cleanThumbnail = try container.decodeIfPresent(Bool.self, forKey: .cleanThumbnail) ?? legacy
            .cleanThumbnail
        legacy.cleanHyperlinkURLs = try container.decodeIfPresent(Bool.self, forKey: .cleanHyperlinkURLs) ?? legacy
            .cleanHyperlinkURLs
        legacy.cleanAltText = try container.decodeIfPresent(Bool.self, forKey: .cleanAltText) ?? legacy.cleanAltText
        legacy.cleanOLEObjects = try container.decodeIfPresent(Bool.self, forKey: .cleanOLEObjects) ?? legacy
            .cleanOLEObjects
        legacy.cleanVBAMacros = try container.decodeIfPresent(Bool.self, forKey: .cleanVBAMacros) ?? legacy
            .cleanVBAMacros
        legacy.cleanDigitalSignatures = try container
            .decodeIfPresent(Bool.self, forKey: .cleanDigitalSignatures) ?? legacy
            .cleanDigitalSignatures
        legacy.cleanPrinterSettings = try container.decodeIfPresent(Bool.self, forKey: .cleanPrinterSettings) ?? legacy
            .cleanPrinterSettings
        legacy.cleanEmbeddedFonts = try container.decodeIfPresent(Bool.self, forKey: .cleanEmbeddedFonts) ?? legacy
            .cleanEmbeddedFonts
        legacy.cleanGlossary = try container.decodeIfPresent(Bool.self, forKey: .cleanGlossary) ?? legacy.cleanGlossary
        legacy.cleanFastSaveData = try container.decodeIfPresent(Bool.self, forKey: .cleanFastSaveData) ?? legacy
            .cleanFastSaveData

        legacy.cleanExternalLinks = try container.decodeIfPresent(Bool.self, forKey: .cleanExternalLinks) ?? legacy
            .cleanExternalLinks
        legacy.cleanUNCPaths = try container.decodeIfPresent(Bool.self, forKey: .cleanUNCPaths) ?? legacy.cleanUNCPaths
        legacy.cleanUserPaths = try container.decodeIfPresent(Bool.self, forKey: .cleanUserPaths) ?? legacy
            .cleanUserPaths
        legacy.cleanInternalURLs = try container.decodeIfPresent(Bool.self, forKey: .cleanInternalURLs) ?? legacy
            .cleanInternalURLs
        legacy.cleanOLESources = try container.decodeIfPresent(Bool.self, forKey: .cleanOLESources) ?? legacy
            .cleanOLESources
        legacy.cleanImageEXIF = try container.decodeIfPresent(Bool.self, forKey: .cleanImageEXIF) ?? legacy
            .cleanImageEXIF
        legacy.cleanStyleNames = try container.decodeIfPresent(Bool.self, forKey: .cleanStyleNames) ?? legacy
            .cleanStyleNames
        legacy.cleanChartLabels = try container.decodeIfPresent(Bool.self, forKey: .cleanChartLabels) ?? legacy
            .cleanChartLabels
        legacy.cleanFormDefaults = try container.decodeIfPresent(Bool.self, forKey: .cleanFormDefaults) ?? legacy
            .cleanFormDefaults
        legacy.cleanLanguageSettings = try container
            .decodeIfPresent(Bool.self, forKey: .cleanLanguageSettings) ?? legacy
            .cleanLanguageSettings
        legacy.cleanActiveX = try container.decodeIfPresent(Bool.self, forKey: .cleanActiveX) ?? legacy.cleanActiveX
        legacy.cleanCustomXMLParts = try container.decodeIfPresent(Bool.self, forKey: .cleanCustomXMLParts) ?? legacy
            .cleanCustomXMLParts
        legacy.cleanNonstandardXML = try container.decodeIfPresent(Bool.self, forKey: .cleanNonstandardXML) ?? legacy
            .cleanNonstandardXML
        legacy.cleanMicrosoftExtensionXML = try container
            .decodeIfPresent(Bool.self, forKey: .cleanMicrosoftExtensionXML) ?? legacy.cleanMicrosoftExtensionXML
        legacy.cleanUnknownRelationships = try container
            .decodeIfPresent(Bool.self, forKey: .cleanUnknownRelationships) ?? legacy.cleanUnknownRelationships
        legacy.cleanOrphanedParts = try container.decodeIfPresent(Bool.self, forKey: .cleanOrphanedParts) ?? legacy
            .cleanOrphanedParts
        legacy.cleanAlternateContent = try container
            .decodeIfPresent(Bool.self, forKey: .cleanAlternateContent) ?? legacy
            .cleanAlternateContent

        // R2 -- the upgrade rule. A profile persisted before the P5/P6 settings
        // existed carries only the 71 legacy keys. Defaulting the 22 new ones to
        // the struct's own defaults would turn a saved "Maximum Privacy" profile
        // into Custom the first time this build read it (Maximum and the defaults
        // disagree on the created/modified dates), and a saved Balanced profile
        // into Custom too (Balanced turns six of the new fields off). So the
        // legacy half is matched against the presets *on the legacy fields alone*
        // and the new fields are defaulted from whichever preset that was --
        // Balanced for a genuinely custom profile, which is what `.default` is.
        let inheritedPreset = MetadataCleaningSettings.legacyPreset(of: legacy)
        let inherited = MetadataCleaningSettings.settings(for: inheritedPreset)
        self = legacy

        cleanPeopleIdentities = try container.decodeIfPresent(Bool.self, forKey: .cleanPeopleIdentities)
            ?? inherited.cleanPeopleIdentities
        anonymizeRevisionAuthors = try container.decodeIfPresent(Bool.self, forKey: .anonymizeRevisionAuthors)
            ?? inherited.anonymizeRevisionAuthors
        cleanEditorPermissions = try container.decodeIfPresent(Bool.self, forKey: .cleanEditorPermissions)
            ?? inherited.cleanEditorPermissions
        cleanParaIDs = try container.decodeIfPresent(Bool.self, forKey: .cleanParaIDs) ?? inherited.cleanParaIDs
        cleanNumberingIDs = try container.decodeIfPresent(Bool.self, forKey: .cleanNumberingIDs)
            ?? inherited.cleanNumberingIDs
        cleanEditorState = try container.decodeIfPresent(Bool.self, forKey: .cleanEditorState)
            ?? inherited.cleanEditorState
        cleanStyleFingerprint = try container.decodeIfPresent(Bool.self, forKey: .cleanStyleFingerprint)
            ?? inherited.cleanStyleFingerprint
        cleanFontFingerprint = try container.decodeIfPresent(Bool.self, forKey: .cleanFontFingerprint)
            ?? inherited.cleanFontFingerprint
        cleanThemeIdentity = try container.decodeIfPresent(Bool.self, forKey: .cleanThemeIdentity)
            ?? inherited.cleanThemeIdentity
        cleanBookmarksAuto = try container.decodeIfPresent(Bool.self, forKey: .cleanBookmarksAuto)
            ?? inherited.cleanBookmarksAuto
        cleanIdentityFields = try container.decodeIfPresent(Bool.self, forKey: .cleanIdentityFields)
            ?? inherited.cleanIdentityFields
        cleanFieldCaches = try container.decodeIfPresent(Bool.self, forKey: .cleanFieldCaches)
            ?? inherited.cleanFieldCaches
        cleanHiddenPasteProvenance = try container.decodeIfPresent(Bool.self, forKey: .cleanHiddenPasteProvenance)
            ?? inherited.cleanHiddenPasteProvenance
        cleanOriginalFilenames = try container.decodeIfPresent(Bool.self, forKey: .cleanOriginalFilenames)
            ?? inherited.cleanOriginalFilenames
        cleanDublinCoreExtended = try container.decodeIfPresent(Bool.self, forKey: .cleanDublinCoreExtended)
            ?? inherited.cleanDublinCoreExtended
        cleanSensitivityLabels = try container.decodeIfPresent(Bool.self, forKey: .cleanSensitivityLabels)
            ?? inherited.cleanSensitivityLabels
        normalizeContainer = try container.decodeIfPresent(Bool.self, forKey: .normalizeContainer)
            ?? inherited.normalizeContainer
        scrubNestedPackages = try container.decodeIfPresent(Bool.self, forKey: .scrubNestedPackages)
            ?? inherited.scrubNestedPackages
        cleanChartCaches = try container.decodeIfPresent(Bool.self, forKey: .cleanChartCaches)
            ?? inherited.cleanChartCaches
        cleanWebExtensions = try container.decodeIfPresent(Bool.self, forKey: .cleanWebExtensions)
            ?? inherited.cleanWebExtensions
        cleanAltChunks = try container.decodeIfPresent(Bool.self, forKey: .cleanAltChunks) ?? inherited.cleanAltChunks
        cleanSubDocuments = try container.decodeIfPresent(Bool.self, forKey: .cleanSubDocuments)
            ?? inherited.cleanSubDocuments
        replaceUnparseableMedia = try container.decodeIfPresent(Bool.self, forKey: .replaceUnparseableMedia)
            ?? inherited.replaceUnparseableMedia
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(cleanCompany, forKey: .cleanCompany)
        try container.encode(cleanManager, forKey: .cleanManager)
        try container.encode(cleanTotalEditingTime, forKey: .cleanTotalEditingTime)
        try container.encode(cleanApplication, forKey: .cleanApplication)
        try container.encode(cleanAppVersion, forKey: .cleanAppVersion)
        try container.encode(cleanTemplate, forKey: .cleanTemplate)
        try container.encode(cleanHyperlinkBase, forKey: .cleanHyperlinkBase)
        try container.encode(cleanStatistics, forKey: .cleanStatistics)
        try container.encode(cleanDocSecurity, forKey: .cleanDocSecurity)
        try container.encode(cleanScaleCrop, forKey: .cleanScaleCrop)
        try container.encode(cleanLinksUpToDate, forKey: .cleanLinksUpToDate)
        try container.encode(cleanSharedDoc, forKey: .cleanSharedDoc)
        try container.encode(cleanHyperlinksChanged, forKey: .cleanHyperlinksChanged)

        try container.encode(cleanAuthor, forKey: .cleanAuthor)
        try container.encode(cleanLastModifiedBy, forKey: .cleanLastModifiedBy)
        try container.encode(cleanTitle, forKey: .cleanTitle)
        try container.encode(cleanSubject, forKey: .cleanSubject)
        try container.encode(cleanKeywords, forKey: .cleanKeywords)
        try container.encode(cleanComments, forKey: .cleanComments)
        try container.encode(cleanCategory, forKey: .cleanCategory)
        try container.encode(cleanContentStatus, forKey: .cleanContentStatus)
        try container.encode(cleanCreatedDate, forKey: .cleanCreatedDate)
        try container.encode(cleanModifiedDate, forKey: .cleanModifiedDate)
        try container.encode(cleanLastPrinted, forKey: .cleanLastPrinted)
        try container.encode(cleanRevisionNumber, forKey: .cleanRevisionNumber)
        try container.encode(cleanIdentifier, forKey: .cleanIdentifier)
        try container.encode(cleanLanguage, forKey: .cleanLanguage)
        try container.encode(cleanVersion, forKey: .cleanVersion)

        try container.encode(cleanCustomProperties, forKey: .cleanCustomProperties)

        try container.encode(cleanReviewCommentsVisible, forKey: .cleanReviewCommentsVisible)
        try container.encode(cleanReviewCommentsHidden, forKey: .cleanReviewCommentsHidden)
        try container.encode(cleanTrackChanges, forKey: .cleanTrackChanges)
        try container.encode(cleanRSIDs, forKey: .cleanRSIDs)
        try container.encode(cleanDocumentGUID, forKey: .cleanDocumentGUID)
        try container.encode(cleanSpellGrammarState, forKey: .cleanSpellGrammarState)
        try container.encode(cleanDocumentVariables, forKey: .cleanDocumentVariables)
        try container.encode(cleanMailMerge, forKey: .cleanMailMerge)
        try container.encode(cleanDataBindings, forKey: .cleanDataBindings)
        try container.encode(cleanDocumentVersions, forKey: .cleanDocumentVersions)
        try container.encode(cleanInkAnnotations, forKey: .cleanInkAnnotations)
        try container.encode(cleanHiddenText, forKey: .cleanHiddenText)
        try container.encode(cleanInvisibleObjects, forKey: .cleanInvisibleObjects)
        try container.encode(cleanHeadersFooters, forKey: .cleanHeadersFooters)
        try container.encode(cleanWatermarks, forKey: .cleanWatermarks)

        try container.encode(cleanThumbnail, forKey: .cleanThumbnail)
        try container.encode(cleanHyperlinkURLs, forKey: .cleanHyperlinkURLs)
        try container.encode(cleanAltText, forKey: .cleanAltText)
        try container.encode(cleanOLEObjects, forKey: .cleanOLEObjects)
        try container.encode(cleanVBAMacros, forKey: .cleanVBAMacros)
        try container.encode(cleanDigitalSignatures, forKey: .cleanDigitalSignatures)
        try container.encode(cleanPrinterSettings, forKey: .cleanPrinterSettings)
        try container.encode(cleanEmbeddedFonts, forKey: .cleanEmbeddedFonts)
        try container.encode(cleanGlossary, forKey: .cleanGlossary)
        try container.encode(cleanFastSaveData, forKey: .cleanFastSaveData)

        try container.encode(cleanExternalLinks, forKey: .cleanExternalLinks)
        try container.encode(cleanUNCPaths, forKey: .cleanUNCPaths)
        try container.encode(cleanUserPaths, forKey: .cleanUserPaths)
        try container.encode(cleanInternalURLs, forKey: .cleanInternalURLs)
        try container.encode(cleanOLESources, forKey: .cleanOLESources)
        try container.encode(cleanImageEXIF, forKey: .cleanImageEXIF)
        try container.encode(cleanStyleNames, forKey: .cleanStyleNames)
        try container.encode(cleanChartLabels, forKey: .cleanChartLabels)
        try container.encode(cleanFormDefaults, forKey: .cleanFormDefaults)
        try container.encode(cleanLanguageSettings, forKey: .cleanLanguageSettings)
        try container.encode(cleanActiveX, forKey: .cleanActiveX)
        try container.encode(cleanCustomXMLParts, forKey: .cleanCustomXMLParts)
        try container.encode(cleanNonstandardXML, forKey: .cleanNonstandardXML)
        try container.encode(cleanMicrosoftExtensionXML, forKey: .cleanMicrosoftExtensionXML)
        try container.encode(cleanUnknownRelationships, forKey: .cleanUnknownRelationships)
        try container.encode(cleanOrphanedParts, forKey: .cleanOrphanedParts)
        try container.encode(cleanAlternateContent, forKey: .cleanAlternateContent)

        try container.encode(cleanPeopleIdentities, forKey: .cleanPeopleIdentities)
        try container.encode(anonymizeRevisionAuthors, forKey: .anonymizeRevisionAuthors)
        try container.encode(cleanEditorPermissions, forKey: .cleanEditorPermissions)
        try container.encode(cleanParaIDs, forKey: .cleanParaIDs)
        try container.encode(cleanNumberingIDs, forKey: .cleanNumberingIDs)
        try container.encode(cleanEditorState, forKey: .cleanEditorState)
        try container.encode(cleanStyleFingerprint, forKey: .cleanStyleFingerprint)
        try container.encode(cleanFontFingerprint, forKey: .cleanFontFingerprint)
        try container.encode(cleanThemeIdentity, forKey: .cleanThemeIdentity)
        try container.encode(cleanBookmarksAuto, forKey: .cleanBookmarksAuto)
        try container.encode(cleanIdentityFields, forKey: .cleanIdentityFields)
        try container.encode(cleanFieldCaches, forKey: .cleanFieldCaches)
        try container.encode(cleanHiddenPasteProvenance, forKey: .cleanHiddenPasteProvenance)
        try container.encode(cleanOriginalFilenames, forKey: .cleanOriginalFilenames)
        try container.encode(cleanDublinCoreExtended, forKey: .cleanDublinCoreExtended)
        try container.encode(cleanSensitivityLabels, forKey: .cleanSensitivityLabels)
        try container.encode(normalizeContainer, forKey: .normalizeContainer)
        try container.encode(scrubNestedPackages, forKey: .scrubNestedPackages)
        try container.encode(cleanChartCaches, forKey: .cleanChartCaches)
        try container.encode(cleanWebExtensions, forKey: .cleanWebExtensions)
        try container.encode(cleanAltChunks, forKey: .cleanAltChunks)
        try container.encode(cleanSubDocuments, forKey: .cleanSubDocuments)
        try container.encode(replaceUnparseableMedia, forKey: .replaceUnparseableMedia)
    }

    // MARK: - Persistence

    static func load(defaults: UserDefaults = .standard) -> MetadataCleaningSettings {
        guard let data = defaults.data(forKey: DefaultsKey.metadataCleaningSettings.key),
              let settings = try? JSONDecoder().decode(MetadataCleaningSettings.self, from: data)
        else {
            return .default
        }
        return settings
    }

    func save(defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(self) {
            defaults.set(data, forKey: DefaultsKey.metadataCleaningSettings.key)
        }
    }

    // MARK: - CLI Arguments

    /// Generates CLI arguments for passing to Python
    func toCLIArguments() -> [String] {
        var args: [String] = []

        // Explicitly signal 'None' preset for robust handling
        if self == MetadataCleaningSettings.none {
            args.append("--preset-none")
        }

        // Only pass fields that are OFF (to minimize arg list)
        if !cleanCompany {
            args.append("--no-clean-company")
        }
        if !cleanManager {
            args.append("--no-clean-manager")
        }
        if !cleanTotalEditingTime {
            args.append("--no-clean-editing-time")
        }
        if !cleanApplication {
            args.append("--no-clean-application")
        }
        if !cleanAppVersion {
            args.append("--no-clean-app-version")
        }
        if !cleanTemplate {
            args.append("--no-clean-template")
        }
        if !cleanHyperlinkBase {
            args.append("--no-clean-hyperlink-base")
        }
        if !cleanStatistics {
            args.append("--no-clean-statistics")
        }
        if !cleanDocSecurity {
            args.append("--no-clean-doc-security")
        }
        if !cleanAuthor {
            args.append("--no-clean-author")
        }
        if !cleanLastModifiedBy {
            args.append("--no-clean-last-modified-by")
        }
        if !cleanTitle {
            args.append("--no-clean-title")
        }
        if !cleanSubject {
            args.append("--no-clean-subject")
        }
        if !cleanKeywords {
            args.append("--no-clean-keywords")
        }
        if !cleanComments {
            args.append("--no-clean-comments")
        }
        if !cleanCategory {
            args.append("--no-clean-category")
        }
        if !cleanContentStatus {
            args.append("--no-clean-content-status")
        }
        if !cleanCreatedDate {
            args.append("--no-clean-created-date")
        }
        if !cleanModifiedDate {
            args.append("--no-clean-modified-date")
        }
        if !cleanLastPrinted {
            args.append("--no-clean-last-printed")
        }
        if !cleanRevisionNumber {
            args.append("--no-clean-revision")
        }
        if !cleanIdentifier {
            args.append("--no-clean-identifier")
        }
        if !cleanLanguage {
            args.append("--no-clean-language")
        }
        if !cleanVersion {
            args.append("--no-clean-version")
        }
        if !cleanCustomProperties {
            args.append("--no-clean-custom-props")
        }
        if !cleanReviewCommentsVisible {
            args.append("--no-clean-review-comments-visible")
        }
        if !cleanReviewCommentsHidden {
            args.append("--no-clean-review-comments-hidden")
        }
        if !cleanTrackChanges {
            args.append("--no-clean-track-changes")
        }
        if !cleanRSIDs {
            args.append("--no-clean-rsids")
        }
        if !cleanDocumentGUID {
            args.append("--no-clean-guid")
        }
        if !cleanMailMerge {
            args.append("--no-clean-mail-merge")
        }
        if !cleanDataBindings {
            args.append("--no-clean-data-bindings")
        }
        if !cleanDocumentVersions {
            args.append("--no-clean-doc-versions")
        }
        if !cleanInkAnnotations {
            args.append("--no-clean-ink-annotations")
        }
        if !cleanHiddenText {
            args.append("--no-clean-hidden-text")
        }
        if !cleanInvisibleObjects {
            args.append("--no-clean-invisible-objects")
        }
        if !cleanHeadersFooters {
            args.append("--no-clean-headers-footers")
        }
        if !cleanWatermarks {
            args.append("--no-clean-watermarks")
        }
        if !cleanThumbnail {
            args.append("--no-clean-thumbnail")
        }
        if !cleanHyperlinkURLs {
            args.append("--no-clean-hyperlinks")
        }
        if !cleanAltText {
            args.append("--no-clean-alt-text")
        }
        if !cleanOLEObjects {
            args.append("--no-clean-ole")
        }
        if !cleanVBAMacros {
            args.append("--no-clean-macros")
        }
        if !cleanDigitalSignatures {
            args.append("--no-clean-signatures")
        }
        if !cleanPrinterSettings {
            args.append("--no-clean-printer")
        }
        if !cleanEmbeddedFonts {
            args.append("--no-clean-fonts")
        }
        if !cleanGlossary {
            args.append("--no-clean-glossary")
        }
        if !cleanFastSaveData {
            args.append("--no-clean-fast-save")
        }

        // Advanced hardening
        if !cleanExternalLinks {
            args.append("--no-clean-ext-links")
        }
        if !cleanUNCPaths {
            args.append("--no-clean-unc-paths")
        }
        if !cleanUserPaths {
            args.append("--no-clean-user-paths")
        }
        if !cleanInternalURLs {
            args.append("--no-clean-internal-urls")
        }
        if !cleanOLESources {
            args.append("--no-clean-ole-sources")
        }
        if !cleanImageEXIF {
            args.append("--no-clean-exif")
        }
        if !cleanStyleNames {
            args.append("--no-clean-style-names")
        }
        if !cleanChartLabels {
            args.append("--no-clean-chart-labels")
        }
        if !cleanFormDefaults {
            args.append("--no-clean-form-defaults")
        }
        if !cleanLanguageSettings {
            args.append("--no-clean-language-settings")
        }
        if !cleanActiveX {
            args.append("--no-clean-activex")
        }
        if !cleanCustomXMLParts {
            args.append("--no-clean-custom-xml-parts")
        }
        if !cleanNonstandardXML {
            args.append("--no-clean-nonstandard-xml")
        }
        if !cleanMicrosoftExtensionXML {
            args.append("--no-clean-microsoft-extensions")
        }
        if !cleanUnknownRelationships {
            args.append("--no-clean-unknown-rels")
        }
        if !cleanOrphanedParts {
            args.append("--no-clean-orphaned-parts")
        }
        if !cleanAlternateContent {
            args.append("--no-clean-alternate-content")
        }

        // Hidden settings (App Props / structure)
        if !cleanScaleCrop {
            args.append("--no-clean-scale-crop")
        }
        if !cleanLinksUpToDate {
            args.append("--no-clean-links-up-to-date")
        }
        if !cleanSharedDoc {
            args.append("--no-clean-shared-doc")
        }
        if !cleanHyperlinksChanged {
            args.append("--no-clean-hyperlinks-changed")
        }
        if !cleanSpellGrammarState {
            args.append("--no-clean-spell-grammar")
        }
        if !cleanDocumentVariables {
            args.append("--no-clean-doc-vars")
        }

        // Fingerprints & Identifiers and Container & Nested Content (P2-P6). The
        // settings JSON already carries all 93 fields; these flags keep the CLI
        // channel a complete second expression of the same choice rather than a
        // 71-field subset of it.
        if !cleanPeopleIdentities {
            args.append("--no-clean-people-identities")
        }
        if !anonymizeRevisionAuthors {
            args.append("--no-anonymize-revision-authors")
        }
        if !cleanEditorPermissions {
            args.append("--no-clean-editor-permissions")
        }
        if !cleanParaIDs {
            args.append("--no-clean-para-ids")
        }
        if !cleanNumberingIDs {
            args.append("--no-clean-numbering-ids")
        }
        if !cleanEditorState {
            args.append("--no-clean-editor-state")
        }
        if !cleanStyleFingerprint {
            args.append("--no-clean-style-fingerprint")
        }
        if !cleanFontFingerprint {
            args.append("--no-clean-font-fingerprint")
        }
        if !cleanThemeIdentity {
            args.append("--no-clean-theme-identity")
        }
        if !cleanBookmarksAuto {
            args.append("--no-clean-bookmarks-auto")
        }
        if !cleanIdentityFields {
            args.append("--no-clean-identity-fields")
        }
        if !cleanFieldCaches {
            args.append("--no-clean-field-caches")
        }
        if !cleanHiddenPasteProvenance {
            args.append("--no-clean-hidden-paste-provenance")
        }
        if !cleanOriginalFilenames {
            args.append("--no-clean-original-filenames")
        }
        if !cleanDublinCoreExtended {
            args.append("--no-clean-dublin-core-extended")
        }
        if !cleanSensitivityLabels {
            args.append("--no-clean-sensitivity-labels")
        }
        if !normalizeContainer {
            args.append("--no-normalize-container")
        }
        if !scrubNestedPackages {
            args.append("--no-scrub-nested-packages")
        }
        if !cleanChartCaches {
            args.append("--no-clean-chart-caches")
        }
        if !cleanWebExtensions {
            args.append("--no-clean-web-extensions")
        }
        if !cleanAltChunks {
            args.append("--no-clean-alt-chunks")
        }
        if !cleanSubDocuments {
            args.append("--no-clean-sub-documents")
        }
        if !replaceUnparseableMedia {
            args.append("--no-replace-unparseable-media")
        }

        return args
    }

    /// Full settings payload for Python environment transport.
    func toEnvironmentJSON() -> String? {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        guard let data = try? encoder.encode(self) else { return nil }
        return String(data: data, encoding: .utf8)
    }
}
