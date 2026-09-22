import Foundation

/// Swift mirror of the frozen v2 metadata-inventory contract
/// (`src/python/marcut/inventory_schema.py`, `docs/design/metadata_inventory_v2.md`,
/// ADR 0001). Python is authoritative: every field name, optionality and enum
/// member here is copied from that module, never invented on this side.
///
/// Three decoding rules make this mirror survive a newer Python without a
/// version bump, which is exactly what the contract freeze promises (later
/// phases may only *add* probe ids, glossary keys, setting names and enum
/// members):
///
/// 1. Every closed vocabulary is a `TolerantStringEnum`, so an unrecognized raw
///    value decodes to `.unknown` instead of failing the whole document.
/// 2. Every array is `decodeIfPresent ?? []` and every scalar except
///    `inventory_version`/`mode` is optional, so a section Python has not
///    populated yet (P2/P7 fill `integrity`, `sessions`, `residuals`,
///    `content_leakage`, `correlation_ids`) decodes as empty, not as an error.
/// 3. Timestamps stay `String`; the `Date` is parsed lazily and a value Foundation
///    cannot parse yields `nil` rather than failing the decode.
///
/// Decodable only -- nothing on the Swift side writes an inventory.

// MARK: - Tolerant enums

/// A closed string vocabulary that decodes an unrecognized raw value to
/// `.unknown` rather than throwing. Contract additions on the Python side
/// (new enum members) must never break an older reader.
protocol TolerantStringEnum: RawRepresentable, Decodable, Hashable {
    static var unknown: Self { get }
}

extension TolerantStringEnum where RawValue == String {
    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: raw) ?? Self.unknown
    }
}

enum InventoryMode: String, TolerantStringEnum {
    case inspect
    case scrub
    case unknown
}

enum InventoryCategory: String, TolerantStringEnum {
    case identity
    case timestamps
    case locationsPaths = "locations_paths"
    case organization
    case softwareDevice = "software_device"
    case contentLeakage = "content_leakage"
    case correlationIDs = "correlation_ids"
    case container
    case unknown
}

/// `Comparable` by forensic weight: `.critical > .info`, matching
/// `inventory_schema.SEVERITY_ORDER` (which numbers them the other way round --
/// 0 is most severe -- so `rank` is negated below to keep `<` reading naturally).
enum InventorySeverity: String, TolerantStringEnum, Comparable {
    case critical
    case high
    case medium
    case low
    case info
    case unknown

    /// Descending-severity index, mirroring `inventory_schema.SEVERITY_ORDER`.
    /// `.unknown` sorts last, after `.info`.
    var order: Int {
        switch self {
        case .critical: 0
        case .high: 1
        case .medium: 2
        case .low: 3
        case .info: 4
        case .unknown: 5
        }
    }

    static func < (lhs: Self, rhs: Self) -> Bool {
        lhs.order > rhs.order
    }

    /// Most-severe-first order, the order the contract sorts observations in.
    static let displayOrder: [Self] = [.critical, .high, .medium, .low, .info, .unknown]
}

enum InventoryAction: String, TolerantStringEnum {
    case removed
    case replaced
    case anonymized
    case preserved
    case reportOnly = "report_only"
    case unsupported
    case failed
    case introduced
    case notPresent = "not_present"
    case unknown
}

enum InventoryLocatorKind: String, TolerantStringEnum {
    case zipEntry = "zip_entry"
    case xpath
    case attribute
    case byteRange = "byte_range"
    case cfbStream = "cfb_stream"
    case nested
    case field
    case rel
    case unknown
}

enum InventoryIdentityKind: String, TolerantStringEnum {
    case person
    case email
    case username
    case org
    case tenant
    case device
    case accountID = "account_id"
    case unknown
}

enum InventoryIdentityConfidence: String, TolerantStringEnum {
    case exact
    case derived
    case unknown
}

enum InventoryLocationKind: String, TolerantStringEnum {
    case windowsPath = "windows_path"
    case posixPath = "posix_path"
    case uncPath = "unc_path"
    case url
    case mailMergeSource = "mail_merge_source"
    case templatePath = "template_path"
    case other
    case unknown
}

enum InventoryTimelineKind: String, TolerantStringEnum {
    case created
    case modified
    case printed
    case revision
    case comment
    case session
    case zipEntry = "zip_entry"
    case other
    case unknown
}

/// Not a `TolerantStringEnum`: Python's `TimePrecision.UNKNOWN` ("unknown") is a
/// genuine, meaningful value (the producer really does not know the precision),
/// distinct from this reader falling back on a raw value it has never seen at
/// all. `.other(String)` carries that fallback's raw string so it stays
/// nameable in the explorer instead of colliding with the real `.unknown` case
/// (F10).
enum InventoryTimePrecision: Hashable {
    case second
    case minute
    case day
    /// Python's genuine `TimePrecision.UNKNOWN`.
    case unknown
    /// A raw value this reader does not recognize as one of the contract's
    /// named `TimePrecision` members, carried verbatim.
    case other(String)

    init(rawValue raw: String) {
        switch raw {
        case "second": self = .second
        case "minute": self = .minute
        case "day": self = .day
        case "unknown": self = .unknown
        default: self = .other(raw)
        }
    }

    var rawValue: String {
        switch self {
        case .second: "second"
        case .minute: "minute"
        case .day: "day"
        case .unknown: "unknown"
        case let .other(raw): raw
        }
    }
}

extension InventoryTimePrecision: Decodable {
    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self.init(rawValue: raw)
    }
}

enum InventorySessionOrdering: String, TolerantStringEnum {
    case settingsRsidsOrderHeuristic = "settings_rsids_order_heuristic"
    case documentOrder = "document_order"
    case unknown
}

/// Mirrors `docx_pkg/opc/package.PartKind`. The contract types `PackagePart.kind`
/// as a plain `Optional[str]`, so this stays tolerant in the same way the closed
/// vocabularies do. Not a `TolerantStringEnum`: Python's `PartKind` has no
/// `unknown` member at all (its own catch-all is `.other`), so a raw value this
/// reader has never seen carries its original string in `.unknown(String)`
/// rather than colliding with a real Python value -- unrecognized kinds stay
/// nameable in the explorer instead of showing a bare "unknown" (F10).
enum InventoryPartKind: Hashable {
    case contentTypes
    case relationships
    case docProps
    case thumbnail
    case document
    case story
    case settings
    case styles
    case numbering
    case fontTable
    case webSettings
    case theme
    case comments
    case people
    case glossary
    case chart
    case diagram
    case customXML
    case media
    case embedding
    case embeddedFont
    case vba
    case activeX
    case printerSettings
    case signature
    case ink
    case versions
    case webExtension
    case labelInfo
    case trash
    case other
    /// A raw value this reader does not recognize as one of the contract's
    /// named `PartKind` members, carried verbatim (the contract freeze permits
    /// new members without a version bump).
    case unknown(String)

    init(rawValue raw: String) {
        switch raw {
        case "content_types": self = .contentTypes
        case "relationships": self = .relationships
        case "doc_props": self = .docProps
        case "thumbnail": self = .thumbnail
        case "document": self = .document
        case "story": self = .story
        case "settings": self = .settings
        case "styles": self = .styles
        case "numbering": self = .numbering
        case "font_table": self = .fontTable
        case "web_settings": self = .webSettings
        case "theme": self = .theme
        case "comments": self = .comments
        case "people": self = .people
        case "glossary": self = .glossary
        case "chart": self = .chart
        case "diagram": self = .diagram
        case "custom_xml": self = .customXML
        case "media": self = .media
        case "embedding": self = .embedding
        case "embedded_font": self = .embeddedFont
        case "vba": self = .vba
        case "activex": self = .activeX
        case "printer_settings": self = .printerSettings
        case "signature": self = .signature
        case "ink": self = .ink
        case "versions": self = .versions
        case "web_extension": self = .webExtension
        case "label_info": self = .labelInfo
        case "trash": self = .trash
        case "other": self = .other
        default: self = .unknown(raw)
        }
    }

    var rawValue: String {
        switch self {
        case .contentTypes: "content_types"
        case .relationships: "relationships"
        case .docProps: "doc_props"
        case .thumbnail: "thumbnail"
        case .document: "document"
        case .story: "story"
        case .settings: "settings"
        case .styles: "styles"
        case .numbering: "numbering"
        case .fontTable: "font_table"
        case .webSettings: "web_settings"
        case .theme: "theme"
        case .comments: "comments"
        case .people: "people"
        case .glossary: "glossary"
        case .chart: "chart"
        case .diagram: "diagram"
        case .customXML: "custom_xml"
        case .media: "media"
        case .embedding: "embedding"
        case .embeddedFont: "embedded_font"
        case .vba: "vba"
        case .activeX: "activex"
        case .printerSettings: "printer_settings"
        case .signature: "signature"
        case .ink: "ink"
        case .versions: "versions"
        case .webExtension: "web_extension"
        case .labelInfo: "label_info"
        case .trash: "trash"
        case .other: "other"
        case let .unknown(raw): raw
        }
    }
}

extension InventoryPartKind: Decodable {
    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self.init(rawValue: raw)
    }
}

// MARK: - Timestamps

/// A contract timestamp: the raw string exactly as Python wrote it, plus a
/// lazily-parsed `Date`. Parsing is deliberately separate from decoding -- an
/// unparseable timestamp is data the explorer still shows verbatim, never a
/// reason to fail the whole inventory.
struct InventoryTimestamp: Decodable, Hashable, CustomStringConvertible {
    let raw: String

    init(raw: String) {
        self.raw = raw
    }

    init(from decoder: Decoder) throws {
        raw = try decoder.singleValueContainer().decode(String.self)
    }

    var description: String { raw }

    /// `nil` when Foundation cannot parse `raw`. Parsed on demand; callers that
    /// need it repeatedly (a sort key, say) should hoist it into a local.
    var date: Date? { Self.parse(raw) }

    private static let lock = NSLock()
    private static let fractional: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    private static let plain: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter
    }()

    /// Accepts ISO-8601 with or without fractional seconds, with `Z` or a numeric
    /// offset, and (Python's `datetime.isoformat()` on a naive value) with no zone
    /// at all -- the last is read as UTC, which is what `build_inventory` writes.
    /// `ISO8601DateFormatter` is not documented thread-safe, hence the lock.
    static func parse(_ raw: String) -> Date? {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return nil }
        let candidates: [String] = hasZoneDesignator(trimmed) ? [trimmed] : [trimmed + "Z"]

        lock.lock()
        defer { lock.unlock() }
        for candidate in candidates {
            if let date = fractional.date(from: candidate) ?? plain.date(from: candidate) {
                return date
            }
        }
        return nil
    }

    private static func hasZoneDesignator(_ value: String) -> Bool {
        if value.hasSuffix("Z") || value.hasSuffix("z") { return true }
        // A trailing numeric offset (+HH:MM / -HHMM) only ever appears after the
        // time, so look past the date's own hyphens.
        guard let timeStart = value.firstIndex(of: "T") else { return false }
        let time = value[timeStart...]
        return time.contains("+") || time.contains("-")
    }
}

/// A reference to the inspected (or produced) document. The contract is moving
/// from a bare absolute-path string to an object carrying `file_name` and
/// `sha256` -- an absolute path is itself a location leak -- so this decodes
/// either shape and exposes both views.
struct InventoryDocumentRef: Decodable, Hashable {
    /// The whole string, when Python wrote the pre-object shape.
    let path: String?
    let fileName: String?
    let sha256: String?

    enum CodingKeys: String, CodingKey {
        case fileName = "file_name"
        case sha256
        case path
    }

    init(from decoder: Decoder) throws {
        if let single = try? decoder.singleValueContainer(), let raw = try? single.decode(String.self) {
            path = raw
            fileName = (raw as NSString).lastPathComponent
            sha256 = nil
            return
        }
        let container = try decoder.container(keyedBy: CodingKeys.self)
        path = try container.decodeIfPresent(String.self, forKey: .path)
        fileName = try container.decodeIfPresent(String.self, forKey: .fileName)
        sha256 = try container.decodeIfPresent(String.self, forKey: .sha256)
    }

    /// What the explorer shows: the file name when one is known, else whatever
    /// string the report carried.
    var displayName: String {
        fileName ?? path ?? ""
    }
}

// MARK: - Leaf models

struct InventoryLocator: Decodable, Hashable {
    let kind: InventoryLocatorKind
    let value: String
    let nestedPath: String?

    enum CodingKeys: String, CodingKey {
        case kind
        case value
        case nestedPath = "nested_path"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        kind = try container.decodeIfPresent(InventoryLocatorKind.self, forKey: .kind) ?? .unknown
        value = try container.decodeIfPresent(String.self, forKey: .value) ?? ""
        nestedPath = try container.decodeIfPresent(String.self, forKey: .nestedPath)
    }
}

struct InventoryObservation: Decodable, Identifiable {
    let id: String
    let probeID: String
    let surface: String
    let category: InventoryCategory
    let severity: InventorySeverity
    let part: String?
    let locator: InventoryLocator?
    /// `before`/`after` are `Any` in the contract (a string, a number, a list of
    /// samples, ...), so they stay `JSONValue` here rather than being flattened.
    let before: JSONValue?
    let after: JSONValue?
    let count: Int?
    let samples: [JSONValue]
    let action: InventoryAction
    let setting: String?
    let settingEnabled: Bool?
    let evidence: [String]
    let glossaryKey: String?
    let explanation: String?
    let identityRefs: [String]
    let timelineRefs: [String]
    let locationRefs: [String]

    enum CodingKeys: String, CodingKey {
        case id
        case probeID = "probe_id"
        case surface
        case category
        case severity
        case part
        case locator
        case before
        case after
        case count
        case samples
        case action
        case setting
        case settingEnabled = "setting_enabled"
        case evidence
        case glossaryKey = "glossary_key"
        case explanation
        case identityRefs = "identity_refs"
        case timelineRefs = "timeline_refs"
        case locationRefs = "location_refs"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        probeID = try container.decodeIfPresent(String.self, forKey: .probeID) ?? ""
        surface = try container.decodeIfPresent(String.self, forKey: .surface) ?? ""
        category = try container.decodeIfPresent(InventoryCategory.self, forKey: .category) ?? .unknown
        severity = try container.decodeIfPresent(InventorySeverity.self, forKey: .severity) ?? .unknown
        part = try container.decodeIfPresent(String.self, forKey: .part)
        locator = try container.decodeIfPresent(InventoryLocator.self, forKey: .locator)
        before = try container.decodeIfPresent(JSONValue.self, forKey: .before)
        after = try container.decodeIfPresent(JSONValue.self, forKey: .after)
        count = try container.decodeIfPresent(Int.self, forKey: .count)
        samples = try container.decodeIfPresent([JSONValue].self, forKey: .samples) ?? []
        action = try container.decodeIfPresent(InventoryAction.self, forKey: .action) ?? .unknown
        setting = try container.decodeIfPresent(String.self, forKey: .setting)
        settingEnabled = try container.decodeIfPresent(Bool.self, forKey: .settingEnabled)
        evidence = try container.decodeIfPresent([String].self, forKey: .evidence) ?? []
        glossaryKey = try container.decodeIfPresent(String.self, forKey: .glossaryKey)
        explanation = try container.decodeIfPresent(String.self, forKey: .explanation)
        identityRefs = try container.decodeIfPresent([String].self, forKey: .identityRefs) ?? []
        timelineRefs = try container.decodeIfPresent([String].self, forKey: .timelineRefs) ?? []
        locationRefs = try container.decodeIfPresent([String].self, forKey: .locationRefs) ?? []
    }
}

struct InventoryIdentity: Decodable, Identifiable {
    let id: String
    let kind: InventoryIdentityKind
    let value: String
    let normalized: String
    let roles: [String]
    let sources: [String]
    let confidence: InventoryIdentityConfidence

    enum CodingKeys: String, CodingKey {
        case id, kind, value, normalized, roles, sources, confidence
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        kind = try container.decodeIfPresent(InventoryIdentityKind.self, forKey: .kind) ?? .unknown
        value = try container.decodeIfPresent(String.self, forKey: .value) ?? ""
        normalized = try container.decodeIfPresent(String.self, forKey: .normalized) ?? ""
        roles = try container.decodeIfPresent([String].self, forKey: .roles) ?? []
        sources = try container.decodeIfPresent([String].self, forKey: .sources) ?? []
        confidence = try container.decodeIfPresent(InventoryIdentityConfidence.self, forKey: .confidence) ?? .exact
    }
}

struct InventoryTimelineEvent: Decodable, Identifiable {
    let id: String
    let tsRaw: String
    let tsISO: InventoryTimestamp?
    let tzKnown: Bool
    let precision: InventoryTimePrecision
    let kind: InventoryTimelineKind
    let actor: String?
    let source: String
    /// How many identical events were folded into this one. Absent in the first
    /// v2 output, where every event stood for exactly one occurrence.
    let count: Int

    enum CodingKeys: String, CodingKey {
        case id
        case tsRaw = "ts_raw"
        case tsISO = "ts_iso"
        case tzKnown = "tz_known"
        case precision
        case kind
        case actor
        case source
        case count
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        tsRaw = try container.decodeIfPresent(String.self, forKey: .tsRaw) ?? ""
        tsISO = try container.decodeIfPresent(InventoryTimestamp.self, forKey: .tsISO)
        tzKnown = try container.decodeIfPresent(Bool.self, forKey: .tzKnown) ?? false
        precision = try container.decodeIfPresent(InventoryTimePrecision.self, forKey: .precision) ?? .unknown
        kind = try container.decodeIfPresent(InventoryTimelineKind.self, forKey: .kind) ?? .other
        actor = try container.decodeIfPresent(String.self, forKey: .actor)
        source = try container.decodeIfPresent(String.self, forKey: .source) ?? ""
        count = try container.decodeIfPresent(Int.self, forKey: .count) ?? 1
    }

    /// The best `Date` available: the parsed ISO form, else a parse of the raw
    /// value, else `nil` (an unparseable timestamp the explorer shows as text).
    var date: Date? { tsISO?.date ?? InventoryTimestamp.parse(tsRaw) }
}

struct InventoryLocation: Decodable, Identifiable {
    let id: String
    let value: String
    let kind: InventoryLocationKind
    let derivedUsername: String?
    let derivedHost: String?
    let sources: [String]

    enum CodingKeys: String, CodingKey {
        case id
        case value
        case kind
        case derivedUsername = "derived_username"
        case derivedHost = "derived_host"
        case sources
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        value = try container.decodeIfPresent(String.self, forKey: .value) ?? ""
        kind = try container.decodeIfPresent(InventoryLocationKind.self, forKey: .kind) ?? .other
        derivedUsername = try container.decodeIfPresent(String.self, forKey: .derivedUsername)
        derivedHost = try container.decodeIfPresent(String.self, forKey: .derivedHost)
        sources = try container.decodeIfPresent([String].self, forKey: .sources) ?? []
    }
}

struct InventorySoftwareFingerprint: Decodable {
    let application: String?
    let appVersion: String?
    /// An OOXML compatibility level. Written as a string in the first v2 output
    /// and as an integer afterwards; either decodes.
    let compatMode: String?
    let mcIgnorable: [String: String]
    /// `Dict[str, Any]` in the contract -- deliberately open, so it stays `JSONValue`.
    let zipProducer: [String: JSONValue]
    let xmlDeclarations: [String: String]
    let themeFamily: String?
    let latentStylesCount: Int?
    let fontTableSize: Int?
    let embeddedFonts: Int?
    let osGuess: String?
    let producerGuess: String?
    /// Kept as the raw string rather than an enum: the contract has written both
    /// a derivation label (`derived`/`none`) and a confidence level
    /// (`high`/`medium`/`low`) here, and neither set is worth losing to an
    /// `.unknown` case.
    let confidence: String?
    let evidence: [String]

    enum CodingKeys: String, CodingKey {
        case application
        case appVersion = "app_version"
        case compatMode = "compat_mode"
        case mcIgnorable = "mc_ignorable"
        case zipProducer = "zip_producer"
        case xmlDeclarations = "xml_declarations"
        case themeFamily = "theme_family"
        case latentStylesCount = "latent_styles_count"
        case fontTableSize = "font_table_size"
        case embeddedFonts = "embedded_fonts"
        case osGuess = "os_guess"
        case producerGuess = "producer_guess"
        case confidence
        case evidence
    }

    init() {
        application = nil
        appVersion = nil
        compatMode = nil
        mcIgnorable = [:]
        zipProducer = [:]
        xmlDeclarations = [:]
        themeFamily = nil
        latentStylesCount = nil
        fontTableSize = nil
        embeddedFonts = nil
        osGuess = nil
        producerGuess = nil
        confidence = nil
        evidence = []
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        application = try container.decodeIfPresent(String.self, forKey: .application)
        appVersion = try container.decodeIfPresent(String.self, forKey: .appVersion)
        if let raw = try? container.decodeIfPresent(String.self, forKey: .compatMode) {
            compatMode = raw
        } else if let number = try container.decodeIfPresent(Int.self, forKey: .compatMode) {
            compatMode = String(number)
        } else {
            compatMode = nil
        }
        mcIgnorable = try container.decodeIfPresent([String: String].self, forKey: .mcIgnorable) ?? [:]
        zipProducer = try container.decodeIfPresent([String: JSONValue].self, forKey: .zipProducer) ?? [:]
        xmlDeclarations = try container.decodeIfPresent([String: String].self, forKey: .xmlDeclarations) ?? [:]
        themeFamily = try container.decodeIfPresent(String.self, forKey: .themeFamily)
        latentStylesCount = try container.decodeIfPresent(Int.self, forKey: .latentStylesCount)
        fontTableSize = try container.decodeIfPresent(Int.self, forKey: .fontTableSize)
        embeddedFonts = try container.decodeIfPresent(Int.self, forKey: .embeddedFonts)
        osGuess = try container.decodeIfPresent(String.self, forKey: .osGuess)
        producerGuess = try container.decodeIfPresent(String.self, forKey: .producerGuess)
        confidence = try container.decodeIfPresent(String.self, forKey: .confidence)
        evidence = try container.decodeIfPresent([String].self, forKey: .evidence) ?? []
    }
}

struct InventorySession: Decodable, Identifiable {
    let index: Int
    let rsid: String
    let isRoot: Bool
    let listedInSettings: Bool
    let charCount: Int
    let deletedCharCount: Int
    let paragraphCount: Int
    let runCount: Int
    let rprChangeCount: Int
    let paragraphRefs: [Int]
    let changeRefs: [String]
    let authors: [String]
    let dateHint: InventoryTimestamp?

    var id: Int { index }

    enum CodingKeys: String, CodingKey {
        case index
        case rsid
        case isRoot = "is_root"
        case listedInSettings = "listed_in_settings"
        case charCount = "char_count"
        case deletedCharCount = "deleted_char_count"
        case paragraphCount = "paragraph_count"
        case runCount = "run_count"
        case rprChangeCount = "rpr_change_count"
        case paragraphRefs = "paragraph_refs"
        case changeRefs = "change_refs"
        case authors
        case dateHint = "date_hint"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        index = try container.decodeIfPresent(Int.self, forKey: .index) ?? 0
        rsid = try container.decodeIfPresent(String.self, forKey: .rsid) ?? ""
        isRoot = try container.decodeIfPresent(Bool.self, forKey: .isRoot) ?? false
        listedInSettings = try container.decodeIfPresent(Bool.self, forKey: .listedInSettings) ?? false
        charCount = try container.decodeIfPresent(Int.self, forKey: .charCount) ?? 0
        deletedCharCount = try container.decodeIfPresent(Int.self, forKey: .deletedCharCount) ?? 0
        paragraphCount = try container.decodeIfPresent(Int.self, forKey: .paragraphCount) ?? 0
        runCount = try container.decodeIfPresent(Int.self, forKey: .runCount) ?? 0
        rprChangeCount = try container.decodeIfPresent(Int.self, forKey: .rprChangeCount) ?? 0
        paragraphRefs = try container.decodeIfPresent([Int].self, forKey: .paragraphRefs) ?? []
        changeRefs = try container.decodeIfPresent([String].self, forKey: .changeRefs) ?? []
        authors = try container.decodeIfPresent([String].self, forKey: .authors) ?? []
        dateHint = try container.decodeIfPresent(InventoryTimestamp.self, forKey: .dateHint)
    }
}

/// One paragraph's excerpt inside a `SessionMap`.
///
/// **Not in the frozen contract.** `inventory_schema.SessionMap` (P7) carries no
/// `samples[]` today, so this always decodes to an empty list. It is mirrored now
/// because the Sessions section's paragraph popover is only worth opening if it can
/// show the text the paragraph contains, and the explorer should light that up the
/// day Python emits it rather than needing a second Swift change. Until then the
/// popover says "no sample" -- see the S5 deviations in
/// `docs/design/metadata_inventory_v2.md`.
struct InventorySessionSample: Decodable {
    let paragraphIndex: Int
    let sessionIndex: Int?
    let excerpt: String

    enum CodingKeys: String, CodingKey {
        case paragraphIndex = "paragraph_index"
        case sessionIndex = "session_index"
        case excerpt
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        paragraphIndex = try container.decodeIfPresent(Int.self, forKey: .paragraphIndex) ?? -1
        sessionIndex = try container.decodeIfPresent(Int.self, forKey: .sessionIndex)
        excerpt = try container.decodeIfPresent(String.self, forKey: .excerpt) ?? ""
    }
}

struct InventorySessionMap: Decodable {
    let ordering: InventorySessionOrdering
    let rsidRoot: String?
    let sessions: [InventorySession]
    /// `[[session_or_-1, run_length], ...]`.
    let paragraphSessionsRLE: [[Int]]
    /// `[[part, first_index, count], ...]` -- mixed types, hence `JSONValue`.
    let paragraphParts: [[JSONValue]]
    let unlistedRsids: [String]
    let truncated: Bool
    /// Ahead of the contract; always empty today. See `InventorySessionSample`.
    let samples: [InventorySessionSample]

    enum CodingKeys: String, CodingKey {
        case ordering
        case rsidRoot = "rsid_root"
        case sessions
        case paragraphSessionsRLE = "paragraph_sessions_rle"
        case paragraphParts = "paragraph_parts"
        case unlistedRsids = "unlisted_rsids"
        case truncated
        case samples
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        ordering = try container.decodeIfPresent(InventorySessionOrdering.self, forKey: .ordering)
            ?? .settingsRsidsOrderHeuristic
        rsidRoot = try container.decodeIfPresent(String.self, forKey: .rsidRoot)
        sessions = try container.decodeIfPresent([InventorySession].self, forKey: .sessions) ?? []
        paragraphSessionsRLE = try container.decodeIfPresent([[Int]].self, forKey: .paragraphSessionsRLE) ?? []
        paragraphParts = try container.decodeIfPresent([[JSONValue]].self, forKey: .paragraphParts) ?? []
        unlistedRsids = try container.decodeIfPresent([String].self, forKey: .unlistedRsids) ?? []
        truncated = try container.decodeIfPresent(Bool.self, forKey: .truncated) ?? false
        samples = try container.decodeIfPresent([InventorySessionSample].self, forKey: .samples) ?? []
    }
}

struct InventoryContentLeak: Decodable, Identifiable {
    let id: String
    let kind: String
    let part: String?
    let excerpt: String?
    let chars: Int?
    let scannedByRedaction: Bool
    let action: InventoryAction
    let source: String

    enum CodingKeys: String, CodingKey {
        case id
        case kind
        case part
        case excerpt
        case chars
        case scannedByRedaction = "scanned_by_redaction"
        case action
        case source
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        kind = try container.decodeIfPresent(String.self, forKey: .kind) ?? ""
        part = try container.decodeIfPresent(String.self, forKey: .part)
        excerpt = try container.decodeIfPresent(String.self, forKey: .excerpt)
        chars = try container.decodeIfPresent(Int.self, forKey: .chars)
        scannedByRedaction = try container.decodeIfPresent(Bool.self, forKey: .scannedByRedaction) ?? false
        action = try container.decodeIfPresent(InventoryAction.self, forKey: .action) ?? .reportOnly
        source = try container.decodeIfPresent(String.self, forKey: .source) ?? ""
    }
}

struct InventoryCorrelationID: Decodable, Identifiable {
    let id: String
    let kind: String
    let value: String
    let sources: [String]

    enum CodingKeys: String, CodingKey {
        case id, kind, value, sources
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        kind = try container.decodeIfPresent(String.self, forKey: .kind) ?? ""
        value = try container.decodeIfPresent(String.self, forKey: .value) ?? ""
        sources = try container.decodeIfPresent([String].self, forKey: .sources) ?? []
    }
}

struct InventoryPackagePart: Decodable, Identifiable {
    let name: String
    let contentType: String?
    let size: Int
    let sha256: String?
    let kind: InventoryPartKind?
    let nestedDepth: Int
    let mediaFormat: String?
    let zip: [String: JSONValue]
    let textExcerpt: String?
    let exportPath: String?

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name
        case contentType = "content_type"
        case size
        case sha256
        case kind
        case nestedDepth = "nested_depth"
        case mediaFormat = "media_format"
        case zip
        case textExcerpt = "text_excerpt"
        case exportPath = "export_path"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
        contentType = try container.decodeIfPresent(String.self, forKey: .contentType)
        size = try container.decodeIfPresent(Int.self, forKey: .size) ?? 0
        sha256 = try container.decodeIfPresent(String.self, forKey: .sha256)
        kind = try container.decodeIfPresent(InventoryPartKind.self, forKey: .kind)
        nestedDepth = try container.decodeIfPresent(Int.self, forKey: .nestedDepth) ?? 0
        mediaFormat = try container.decodeIfPresent(String.self, forKey: .mediaFormat)
        zip = try container.decodeIfPresent([String: JSONValue].self, forKey: .zip) ?? [:]
        textExcerpt = try container.decodeIfPresent(String.self, forKey: .textExcerpt)
        exportPath = try container.decodeIfPresent(String.self, forKey: .exportPath)
    }
}

struct InventoryPackageChangedPart: Decodable, Identifiable {
    let name: String
    let sizeBefore: Int
    let sizeAfter: Int
    let xml: [String: JSONValue]

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name
        case sizeBefore = "size_before"
        case sizeAfter = "size_after"
        case xml
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
        sizeBefore = try container.decodeIfPresent(Int.self, forKey: .sizeBefore) ?? 0
        sizeAfter = try container.decodeIfPresent(Int.self, forKey: .sizeAfter) ?? 0
        xml = try container.decodeIfPresent([String: JSONValue].self, forKey: .xml) ?? [:]
    }
}

struct InventoryPackageDiff: Decodable {
    let added: [String]
    let removed: [String]
    let changed: [InventoryPackageChangedPart]

    enum CodingKeys: String, CodingKey {
        case added, removed, changed
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        added = try container.decodeIfPresent([String].self, forKey: .added) ?? []
        removed = try container.decodeIfPresent([String].self, forKey: .removed) ?? []
        changed = try container.decodeIfPresent([InventoryPackageChangedPart].self, forKey: .changed) ?? []
    }
}

struct InventoryPackageSide: Decodable {
    let parts: [InventoryPackagePart]
    let partCount: Int
    let totalBytes: Int
    let nestedPackages: [String]
    let partsTruncated: Bool

    enum CodingKeys: String, CodingKey {
        case parts
        case partCount = "part_count"
        case totalBytes = "total_bytes"
        case nestedPackages = "nested_packages"
        case partsTruncated = "parts_truncated"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        parts = try container.decodeIfPresent([InventoryPackagePart].self, forKey: .parts) ?? []
        partCount = try container.decodeIfPresent(Int.self, forKey: .partCount) ?? 0
        totalBytes = try container.decodeIfPresent(Int.self, forKey: .totalBytes) ?? 0
        nestedPackages = try container.decodeIfPresent([String].self, forKey: .nestedPackages) ?? []
        partsTruncated = try container.decodeIfPresent(Bool.self, forKey: .partsTruncated) ?? false
    }
}

struct InventoryPackage: Decodable {
    let pre: InventoryPackageSide?
    let post: InventoryPackageSide?

    enum CodingKeys: String, CodingKey {
        case pre, post
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        pre = try container.decodeIfPresent(InventoryPackageSide.self, forKey: .pre)
        post = try container.decodeIfPresent(InventoryPackageSide.self, forKey: .post)
    }
}

struct InventoryIntegrityIssue: Decodable {
    let code: String
    let severity: InventorySeverity
    let part: String?
    let detail: String?
    let preexisting: Bool

    enum CodingKeys: String, CodingKey {
        case code, severity, part, detail, preexisting
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        code = try container.decodeIfPresent(String.self, forKey: .code) ?? ""
        severity = try container.decodeIfPresent(InventorySeverity.self, forKey: .severity) ?? .high
        part = try container.decodeIfPresent(String.self, forKey: .part)
        detail = try container.decodeIfPresent(String.self, forKey: .detail)
        preexisting = try container.decodeIfPresent(Bool.self, forKey: .preexisting) ?? false
    }
}

struct InventoryIntegrity: Decodable {
    let ok: Bool
    let issues: [InventoryIntegrityIssue]
    let checked: [String]

    enum CodingKeys: String, CodingKey {
        case ok, issues, checked
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        ok = try container.decodeIfPresent(Bool.self, forKey: .ok) ?? true
        issues = try container.decodeIfPresent([InventoryIntegrityIssue].self, forKey: .issues) ?? []
        checked = try container.decodeIfPresent([String].self, forKey: .checked) ?? []
    }
}

struct InventoryResidual: Decodable, Identifiable {
    let id: String
    let tokenClass: String
    let token: String
    let part: String?
    let locator: InventoryLocator?
    let encoding: String?
    let severity: InventorySeverity
    let identityRef: String?
    let expectedPreserved: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case tokenClass = "token_class"
        case token
        case part
        case locator
        case encoding
        case severity
        case identityRef = "identity_ref"
        case expectedPreserved = "expected_preserved"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decodeIfPresent(String.self, forKey: .id) ?? ""
        tokenClass = try container.decodeIfPresent(String.self, forKey: .tokenClass) ?? ""
        token = try container.decodeIfPresent(String.self, forKey: .token) ?? ""
        part = try container.decodeIfPresent(String.self, forKey: .part)
        locator = try container.decodeIfPresent(InventoryLocator.self, forKey: .locator)
        encoding = try container.decodeIfPresent(String.self, forKey: .encoding)
        severity = try container.decodeIfPresent(InventorySeverity.self, forKey: .severity) ?? .high
        identityRef = try container.decodeIfPresent(String.self, forKey: .identityRef)
        expectedPreserved = try container.decodeIfPresent(Bool.self, forKey: .expectedPreserved) ?? false
    }
}

struct InventoryForensicFinding: Decodable, Identifiable {
    let code: String
    let severity: InventorySeverity
    let title: String
    let detail: String
    let evidence: [String]

    var id: String { code }

    enum CodingKeys: String, CodingKey {
        case code, severity, title, detail, evidence
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        code = try container.decodeIfPresent(String.self, forKey: .code) ?? ""
        severity = try container.decodeIfPresent(InventorySeverity.self, forKey: .severity) ?? .medium
        title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
        detail = try container.decodeIfPresent(String.self, forKey: .detail) ?? ""
        evidence = try container.decodeIfPresent([String].self, forKey: .evidence) ?? []
    }
}

/// One identifier this document shares with at least one other document of the
/// batch it was processed in (coverage gap E). `meaning`/`strength` are the
/// engine's fixed vocabulary, kept as strings so a value this build does not know
/// still decodes and renders as its raw word.
struct InventoryLineageShared: Decodable, Identifiable, Hashable {
    let kind: String
    let value: String
    let documents: [InventoryDocumentRef]
    let meaning: String
    let strength: String

    var id: String { "\(kind)|\(value)" }

    enum CodingKeys: String, CodingKey {
        case kind, value, documents, meaning, strength
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        kind = try container.decodeIfPresent(String.self, forKey: .kind) ?? ""
        value = try container.decodeIfPresent(String.self, forKey: .value) ?? ""
        documents = try container.decodeIfPresent([InventoryDocumentRef].self, forKey: .documents) ?? []
        meaning = try container.decodeIfPresent(String.self, forKey: .meaning) ?? ""
        strength = try container.decodeIfPresent(String.self, forKey: .strength) ?? ""
    }
}

/// The batch-scoped identifier comparison the engine wrote into this report:
/// which other documents of the same run it was compared with, which were the
/// same bytes (listed, not compared), and every `(kind, value)` they share.
/// Present only on a report written by a batch of two or more.
struct InventoryLineage: Decodable {
    let batchID: String
    let comparedWith: [InventoryDocumentRef]
    let sameFile: [InventoryDocumentRef]
    let truncated: Bool
    let truncatedElsewhere: [InventoryDocumentRef]
    let shared: [InventoryLineageShared]
    let skipped: [InventoryDocumentRef]

    enum CodingKeys: String, CodingKey {
        case batchID = "batch_id"
        case comparedWith = "compared_with"
        case sameFile = "same_file"
        case truncated
        case truncatedElsewhere = "truncated_elsewhere"
        case shared
        case skipped
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        batchID = try container.decodeIfPresent(String.self, forKey: .batchID) ?? ""
        comparedWith = try container.decodeIfPresent([InventoryDocumentRef].self, forKey: .comparedWith) ?? []
        sameFile = try container.decodeIfPresent([InventoryDocumentRef].self, forKey: .sameFile) ?? []
        truncated = try container.decodeIfPresent(Bool.self, forKey: .truncated) ?? false
        truncatedElsewhere = try container.decodeIfPresent([InventoryDocumentRef].self, forKey: .truncatedElsewhere) ?? []
        shared = try container.decodeIfPresent([InventoryLineageShared].self, forKey: .shared) ?? []
        skipped = try container.decodeIfPresent([InventoryDocumentRef].self, forKey: .skipped) ?? []
    }
}

struct InventoryDocumentInfo: Decodable {
    let input: InventoryDocumentRef?
    let output: InventoryDocumentRef?
    let preset: String?
    let settings: [String: Bool]
    let generatedAt: InventoryTimestamp?
    let marcutVersion: String?

    enum CodingKeys: String, CodingKey {
        case input
        case output
        case preset
        case settings
        case generatedAt = "generated_at"
        case marcutVersion = "marcut_version"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        input = try container.decodeIfPresent(InventoryDocumentRef.self, forKey: .input)
        output = try container.decodeIfPresent(InventoryDocumentRef.self, forKey: .output)
        preset = try container.decodeIfPresent(String.self, forKey: .preset)
        settings = try container.decodeIfPresent([String: Bool].self, forKey: .settings) ?? [:]
        generatedAt = try container.decodeIfPresent(InventoryTimestamp.self, forKey: .generatedAt)
        marcutVersion = try container.decodeIfPresent(String.self, forKey: .marcutVersion)
    }
}

// MARK: - Root

struct MetadataInventory: Decodable {
    let inventoryVersion: Int
    let mode: InventoryMode
    let document: InventoryDocumentInfo?
    let observations: [InventoryObservation]
    let observationsTruncated: Bool
    let identities: [InventoryIdentity]
    let timeline: [InventoryTimelineEvent]
    let locations: [InventoryLocation]
    let softwareFingerprint: InventorySoftwareFingerprint
    let sessions: InventorySessionMap?
    let contentLeakage: [InventoryContentLeak]
    let correlationIDs: [InventoryCorrelationID]
    let package: InventoryPackage?
    let diff: InventoryPackageDiff?
    let integrity: InventoryIntegrity?
    let residuals: [InventoryResidual]
    let residualScan: [String: JSONValue]
    let warnings: [[String: JSONValue]]
    let forensicFindings: [InventoryForensicFinding]
    let budgets: [String: JSONValue]
    /// Coverage gap E; `nil` means "not compared" (a single-document run or an
    /// older engine).
    let lineage: InventoryLineage?

    enum CodingKeys: String, CodingKey {
        case inventoryVersion = "inventory_version"
        case mode
        case document
        case observations
        case observationsTruncated = "observations_truncated"
        case identities
        case timeline
        case locations
        case softwareFingerprint = "software_fingerprint"
        case sessions
        case contentLeakage = "content_leakage"
        case correlationIDs = "correlation_ids"
        case package
        case diff
        case integrity
        case residuals
        case residualScan = "residual_scan"
        case warnings
        case forensicFindings = "forensic_findings"
        case budgets
        case lineage
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        inventoryVersion = try container.decodeIfPresent(Int.self, forKey: .inventoryVersion) ?? 0
        mode = try container.decodeIfPresent(InventoryMode.self, forKey: .mode) ?? .unknown
        document = try container.decodeIfPresent(InventoryDocumentInfo.self, forKey: .document)
        observations = try container.decodeIfPresent([InventoryObservation].self, forKey: .observations) ?? []
        observationsTruncated = try container.decodeIfPresent(Bool.self, forKey: .observationsTruncated) ?? false
        identities = try container.decodeIfPresent([InventoryIdentity].self, forKey: .identities) ?? []
        timeline = try container.decodeIfPresent([InventoryTimelineEvent].self, forKey: .timeline) ?? []
        locations = try container.decodeIfPresent([InventoryLocation].self, forKey: .locations) ?? []
        softwareFingerprint = try container.decodeIfPresent(
            InventorySoftwareFingerprint.self, forKey: .softwareFingerprint
        ) ?? InventorySoftwareFingerprint()
        sessions = try container.decodeIfPresent(InventorySessionMap.self, forKey: .sessions)
        contentLeakage = try container.decodeIfPresent([InventoryContentLeak].self, forKey: .contentLeakage) ?? []
        correlationIDs = try container.decodeIfPresent([InventoryCorrelationID].self, forKey: .correlationIDs) ?? []
        package = try container.decodeIfPresent(InventoryPackage.self, forKey: .package)
        diff = try container.decodeIfPresent(InventoryPackageDiff.self, forKey: .diff)
        integrity = try container.decodeIfPresent(InventoryIntegrity.self, forKey: .integrity)
        residuals = try container.decodeIfPresent([InventoryResidual].self, forKey: .residuals) ?? []
        residualScan = try container.decodeIfPresent([String: JSONValue].self, forKey: .residualScan) ?? [:]
        warnings = try container.decodeIfPresent([[String: JSONValue]].self, forKey: .warnings) ?? []
        forensicFindings = try container.decodeIfPresent(
            [InventoryForensicFinding].self, forKey: .forensicFindings
        ) ?? []
        budgets = try container.decodeIfPresent([String: JSONValue].self, forKey: .budgets) ?? [:]
        lineage = try container.decodeIfPresent(InventoryLineage.self, forKey: .lineage)
    }

    // MARK: Derived

    /// Observation count per severity, most severe first -- the numbers
    /// `InventoryHeader` carries so a document row can show a pill without
    /// holding a decoded inventory.
    var severityCounts: [InventorySeverity: Int] {
        observations.reduce(into: [:]) { counts, observation in
            counts[observation.severity, default: 0] += 1
        }
    }

    /// `residual_scan.performed`. `nil` when the report carries no `residual_scan`
    /// object at all (a pre-P7 inventory), which is a different statement from
    /// `false` ("the scan did not run, and here is why").
    ///
    /// Python writes `{"performed": false, "reason": "no output package"}` for
    /// every inspect-mode report -- there is no scrubbed output to scan -- and
    /// `{"performed": false, "reason": "scan failed"}` when the scan itself threw.
    /// An empty residual table therefore only means "nothing survived the scrub"
    /// when this is `true` (F1, S7 review).
    var residualScanPerformed: Bool? {
        residualScan["performed"]?.boolValue
    }

    /// `residual_scan.reason` -- only written alongside `performed: false`.
    var residualScanReason: String? {
        residualScan["reason"]?.stringValue
    }

    /// True when a scan that did run did not cover the whole package: a part was
    /// too large (`RESIDUAL_SCAN_PART_SKIPPED`) or the total byte budget ran out
    /// (`RESIDUAL_SCAN_BUDGET_EXHAUSTED`). The warning codes are authoritative
    /// here; `residual_scan`'s own `parts_skipped`/`budget_exhausted` stats are
    /// read as a fallback for a writer that emitted the stats without the warning.
    var residualScanTruncated: Bool {
        let codes: Set<String> = ["RESIDUAL_SCAN_PART_SKIPPED", "RESIDUAL_SCAN_BUDGET_EXHAUSTED"]
        if warnings.contains(where: { codes.contains($0["code"]?.stringValue ?? "") }) {
            return true
        }
        if residualScan["budget_exhausted"]?.boolValue == true {
            return true
        }
        if case let .array(skipped)? = residualScan["parts_skipped"] {
            return !skipped.isEmpty
        }
        return false
    }

    /// The most severe severity actually observed, or `nil` for an empty inventory.
    var topSeverity: InventorySeverity? {
        InventorySeverity.displayOrder.first { severity in
            observations.contains { $0.severity == severity }
        }
    }

    // MARK: Top-level report decoding

    /// The envelope a Marcut metadata/scrub report is written in. Only the two v2
    /// keys are read; every legacy key (`summary`, `groups`, `file_info`, ...) is
    /// ignored, so a v1 report decodes without error and simply carries no
    /// inventory.
    private struct ReportEnvelope: Decodable {
        let inventoryVersion: Int?
        let inventory: MetadataInventory?

        enum CodingKeys: String, CodingKey {
            case inventoryVersion = "inventory_version"
            case inventory
        }

        init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            inventoryVersion = try container.decodeIfPresent(Int.self, forKey: .inventoryVersion)
            inventory = try container.decodeIfPresent(MetadataInventory.self, forKey: .inventory)
        }
    }

    /// Decodes a full report JSON document and returns its `inventory`, or `nil`
    /// for a report that carries none (every report written before this feature,
    /// and any report written with `MARCUT_INVENTORY_V2` unset). Throws only when
    /// the bytes are not decodable JSON at all.
    static func decode(_ data: Data) throws -> MetadataInventory? {
        try JSONDecoder().decode(ReportEnvelope.self, from: data).inventory
    }

    /// The report envelope's `inventory_version` stamp, which Python writes even
    /// when the inventory body is gated off. `nil` marks a pre-v2 report.
    static func decodeInventoryVersion(_ data: Data) throws -> Int? {
        try JSONDecoder().decode(ReportEnvelope.self, from: data).inventoryVersion
    }
}
