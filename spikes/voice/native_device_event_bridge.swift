// V14 macOS native audio-device event bridge helper.
//
// This helper compiles real CoreAudio property-listener support, an
// AVAudioEngineConfigurationChange observer, and NSWorkspace sleep/wake
// observers for explicit live mode. Offline mode (used by all automated
// checks in this worktree) does NOT register any OS listener, enumerate
// devices, open audio hardware, touch permissions, or instantiate an audio
// engine. It accepts raw native-notification-shaped JSON on stdin and passes
// every event through the same Swift normalization function used by the live
// callbacks, then writes one bounded normalized JSON line to stdout.
//
// Protocol (one JSON object per line, asynchronous event stream):
//   command: {"op":"inject_synthetic","raw":{...}}  (offline synthetic mode only)
//            {"op":"shutdown"}
//   handshake: schema v14.device-event-helper-handshake.v1 (always first)
//   event:     schema v14.native-device-event.v1 (no request/edge metadata)
// Events from synthetic/pipe and live callbacks share the same bounded
// NativeNotificationStream -> NativeEventProcessor -> stdout writer path.
// Raw UID/name strings are never echoed; routeId is an opaque bounded hash.

import Foundation
import CoreAudio
import AVFoundation
import AppKit
import Darwin

let helperRole = "macos_device_event_bridge"
let helperProtocol = "v14.native-device-event-protocol.v1"
let handshakeSchema = "v14.device-event-helper-handshake.v1"
let rawSchema = "v14.raw-native-event.v1"
let normalizedSchema = "v14.native-device-event.v1"

let maxRawDeviceString = 128
let maxSafeCodeLength = 64
let maxRouteTokenLength = 96
let maxInputLineLength = 16384
let maxSafeJSONInt = 9_007_199_254_740_991

let allowedSources: Set<String> = [
    "coreaudio", "av_audio_engine", "appkit", "synthetic_lifecycle",
]
let allowedCoreAudioSelectors: Set<String> = [
    "default_output", "default_input", "devices", "device_alive",
    "device_stream_configuration", "device_sample_rate",
    "device_has_changed",
]
let allowedLifecycleKinds: Set<String> = [
    "system_interrupt", "system_resume", "route_changed",
    "same_name_reconnect", "device_lost", "stream_disconnected",
    "format_changed", "format_unsupported", "configuration_changed",
    "reliability_lost",
]
let allowedTargets: Set<String> = ["output", "input"]

let outputLock = NSLock()

func writeJSONLine(_ payload: [String: Any]) {
    guard JSONSerialization.isValidJSONObject(payload),
          let data = try? JSONSerialization.data(
              withJSONObject: payload,
              options: [.sortedKeys]
          ) else {
        return
    }
    outputLock.lock()
    defer { outputLock.unlock() }
    let output = FileHandle.standardOutput
    output.write(data)
    output.write(Data([0x0A]))
}

func monotonicMillis() -> Int {
    return Int(DispatchTime.now().uptimeNanoseconds / 1_000_000)
}

func isJSONBool(_ value: Any?) -> Bool {
    guard let number = value as? NSNumber else { return false }
    let type = String(cString: number.objCType)
    return type == "c" || type == "B"
}

func jsonInt(_ value: Any?) -> Int? {
    guard let number = value as? NSNumber else { return nil }
    if isJSONBool(number) { return nil }
    let double = number.doubleValue
    guard double.isFinite,
          double == double.rounded(.towardZero),
          abs(double) <= Double(maxSafeJSONInt) else {
        return nil
    }
    return Int(double)
}

func jsonBool(_ value: Any?) -> Bool? {
    guard let number = value as? NSNumber, isJSONBool(number) else {
        return nil
    }
    return number.boolValue
}

func safeCode(_ value: Any?, maxLength: Int = maxSafeCodeLength) -> String? {
    guard let text = value as? String else { return nil }
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty, trimmed.count <= maxLength else { return nil }
    let allowed = CharacterSet(
        charactersIn:
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:-"
    )
    for scalar in trimmed.unicodeScalars {
        if !allowed.contains(scalar) { return nil }
    }
    return trimmed
}

func rawDeviceString(_ value: Any?) -> (present: Bool, valid: Bool, text: String?) {
    guard let value = value, !(value is NSNull) else {
        return (false, true, nil)
    }
    guard let text = value as? String else {
        return (true, false, nil)
    }
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty, trimmed.count <= maxRawDeviceString else {
        return (true, false, nil)
    }
    return (true, true, trimmed)
}

func fnv1a32(_ text: String) -> UInt32 {
    var hash: UInt32 = 2_166_136_261
    for byte in text.utf8 {
        hash ^= UInt32(byte)
        hash = hash &* 16_777_619
    }
    return hash
}

func deriveRouteId(uid: String?, name: String?) -> String? {
    if let uid = uid, !uid.isEmpty {
        return String(format: "route-%08x", fnv1a32("uid|" + uid))
    }
    if let name = name, !name.isEmpty {
        return String(format: "route-%08x", fnv1a32("name|" + name))
    }
    return nil
}

struct Snapshot {
    var uid: String?
    var name: String?
    var alive: Bool
    var streamActive: Bool
}

struct FormatSnapshot {
    var inputSampleRate: Int
    var outputSampleRate: Int
    var inputChannels: Int
    var outputChannels: Int
    var sampleWidth: Int

    func asDictionary() -> [String: Any] {
        return [
            "inputSampleRate": inputSampleRate,
            "outputSampleRate": outputSampleRate,
            "inputChannels": inputChannels,
            "outputChannels": outputChannels,
            "sampleWidth": sampleWidth,
        ]
    }

    var supported: Bool {
        return inputSampleRate == 16000
            && outputSampleRate == 24000
            && inputChannels == 1
            && outputChannels == 1
            && sampleWidth == 2
    }
}

struct ParsedRaw {
    let source: String
    let kind: String
    let selector: String?
    let target: String?
    let rawSequence: Int?
    let rawObservedMs: Int?
    let uid: String?
    let name: String?
    let alive: Bool
    let streamActive: Bool
    let reconnected: Bool
    let formatChanged: Bool
    let hasFormatFields: Bool
    let format: FormatSnapshot
    let routeIdOverride: String?
    let reason: String?
}

enum ParseResult {
    case ok(ParsedRaw)
    case rejected(String)
}

final class NativeEventProcessor {
    let subscriptionId: String
    let mode: String
    let origin: String
    var nativeSequence = 0
    var lastRawSequence: Int? = nil
    var lastRawObserved: Int? = nil
    var snapshots: [String: Snapshot] = [:]
    var lastFormat: FormatSnapshot? = nil

    init(subscriptionId: String, mode: String) {
        self.subscriptionId = subscriptionId
        self.mode = mode
        self.origin = mode == "offline" ? "offline_synthetic" : "live_macos"
    }

    func origin(for source: String) -> String {
        if source == "synthetic_lifecycle" {
            return "synthetic_lifecycle"
        }
        if mode == "offline" {
            return "synthetic_offline_native_notification"
        }
        return "live_macos"
    }

    func parseRaw(_ raw: [String: Any]) -> ParseResult {
        guard let schema = raw["schema"] as? String, schema == rawSchema else {
            return .rejected("invalid_raw_event")
        }
        guard let sourceValue = raw["source"] as? String,
              allowedSources.contains(sourceValue) else {
            return .rejected("unsupported_raw_event")
        }
        guard let kindValue = raw["kind"] as? String else {
            return .rejected("invalid_raw_event")
        }

        var selectorValue: String? = nil
        if let selectorAny = raw["selector"], !(selectorAny is NSNull) {
            guard let selectorText = safeCode(selectorAny),
                  allowedCoreAudioSelectors.contains(selectorText) else {
                return .rejected("unsupported_raw_event")
            }
            selectorValue = selectorText
        }

        var targetValue: String? = nil
        if let targetAny = raw["target"], !(targetAny is NSNull) {
            guard let targetText = targetAny as? String,
                  allowedTargets.contains(targetText) else {
                return .rejected("unsupported_raw_event")
            }
            targetValue = targetText
        }

        var rawSequence: Int? = nil
        if let sequenceAny = raw["sequence"], !(sequenceAny is NSNull) {
            guard let value = jsonInt(sequenceAny),
                  value >= 0, value <= maxSafeJSONInt else {
                return .rejected("invalid_raw_event")
            }
            rawSequence = value
        }
        var rawObserved: Int? = nil
        if let observedAny = raw["observedMs"], !(observedAny is NSNull) {
            guard let value = jsonInt(observedAny),
                  value >= 0, value <= maxSafeJSONInt else {
                return .rejected("invalid_raw_event")
            }
            rawObserved = value
        }

        switch sourceValue {
        case "coreaudio":
            guard kindValue == "property_changed",
                  let selector = selectorValue else {
                return .rejected("unsupported_raw_event")
            }
            _ = selector
        case "av_audio_engine":
            guard kindValue == "configuration_changed" else {
                return .rejected("unsupported_raw_event")
            }
        case "appkit":
            guard kindValue == "will_sleep" || kindValue == "did_wake" else {
                return .rejected("unsupported_raw_event")
            }
        case "synthetic_lifecycle":
            guard allowedLifecycleKinds.contains(kindValue) else {
                return .rejected("unsupported_raw_event")
            }
        default:
            return .rejected("unsupported_raw_event")
        }

        let uidField = rawDeviceString(raw["deviceUID"])
        let nameField = rawDeviceString(raw["deviceName"])
        guard uidField.valid, nameField.valid else {
            return .rejected("invalid_raw_event")
        }
        if sourceValue != "coreaudio" && sourceValue != "av_audio_engine"
            && (uidField.present || nameField.present) {
            return .rejected("invalid_raw_event")
        }

        var alive = true
        if let aliveAny = raw["alive"], !(aliveAny is NSNull) {
            guard let value = jsonBool(aliveAny) else {
                return .rejected("invalid_raw_event")
            }
            alive = value
        }
        var streamActive = true
        if let streamAny = raw["streamActive"], !(streamAny is NSNull) {
            guard let value = jsonBool(streamAny) else {
                return .rejected("invalid_raw_event")
            }
            streamActive = value
        }
        var reconnected = false
        if let connAny = raw["reconnected"], !(connAny is NSNull) {
            guard let value = jsonBool(connAny) else {
                return .rejected("invalid_raw_event")
            }
            reconnected = value
        }
        var formatChanged = false
        if let fmtAny = raw["formatChanged"], !(fmtAny is NSNull) {
            guard let value = jsonBool(fmtAny) else {
                return .rejected("invalid_raw_event")
            }
            formatChanged = value
        }

        let formatKeys = [
            "inputSampleRate", "outputSampleRate", "inputChannels",
            "outputChannels", "sampleWidth",
        ]
        var formatValues: [String: Int] = [:]
        var hasFormatFields = false
        for key in formatKeys {
            if let any = raw[key], !(any is NSNull) {
                guard let value = jsonInt(any), value > 0 else {
                    return .rejected("invalid_raw_event")
                }
                let upperBound = key == "sampleWidth" ? 64 : 384_000
                guard value <= upperBound else {
                    return .rejected("invalid_raw_event")
                }
                formatValues[key] = value
                hasFormatFields = true
            }
        }
        let fallback = lastFormat ?? FormatSnapshot(
            inputSampleRate: 48000, outputSampleRate: 48000,
            inputChannels: 1, outputChannels: 1, sampleWidth: 2
        )
        var format = FormatSnapshot(
            inputSampleRate: formatValues["inputSampleRate"] ?? fallback.inputSampleRate,
            outputSampleRate: formatValues["outputSampleRate"] ?? fallback.outputSampleRate,
            inputChannels: formatValues["inputChannels"] ?? fallback.inputChannels,
            outputChannels: formatValues["outputChannels"] ?? fallback.outputChannels,
            sampleWidth: formatValues["sampleWidth"] ?? fallback.sampleWidth
        )
        if sourceValue == "synthetic_lifecycle" {
            if kindValue == "format_changed" && !hasFormatFields {
                format = FormatSnapshot(
                    inputSampleRate: 16000, outputSampleRate: 24000,
                    inputChannels: 1, outputChannels: 1, sampleWidth: 2
                )
            } else if kindValue == "format_unsupported" && !hasFormatFields {
                format = FormatSnapshot(
                    inputSampleRate: 48000, outputSampleRate: 48000,
                    inputChannels: 1, outputChannels: 1, sampleWidth: 2
                )
            }
        }

        var routeOverride: String? = nil
        if let routeAny = raw["routeId"], !(routeAny is NSNull) {
            guard sourceValue == "synthetic_lifecycle",
                  let routeText = safeCode(routeAny, maxLength: maxRouteTokenLength) else {
                return .rejected("invalid_raw_event")
            }
            routeOverride = routeText
        }
        var reason: String? = nil
        if let reasonAny = raw["reason"], !(reasonAny is NSNull) {
            guard let reasonText = safeCode(reasonAny) else {
                return .rejected("invalid_raw_event")
            }
            reason = reasonText
        }

        let parsed = ParsedRaw(
            source: sourceValue,
            kind: kindValue,
            selector: selectorValue,
            target: targetValue,
            rawSequence: rawSequence,
            rawObservedMs: rawObserved,
            uid: uidField.text,
            name: nameField.text,
            alive: alive,
            streamActive: streamActive,
            reconnected: reconnected,
            formatChanged: formatChanged,
            hasFormatFields: hasFormatFields,
            format: format,
            routeIdOverride: routeOverride,
            reason: reason
        )
        return .ok(parsed)
    }

    func rejectedLine(
        rejectCode: String,
        source: String?,
        sourceKind: String?,
        selector: String?,
        rawSequence: Int?,
        rawObserved: Int?
    ) -> [String: Any] {
        nativeSequence += 1
        return [
            "schema": normalizedSchema,
            "protocol": helperProtocol,
            "subscriptionId": subscriptionId,
            "nativeSequence": nativeSequence,
            "origin": origin(for: source ?? "synthetic_lifecycle"),
            "source": source ?? NSNull(),
            "sourceKind": sourceKind ?? NSNull(),
            "selector": selector ?? NSNull(),
            "accepted": false,
            "rejectCode": rejectCode,
            "kind": NSNull(),
            "reason": NSNull(),
            "routeId": NSNull(),
            "target": NSNull(),
            "supported": NSNull(),
            "format": NSNull(),
            "rawSequence": rawSequence ?? NSNull(),
            "rawObservedMs": rawObserved ?? NSNull(),
            "emittedMonotonicMs": monotonicMillis(),
            "rawDeviceFieldsEmitted": false,
        ]
    }

    func makeReliabilityLostEvent(reason: String) -> [String: Any] {
        nativeSequence += 1
        return [
            "schema": normalizedSchema,
            "protocol": helperProtocol,
            "subscriptionId": subscriptionId,
            "nativeSequence": nativeSequence,
            "origin": origin(for: "coreaudio"),
            "source": "native_bridge",
            "sourceKind": "stream_overflow",
            "selector": NSNull(),
            "accepted": true,
            "rejectCode": NSNull(),
            "kind": "reliability_lost",
            "reason": safeCode(reason) ?? "native_stream_backlog_overflow",
            "routeId": NSNull(),
            "target": NSNull(),
            "supported": NSNull(),
            "format": NSNull(),
            "rawSequence": NSNull(),
            "rawObservedMs": NSNull(),
            "emittedMonotonicMs": monotonicMillis(),
            "rawDeviceFieldsEmitted": false,
        ]
    }

    func process(rawValue: Any?) -> [String: Any] {
        guard let raw = rawValue as? [String: Any] else {
            return rejectedLine(
                rejectCode: "invalid_raw_event", source: nil,
                sourceKind: nil, selector: nil, rawSequence: nil,
                rawObserved: nil
            )
        }
        let parse = parseRaw(raw)
        switch parse {
        case .rejected(let code):
            let sourceText = raw["source"] as? String
            let kindText = raw["kind"] as? String
            let selectorText = safeCode(raw["selector"])
            let seqValue = jsonInt(raw["sequence"])
            let obsValue = jsonInt(raw["observedMs"])
            return rejectedLine(
                rejectCode: code,
                source: sourceText,
                sourceKind: kindText,
                selector: selectorText,
                rawSequence: seqValue,
                rawObserved: obsValue
            )
        case .ok(let parsed):
            if let seq = parsed.rawSequence,
               let last = lastRawSequence {
                if seq == last {
                    return rejectedLine(
                        rejectCode: "duplicate_event",
                        source: parsed.source,
                        sourceKind: parsed.kind,
                        selector: parsed.selector,
                        rawSequence: seq,
                        rawObserved: parsed.rawObservedMs
                    )
                }
                if seq < last {
                    return rejectedLine(
                        rejectCode: "out_of_order_event",
                        source: parsed.source,
                        sourceKind: parsed.kind,
                        selector: parsed.selector,
                        rawSequence: seq,
                        rawObserved: parsed.rawObservedMs
                    )
                }
            }
            if let observed = parsed.rawObservedMs,
               let lastObserved = lastRawObserved, observed < lastObserved {
                return rejectedLine(
                    rejectCode: "out_of_order_event",
                    source: parsed.source,
                    sourceKind: parsed.kind,
                    selector: parsed.selector,
                    rawSequence: parsed.rawSequence,
                    rawObserved: observed
                )
            }
            if let seq = parsed.rawSequence { lastRawSequence = seq }
            if let observed = parsed.rawObservedMs { lastRawObserved = observed }
            return normalize(parsed)
        }
    }

    func normalize(_ parsed: ParsedRaw) -> [String: Any] {
        var kind: String = "ignored"
        var reason: String = "native_event_ignored"
        var target: String? = parsed.target
        var routeId: String? = nil
        var format: FormatSnapshot? = nil
        var supported: Bool? = nil

        func emitLine(
            kind: String,
            reason: String,
            target: String?,
            routeId: String?,
            format: FormatSnapshot?,
            supported: Bool?
        ) -> [String: Any] {
            nativeSequence += 1
            let line: [String: Any] = [
                "schema": normalizedSchema,
                "protocol": helperProtocol,
                "subscriptionId": subscriptionId,
                "nativeSequence": nativeSequence,
                "origin": origin(for: parsed.source),
                "source": parsed.source,
                "sourceKind": parsed.kind,
                "selector": parsed.selector ?? NSNull(),
                "accepted": true,
                "rejectCode": NSNull(),
                "kind": kind,
                "reason": safeCode(reason) ?? "native_event_normalized",
                "routeId": routeId ?? NSNull(),
                "target": target ?? NSNull(),
                "supported": supported ?? NSNull(),
                "format": format?.asDictionary() ?? NSNull(),
                "rawSequence": parsed.rawSequence ?? NSNull(),
                "rawObservedMs": parsed.rawObservedMs ?? NSNull(),
                "emittedMonotonicMs": monotonicMillis(),
                "rawDeviceFieldsEmitted": false,
            ]
            _ = line
            return line
        }

        if parsed.source == "synthetic_lifecycle" {
            kind = parsed.kind
            reason = parsed.reason ?? ("synthetic_lifecycle_" + parsed.kind)
            target = parsed.target ?? "output"
            if let override = parsed.routeIdOverride {
                routeId = override
            } else if kind == "route_changed" || kind == "same_name_reconnect" {
                guard let derived = deriveRouteId(uid: parsed.uid, name: parsed.name) else {
                    return rejectedLine(
                        rejectCode: "invalid_raw_event",
                        source: parsed.source, sourceKind: parsed.kind,
                        selector: parsed.selector,
                        rawSequence: parsed.rawSequence,
                        rawObserved: parsed.rawObservedMs
                    )
                }
                routeId = derived
            } else if kind == "device_lost" || kind == "stream_disconnected" {
                routeId = deriveRouteId(uid: parsed.uid, name: parsed.name)
            }
            if kind == "format_changed" {
                let fmt = parsed.format
                format = fmt
                supported = fmt.supported
                if !fmt.supported {
                    kind = "format_unsupported"
                    reason = "native_format_not_supported"
                } else {
                    reason = parsed.reason ?? "native_format_supported_changed"
                    lastFormat = fmt
                }
            } else if kind == "format_unsupported" {
                let fmt = parsed.format
                format = fmt
                supported = false
                reason = parsed.reason ?? "native_format_not_supported"
            }
            return emitLine(
                kind: kind, reason: reason, target: target ?? "output",
                routeId: routeId, format: format, supported: supported
            )
        }

        if parsed.source == "appkit" {
            if parsed.kind == "will_sleep" {
                kind = "system_interrupt"
                reason = "macos_will_sleep"
                target = "both"
            } else {
                kind = "system_resume"
                reason = "macos_did_wake"
                target = "both"
            }
            return emitLine(
                kind: kind, reason: reason, target: target,
                routeId: nil, format: nil, supported: nil
            )
        }

        if parsed.source == "av_audio_engine" {
            if parsed.hasFormatFields || parsed.formatChanged {
                let fmt = parsed.format
                let isSupported = fmt.supported
                lastFormat = fmt
                format = fmt
                supported = isSupported
                kind = isSupported ? "format_changed" : "format_unsupported"
                reason = isSupported
                    ? "av_audio_engine_configuration_format_supported"
                    : "av_audio_engine_configuration_format_unsupported"
                routeId = parsed.routeIdOverride
                    ?? deriveRouteId(uid: parsed.uid, name: parsed.name)
                return emitLine(
                    kind: kind, reason: reason, target: "output",
                    routeId: routeId, format: format, supported: supported
                )
            }
            return emitLine(
                kind: "configuration_changed",
                reason: parsed.reason ?? "av_audio_engine_configuration_change",
                target: "output",
                routeId: deriveRouteId(uid: parsed.uid, name: parsed.name),
                format: nil, supported: nil
            )
        }

        // CoreAudio property change normalization.
        let selector = parsed.selector ?? "devices"
        if target == nil {
            target = selector == "default_input" ? "input" : "output"
        }
        let stateKey = target ?? "output"
        let previous = snapshots[stateKey]
        let incoming = Snapshot(
            uid: parsed.uid, name: parsed.name,
            alive: parsed.alive, streamActive: parsed.streamActive
        )
        let currentRoute = deriveRouteId(
            uid: parsed.uid ?? previous?.uid,
            name: parsed.name ?? previous?.name
        )

        func updateSnapshot(_ snapshot: Snapshot) {
            snapshots[stateKey] = snapshot
        }

        switch selector {
        case "device_alive":
            if !parsed.alive {
                var lost = incoming
                lost.alive = false
                if lost.uid == nil { lost.uid = previous?.uid }
                if lost.name == nil { lost.name = previous?.name }
                updateSnapshot(lost)
                return emitLine(
                    kind: "device_lost",
                    reason: parsed.reason ?? "native_device_not_alive",
                    target: stateKey,
                    routeId: deriveRouteId(uid: lost.uid, name: lost.name),
                    format: nil, supported: nil
                )
            }
            if let prev = previous {
                let sameName = prev.name != nil && prev.name == incoming.name
                let sameUid = prev.uid != nil && prev.uid == incoming.uid
                if !prev.alive && (sameName || sameUid) {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "same_name_reconnect",
                        reason: parsed.reason ?? "native_same_name_device_reconnected",
                        target: stateKey,
                        routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                            ?? currentRoute,
                        format: nil, supported: nil
                    )
                }
                if !prev.alive {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "route_changed",
                        reason: parsed.reason ?? "native_device_reappeared",
                        target: stateKey,
                        routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                            ?? currentRoute,
                        format: nil, supported: nil
                    )
                }
            }
            updateSnapshot(incoming)
            return emitLine(
                kind: "ignored", reason: parsed.reason ?? "device_alive_unchanged",
                target: stateKey, routeId: currentRoute, format: nil, supported: nil
            )

        case "device_stream_configuration":
            if !parsed.streamActive {
                var disconnected = incoming
                disconnected.streamActive = false
                if disconnected.uid == nil { disconnected.uid = previous?.uid }
                if disconnected.name == nil { disconnected.name = previous?.name }
                updateSnapshot(disconnected)
                return emitLine(
                    kind: "stream_disconnected",
                    reason: parsed.reason ?? "native_stream_configuration_disconnected",
                    target: stateKey,
                    routeId: deriveRouteId(
                        uid: disconnected.uid, name: disconnected.name
                    ),
                    format: nil, supported: nil
                )
            }
            if parsed.hasFormatFields || parsed.formatChanged {
                let fmt = parsed.format
                lastFormat = fmt
                updateSnapshot(incoming)
                return emitLine(
                    kind: fmt.supported ? "format_changed" : "format_unsupported",
                    reason: fmt.supported
                        ? "native_format_supported_changed"
                        : "native_format_not_supported",
                    target: stateKey,
                    routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                        ?? currentRoute,
                    format: fmt, supported: fmt.supported
                )
            }
            if let prev = previous, !prev.streamActive {
                updateSnapshot(incoming)
                return emitLine(
                    kind: "same_name_reconnect",
                    reason: parsed.reason ?? "native_stream_reconnected",
                    target: stateKey,
                    routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                        ?? currentRoute,
                    format: nil, supported: nil
                )
            }
            var merged = incoming
            if merged.uid == nil { merged.uid = previous?.uid }
            if merged.name == nil { merged.name = previous?.name }
            updateSnapshot(merged)
            return emitLine(
                kind: "configuration_changed",
                reason: parsed.reason ?? "native_hardware_configuration_changed",
                target: stateKey, routeId: currentRoute,
                format: nil, supported: nil
            )

        case "device_sample_rate", "device_has_changed":
            if !parsed.alive {
                return emitLine(
                    kind: "device_lost",
                    reason: parsed.reason ?? "native_device_not_alive",
                    target: stateKey, routeId: currentRoute,
                    format: nil, supported: nil
                )
            }
            if parsed.hasFormatFields || parsed.formatChanged {
                let fmt = parsed.format
                lastFormat = fmt
                updateSnapshot(incoming)
                return emitLine(
                    kind: fmt.supported ? "format_changed" : "format_unsupported",
                    reason: fmt.supported
                        ? "native_format_supported_changed"
                        : "native_format_not_supported",
                    target: stateKey, routeId: currentRoute,
                    format: fmt, supported: fmt.supported
                )
            }
            var merged = incoming
            if merged.uid == nil { merged.uid = previous?.uid }
            if merged.name == nil { merged.name = previous?.name }
            updateSnapshot(merged)
            return emitLine(
                kind: "configuration_changed",
                reason: parsed.reason ?? "native_hardware_configuration_changed",
                target: stateKey, routeId: currentRoute,
                format: nil, supported: nil
            )

        default:
            // default_output, default_input, devices
            let missingDevice = parsed.uid == nil && parsed.name == nil
                && !parsed.hasFormatFields
            let lost = !parsed.alive || missingDevice
            if lost {
                var lostSnapshot = incoming
                lostSnapshot.alive = false
                if lostSnapshot.uid == nil { lostSnapshot.uid = previous?.uid }
                if lostSnapshot.name == nil { lostSnapshot.name = previous?.name }
                updateSnapshot(lostSnapshot)
                return emitLine(
                    kind: "device_lost",
                    reason: parsed.reason ?? "native_device_lost",
                    target: stateKey,
                    routeId: deriveRouteId(
                        uid: lostSnapshot.uid, name: lostSnapshot.name
                    ) ?? currentRoute,
                    format: nil, supported: nil
                )
            }
            if parsed.hasFormatFields {
                lastFormat = parsed.format
            }
            if let prev = previous {
                let sameName = prev.name != nil && prev.name == incoming.name
                let sameUid = prev.uid != nil && prev.uid == incoming.uid
                if !prev.alive && (sameName || sameUid) {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "same_name_reconnect",
                        reason: parsed.reason ?? "native_same_name_device_reconnected",
                        target: stateKey,
                        routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                            ?? currentRoute,
                        format: nil, supported: nil
                    )
                }
                if sameName && !sameUid
                    && incoming.uid != nil && prev.uid != nil {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "same_name_reconnect",
                        reason: parsed.reason ?? "native_same_name_device_reconnected",
                        target: stateKey,
                        routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                            ?? currentRoute,
                        format: nil, supported: nil
                    )
                }
                if sameName && sameUid && parsed.reconnected {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "same_name_reconnect",
                        reason: parsed.reason ?? "native_same_name_reconnected",
                        target: stateKey,
                        routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                            ?? currentRoute,
                        format: nil, supported: nil
                    )
                }
                if sameName && sameUid {
                    updateSnapshot(incoming)
                    return emitLine(
                        kind: "ignored",
                        reason: parsed.reason ?? "native_route_unchanged",
                        target: stateKey, routeId: currentRoute,
                        format: nil, supported: nil
                    )
                }
            }
            updateSnapshot(incoming)
            let changedReason = parsed.reason ?? (
                stateKey == "input"
                    ? "native_default_input_changed"
                    : "native_default_output_changed"
            )
            return emitLine(
                kind: "route_changed",
                reason: changedReason,
                target: stateKey,
                routeId: deriveRouteId(uid: incoming.uid, name: incoming.name)
                    ?? currentRoute,
                format: nil, supported: nil
            )
        }
    }
}

// MARK: - Shared bounded asynchronous notification stream

struct LiveEventDescriptor {
    let source: String
    let rawKind: String
    let selector: String?
    let target: String?
    let deviceID: AudioObjectID?
}

enum StreamItem {
    case raw(Any?)
    case live(LiveEventDescriptor, Int, Int)
    case protocolError
    case reliabilityLoss(String)
}

final class NativeNotificationStream {
    let processor: NativeEventProcessor
    let capacity: Int
    let queue = DispatchQueue(label: "v14.native.notification.stream")
    let lock = NSLock()
    var pending: [StreamItem] = []
    var overflowPending = false
    var overflowCount = 0
    var draining = false
    var accepting = true
    var gateOpen = false
    var liveRawBuilder: ((LiveEventDescriptor) -> [String: Any])?
    var liveGenerationValidator: ((Int, Int) -> Bool)?

    init(processor: NativeEventProcessor, capacity: Int) {
        self.processor = processor
        self.capacity = max(1, min(256, capacity))
    }

    func open() {
        lock.lock()
        gateOpen = true
        lock.unlock()
        scheduleDrain()
    }

    func enqueueRaw(_ raw: Any?) {
        enqueue(.raw(raw))
    }

    func enqueueProtocolError() {
        enqueue(.protocolError)
    }

    func enqueueLive(
        _ descriptor: LiveEventDescriptor,
        activeToken: Int,
        deviceToken: Int
    ) {
        enqueue(.live(descriptor, activeToken, deviceToken))
    }

    func enqueueReliabilityLoss(_ reason: String) {
        enqueue(.reliabilityLoss(reason))
    }

    private func enqueue(_ item: StreamItem) {
        lock.lock()
        if !accepting {
            lock.unlock()
            return
        }
        if pending.count >= capacity {
            overflowCount += 1
            overflowPending = true
            lock.unlock()
            scheduleDrain()
            return
        }
        pending.append(item)
        lock.unlock()
        scheduleDrain()
    }

    private func scheduleDrain() {
        lock.lock()
        if !gateOpen || draining {
            lock.unlock()
            return
        }
        draining = true
        lock.unlock()
        queue.async { [weak self] in self?.drainLoop() }
    }

    private func processItem(_ item: StreamItem) {
        switch item {
        case .raw(let raw):
            writeJSONLine(processor.process(rawValue: raw))
        case .protocolError:
            writeJSONLine(processor.process(rawValue: nil))
        case .live(let descriptor, let activeToken, let deviceToken):
            if let validator = liveGenerationValidator,
               !validator(activeToken, deviceToken) {
                return
            }
            let raw = liveRawBuilder?(descriptor) ?? [:]
            writeJSONLine(processor.process(rawValue: raw))
        case .reliabilityLoss(let reason):
            writeJSONLine(processor.makeReliabilityLostEvent(reason: reason))
        }
    }

    private func drainLoop() {
        while true {
            lock.lock()
            if overflowPending {
                overflowPending = false
                lock.unlock()
                writeJSONLine(
                    processor.makeReliabilityLostEvent(
                        reason: "native_stream_backlog_overflow"
                    )
                )
                continue
            }
            if pending.isEmpty {
                draining = false
                lock.unlock()
                return
            }
            let item = pending.removeFirst()
            lock.unlock()
            processItem(item)
        }
    }

    // Gracefully drains all already-enqueued items before the process exits.
    func finish() {
        lock.lock()
        accepting = false
        lock.unlock()
        queue.sync {
            while true {
                lock.lock()
                if overflowPending {
                    overflowPending = false
                    lock.unlock()
                    writeJSONLine(
                        processor.makeReliabilityLostEvent(
                            reason: "native_stream_backlog_overflow"
                        )
                    )
                    continue
                }
                if pending.isEmpty {
                    draining = false
                    lock.unlock()
                    return
                }
                let item = pending.removeFirst()
                lock.unlock()
                self.processItem(item)
            }
        }
    }

    func abort() {
        lock.lock()
        accepting = false
        pending.removeAll()
        overflowPending = false
        draining = false
        gateOpen = false
        lock.unlock()
    }
}

// MARK: - Live macOS receivers (compiled; never invoked by offline validation)

struct CoreAudioListenerRecord {
    let objectID: AudioObjectID
    let address: AudioObjectPropertyAddress
    let queue: DispatchQueue
    let block: AudioObjectPropertyListenerBlock
}

final class LiveNativeReceiver {
    let stream: NativeNotificationStream
    let controlQueue = DispatchQueue(label: "v14.live.lifecycle")
    let callbackQueue = DispatchQueue(label: "v14.live.callbacks")
    let stateLock = NSLock()
    var active = false
    var activeToken = 0
    var deviceToken = 0
    var systemListeners: [CoreAudioListenerRecord] = []
    var deviceListeners: [CoreAudioListenerRecord] = []
    var avTokens: [NSObjectProtocol] = []
    var workspaceTokens: [NSObjectProtocol] = []
    var engine: AVAudioEngine? = nil
    var liveSequence = 0
    let sequenceLock = NSLock()
    var staleCallbacksDropped = 0
    var refreshWorkerScheduledToken: Int? = nil
    var deviceRefreshRequestedVersion = 0
    var deviceRefreshAppliedVersion = 0

    init(stream: NativeNotificationStream) {
        self.stream = stream
        stream.liveRawBuilder = { [weak self] descriptor in
            self?.buildRaw(descriptor) ?? [:]
        }
        stream.liveGenerationValidator = { [weak self] activeToken, deviceToken in
            self?.isGenerationValid(
                activeToken: activeToken, deviceToken: deviceToken
            ) ?? false
        }
    }

    func nextSequence() -> Int {
        sequenceLock.lock()
        defer { sequenceLock.unlock() }
        liveSequence += 1
        return liveSequence
    }

    func isGenerationValid(activeToken: Int, deviceToken: Int) -> Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        if active && activeToken == self.activeToken
            && (deviceToken == 0 || deviceToken == self.deviceToken) {
            return true
        }
        staleCallbacksDropped += 1
        return false
    }

    func propertyAddress(
        _ selector: AudioObjectPropertySelector,
        scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal
    ) -> AudioObjectPropertyAddress {
        return AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: scope,
            mElement: kAudioObjectPropertyElementMain
        )
    }

    func queryDefaultDevice(_ selector: AudioObjectPropertySelector) -> AudioObjectID? {
        var address = propertyAddress(selector)
        var deviceID = AudioObjectID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        let status = AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &address, 0, nil, &size, &deviceID
        )
        if status != noErr || deviceID == kAudioObjectUnknown {
            return nil
        }
        return deviceID
    }

    func queryStringProperty(
        _ objectID: AudioObjectID,
        selector: AudioObjectPropertySelector
    ) -> String? {
        var address = propertyAddress(selector)
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let status = withUnsafeMutablePointer(to: &value) { pointer in
            AudioObjectGetPropertyData(
                objectID, &address, 0, nil, &size, pointer
            )
        }
        guard status == noErr, let cfValue = value?.takeRetainedValue() else {
            return nil
        }
        return cfValue as String
    }

    func queryUInt32Property(
        _ objectID: AudioObjectID,
        selector: AudioObjectPropertySelector
    ) -> UInt32? {
        var address = propertyAddress(selector)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        let status = AudioObjectGetPropertyData(
            objectID, &address, 0, nil, &size, &value
        )
        return status == noErr ? value : nil
    }

    func queryChannelCount(
        _ objectID: AudioObjectID,
        scope: AudioObjectPropertyScope
    ) -> Int? {
        var address = propertyAddress(
            kAudioDevicePropertyStreamConfiguration, scope: scope
        )
        var size: UInt32 = 0
        let sizeStatus = AudioObjectGetPropertyDataSize(
            objectID, &address, 0, nil, &size
        )
        guard sizeStatus == noErr, size > 0 else { return nil }
        let raw = UnsafeMutableRawPointer.allocate(
            byteCount: Int(size),
            alignment: MemoryLayout<AudioBufferList>.alignment
        )
        defer { raw.deallocate() }
        let dataStatus = AudioObjectGetPropertyData(
            objectID, &address, 0, nil, &size, raw
        )
        guard dataStatus == noErr else { return nil }
        let bufferList = UnsafeMutableAudioBufferListPointer(
            raw.assumingMemoryBound(to: AudioBufferList.self)
        )
        var channels = 0
        for buffer in bufferList {
            channels += Int(buffer.mNumberChannels)
        }
        return channels
    }

    // Runs on the stream worker queue, never inside an OS callback. Hardware
    // sample rate/channel values are intentionally NOT mapped into V13 logical
    // PCM format fields: hardware configuration changes are normalized
    // conservatively as configuration_changed.
    func buildRaw(_ descriptor: LiveEventDescriptor) -> [String: Any] {
        var raw: [String: Any] = [
            "schema": rawSchema,
            "source": descriptor.source,
            "kind": descriptor.rawKind,
            "sequence": nextSequence(),
            "observedMs": monotonicMillis(),
        ]
        if let selector = descriptor.selector {
            raw["selector"] = selector
        }
        if let target = descriptor.target {
            raw["target"] = target
        }
        guard descriptor.source == "coreaudio" else {
            return raw
        }
        var deviceID = descriptor.deviceID
        if deviceID == nil {
            if descriptor.selector == "default_input" {
                deviceID = queryDefaultDevice(
                    kAudioHardwarePropertyDefaultInputDevice
                )
            } else if descriptor.selector == "default_output"
                || descriptor.selector == "devices" {
                deviceID = queryDefaultDevice(
                    kAudioHardwarePropertyDefaultOutputDevice
                )
            }
        }
        raw["alive"] = false
        raw["streamActive"] = false
        guard let resolvedID = deviceID,
              resolvedID != AudioObjectID(kAudioObjectUnknown) else {
            return raw
        }
        if let uid = queryStringProperty(
            resolvedID, selector: kAudioDevicePropertyDeviceUID
        ), !uid.isEmpty {
            raw["deviceUID"] = uid
        }
        if let name = queryStringProperty(
            resolvedID, selector: kAudioObjectPropertyName
        ), !name.isEmpty {
            raw["deviceName"] = name
        }
        let alive = queryUInt32Property(
            resolvedID, selector: kAudioDevicePropertyDeviceIsAlive
        ) ?? 0
        raw["alive"] = alive != 0
        let inputChannels = queryChannelCount(
            resolvedID, scope: kAudioDevicePropertyScopeInput
        ) ?? 0
        let outputChannels = queryChannelCount(
            resolvedID, scope: kAudioDevicePropertyScopeOutput
        ) ?? 0
        let target = descriptor.target ?? "output"
        raw["streamActive"] = (target == "input" ? inputChannels : outputChannels) > 0
        return raw
    }

    func enqueueLive(
        _ descriptor: LiveEventDescriptor,
        activeToken: Int,
        deviceToken: Int
    ) {
        stream.enqueueLive(
            descriptor, activeToken: activeToken, deviceToken: deviceToken
        )
    }

    func addListener(
        objectID: AudioObjectID,
        address: AudioObjectPropertyAddress,
        handler: @escaping () -> Void
    ) -> CoreAudioListenerRecord? {
        let block: AudioObjectPropertyListenerBlock = { _, _ in
            handler()
        }
        var mutableAddress = address
        let status = AudioObjectAddPropertyListenerBlock(
            objectID, &mutableAddress, callbackQueue, block
        )
        guard status == noErr else { return nil }
        return CoreAudioListenerRecord(
            objectID: objectID, address: address, queue: callbackQueue, block: block
        )
    }

    func removeListeners(_ records: inout [CoreAudioListenerRecord]) {
        for record in records {
            var address = record.address
            AudioObjectRemovePropertyListenerBlock(
                record.objectID, &address, record.queue, record.block
            )
        }
        records.removeAll()
    }

    func installSystemListenersLocked(activeToken: Int) -> Bool {
        let specs: [(AudioObjectPropertySelector, String, String)] = [
            (kAudioHardwarePropertyDefaultOutputDevice, "default_output", "output"),
            (kAudioHardwarePropertyDefaultInputDevice, "default_input", "input"),
            (kAudioHardwarePropertyDevices, "devices", "output"),
        ]
        for (selector, name, target) in specs {
            let address = propertyAddress(selector)
            guard let record = addListener(
                objectID: AudioObjectID(kAudioObjectSystemObject),
                address: address,
                handler: { [weak self] in
                    guard let self = self else { return }
                    self.enqueueLive(
                        LiveEventDescriptor(
                            source: "coreaudio",
                            rawKind: "property_changed",
                            selector: name,
                            target: target,
                            deviceID: nil
                        ),
                        activeToken: activeToken,
                        deviceToken: 0
                    )
                    if selector == kAudioHardwarePropertyDefaultOutputDevice
                        || selector == kAudioHardwarePropertyDefaultInputDevice {
                        self.requestDeviceListenerRefresh(
                            expectedActiveToken: activeToken
                        )
                    }
                }
            ) else {
                removeListeners(&systemListeners)
                return false
            }
            systemListeners.append(record)
        }
        return true
    }

    func requestDeviceListenerRefresh(expectedActiveToken: Int) {
        stateLock.lock()
        guard active, activeToken == expectedActiveToken else {
            stateLock.unlock()
            return
        }
        deviceRefreshRequestedVersion += 1
        let shouldSchedule = refreshWorkerScheduledToken != activeToken
        let scheduledToken = activeToken
        if shouldSchedule {
            refreshWorkerScheduledToken = activeToken
        }
        stateLock.unlock()
        if shouldSchedule {
            controlQueue.async { [weak self] in
                self?.runCoalescedDeviceListenerRefresh(
                    expectedActiveToken: scheduledToken
                )
            }
        }
    }

    func runCoalescedDeviceListenerRefresh(expectedActiveToken: Int) {
        while true {
            stateLock.lock()
            guard active, activeToken == expectedActiveToken else {
                if refreshWorkerScheduledToken == expectedActiveToken {
                    refreshWorkerScheduledToken = nil
                }
                stateLock.unlock()
                return
            }
            let requested = deviceRefreshRequestedVersion
            if requested == deviceRefreshAppliedVersion {
                if refreshWorkerScheduledToken == expectedActiveToken {
                    refreshWorkerScheduledToken = nil
                }
                stateLock.unlock()
                return
            }
            stateLock.unlock()
            let refreshed = refreshDeviceListenersLocked(
                expectedActiveToken: expectedActiveToken
            )
            stateLock.lock()
            deviceRefreshAppliedVersion = requested
            if !refreshed {
                let stillActive =
                    active && activeToken == expectedActiveToken
                if refreshWorkerScheduledToken == expectedActiveToken {
                    refreshWorkerScheduledToken = nil
                }
                stateLock.unlock()
                if stillActive {
                    stream.enqueueReliabilityLoss(
                        "native_device_listener_refresh_failed"
                    )
                }
                return
            }
            stateLock.unlock()
        }
    }

    @discardableResult
    func refreshDeviceListenersLocked(expectedActiveToken: Int? = nil) -> Bool {
        stateLock.lock()
        guard active else {
            stateLock.unlock()
            return false
        }
        if let expected = expectedActiveToken, expected != activeToken {
            stateLock.unlock()
            return false
        }
        deviceToken += 1
        let currentDeviceToken = deviceToken
        let currentActiveToken = activeToken
        stateLock.unlock()
        removeListeners(&deviceListeners)
        let outputID = queryDefaultDevice(kAudioHardwarePropertyDefaultOutputDevice)
        let inputID = queryDefaultDevice(kAudioHardwarePropertyDefaultInputDevice)
        let targets: [(AudioObjectID?, String)] = [
            (outputID, "output"), (inputID, "input"),
        ]
        for (maybeID, target) in targets {
            guard let deviceID = maybeID else { continue }
            let selectors: [(AudioObjectPropertySelector, String, AudioObjectPropertyScope)] = [
                (kAudioDevicePropertyDeviceIsAlive, "device_alive", kAudioObjectPropertyScopeGlobal),
                (kAudioDevicePropertyStreamConfiguration, "device_stream_configuration", target == "input" ? kAudioDevicePropertyScopeInput : kAudioDevicePropertyScopeOutput),
                (kAudioDevicePropertyNominalSampleRate, "device_sample_rate", kAudioObjectPropertyScopeGlobal),
            ]
            for (selector, name, scope) in selectors {
                let address = propertyAddress(selector, scope: scope)
                guard let record = addListener(
                    objectID: deviceID,
                    address: address,
                    handler: { [weak self] in
                        self?.enqueueLive(
                            LiveEventDescriptor(
                                source: "coreaudio",
                                rawKind: "property_changed",
                                selector: name,
                                target: target,
                                deviceID: deviceID
                            ),
                            activeToken: currentActiveToken,
                            deviceToken: currentDeviceToken
                        )
                    }
                ) else {
                    removeListeners(&deviceListeners)
                    stateLock.lock()
                    if active && activeToken == currentActiveToken {
                        deviceToken += 1
                    }
                    stateLock.unlock()
                    return false
                }
                deviceListeners.append(record)
            }
        }
        return true
    }

    func installAVObserverLocked(activeToken: Int) -> Bool {
        // Observes configuration-change notifications for THIS process's own
        // AVAudioEngine instance only. The engine is never connected, started,
        // or used for hardware/device I/O.
        let audioEngine = AVAudioEngine()
        engine = audioEngine
        let token = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange,
            object: audioEngine,
            queue: nil
        ) { [weak self] _ in
            self?.enqueueLive(
                LiveEventDescriptor(
                    source: "av_audio_engine",
                    rawKind: "configuration_changed",
                    selector: nil,
                    target: nil,
                    deviceID: nil
                ),
                activeToken: activeToken,
                deviceToken: 0
            )
        }
        avTokens.append(token)
        return true
    }

    func installWorkspaceObserversLocked(activeToken: Int) -> Bool {
        let center = NSWorkspace.shared.notificationCenter
        let sleepToken = center.addObserver(
            forName: NSWorkspace.willSleepNotification,
            object: nil,
            queue: nil
        ) { [weak self] _ in
            self?.enqueueLive(
                LiveEventDescriptor(
                    source: "appkit",
                    rawKind: "will_sleep",
                    selector: nil,
                    target: nil,
                    deviceID: nil
                ),
                activeToken: activeToken,
                deviceToken: 0
            )
        }
        let wakeToken = center.addObserver(
            forName: NSWorkspace.didWakeNotification,
            object: nil,
            queue: nil
        ) { [weak self] _ in
            self?.enqueueLive(
                LiveEventDescriptor(
                    source: "appkit",
                    rawKind: "did_wake",
                    selector: nil,
                    target: nil,
                    deviceID: nil
                ),
                activeToken: activeToken,
                deviceToken: 0
            )
        }
        workspaceTokens.append(sleepToken)
        workspaceTokens.append(wakeToken)
        return true
    }

    func uninstallLocked() {
        stateLock.lock()
        active = false
        activeToken += 1
        deviceToken += 1
        refreshWorkerScheduledToken = nil
        deviceRefreshRequestedVersion = 0
        deviceRefreshAppliedVersion = 0
        stateLock.unlock()
        removeListeners(&systemListeners)
        removeListeners(&deviceListeners)
        for token in avTokens {
            NotificationCenter.default.removeObserver(token)
        }
        avTokens.removeAll()
        let workspaceCenter = NSWorkspace.shared.notificationCenter
        for token in workspaceTokens {
            workspaceCenter.removeObserver(token)
        }
        workspaceTokens.removeAll()
        engine?.stop()
        engine = nil
    }

    func install() -> Bool {
        var installed = false
        controlQueue.sync {
            uninstallLocked()
            stateLock.lock()
            active = true
            activeToken += 1
            deviceToken += 1
            let currentActiveToken = activeToken
            stateLock.unlock()
            let systemOK = installSystemListenersLocked(
                activeToken: currentActiveToken
            )
            if !systemOK {
                uninstallLocked()
                return
            }
            let deviceOK = refreshDeviceListenersLocked(
                expectedActiveToken: currentActiveToken
            )
            if !deviceOK {
                uninstallLocked()
                return
            }
            let avOK = installAVObserverLocked(activeToken: currentActiveToken)
            let workspaceOK = installWorkspaceObserversLocked(
                activeToken: currentActiveToken
            )
            if !avOK || !workspaceOK {
                uninstallLocked()
                return
            }
            installed = true
        }
        if !installed {
            return false
        }
        return true
    }

    func uninstall() {
        controlQueue.sync {
            uninstallLocked()
        }
    }
}

// MARK: - Background stdin command reader (never blocks main RunLoop)

final class StdinControlReader {
    let stream: NativeNotificationStream
    let allowSyntheticInjection: Bool
    let onShutdown: () -> Void
    let lock = NSLock()
    var stopped = false
    var thread: Thread?

    init(
        stream: NativeNotificationStream,
        allowSyntheticInjection: Bool,
        onShutdown: @escaping () -> Void
    ) {
        self.stream = stream
        self.allowSyntheticInjection = allowSyntheticInjection
        self.onShutdown = onShutdown
    }

    func start() {
        let worker = Thread { [weak self] in
            self?.run()
        }
        worker.name = "v14.stdin.reader"
        thread = worker
        worker.start()
    }

    func stop() {
        lock.lock()
        stopped = true
        lock.unlock()
    }

    private func isStopped() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return stopped
    }

    private func run() {
        while !isStopped() {
            guard let line = readLine(strippingNewline: true) else {
                break
            }
            if isStopped() { break }
            let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
            if trimmed.isEmpty { continue }
            guard let data = trimmed.data(using: .utf8),
                  let object = try? JSONSerialization.jsonObject(with: data),
                  let command = object as? [String: Any],
                  let op = command["op"] as? String else {
                stream.enqueueProtocolError()
                continue
            }
            if op == "shutdown" {
                break
            }
            if op == "inject_synthetic" || op == "raw_event" {
                if !allowSyntheticInjection {
                    stream.enqueueProtocolError()
                    continue
                }
                if op == "inject_synthetic" {
                    stream.enqueueRaw(command["raw"])
                } else {
                    stream.enqueueRaw(command["raw"] ?? command)
                }
                continue
            }
            stream.enqueueProtocolError()
        }
        onShutdown()
    }
}

// MARK: - Protocol entry point

func parseArguments() -> (mode: String, subscriptionId: String, capacity: Int)? {
    var mode: String? = nil
    var subscriptionId: String? = nil
    var capacity = 64
    let args = CommandLine.arguments
    var index = 1
    while index < args.count {
        let arg = args[index]
        switch arg {
        case "--offline-synthetic-events":
            if mode != nil { return nil }
            mode = "offline"
        case "--live-device-events":
            if mode != nil { return nil }
            mode = "live"
        case "--subscription-id":
            index += 1
            guard index < args.count else { return nil }
            guard subscriptionId == nil else { return nil }
            guard let safe = safeCode(args[index]), safe.count <= 96 else {
                return nil
            }
            subscriptionId = safe
        case "--stream-capacity":
            index += 1
            guard index < args.count, let value = Int(args[index]),
                  value >= 1, value <= 256 else {
                return nil
            }
            capacity = value
        default:
            return nil
        }
        index += 1
    }
    guard let finalMode = mode, let finalSub = subscriptionId else {
        return nil
    }
    return (finalMode, finalSub, capacity)
}

func handshake(
    mode: String,
    subscriptionId: String,
    listenersRegistered: Bool,
    ok: Bool,
    error: String?
) -> [String: Any] {
    let listenersMode: String
    if mode == "offline" {
        listenersMode = "offline_synthetic_no_os_registration"
    } else if listenersRegistered {
        listenersMode = "live_coreaudio_avengine_workspace_registered"
    } else {
        listenersMode = "live_registration_failed"
    }
    return [
        "schema": handshakeSchema,
        "protocol": helperProtocol,
        "role": helperRole,
        "runtime": "swift_coreaudio_avfoundation_appkit",
        "mode": mode == "offline"
            ? "offline_synthetic_events"
            : "live_macos_events",
        "subscriptionId": subscriptionId,
        "rawSchema": rawSchema,
        "normalizedSchema": normalizedSchema,
        "deviceIO": "none",
        "realListenersRegistered": listenersRegistered,
        "listenersMode": listenersMode,
        "tokenChannel": false,
        "nativeLiveReceiverCompiled": true,
        "liveRegistrationDefault": false,
        "iosAvAudioSessionInterruptionAvailable": false,
        "streamMode": "controlled_async_notification_stream",
        "edgeMetadata": false,
        "ok": ok,
        "error": error ?? NSNull(),
        "engineObserverScope": "specific_process_av_audio_engine_instance",
        "workspaceObserverScope": "current_user_workspace_sleep_wake_only",
        "capabilities": [
            "coreaudio_property_normalization",
            "av_audio_engine_configuration_normalization",
            "appkit_sleep_wake_normalization",
            "synthetic_lifecycle_normalization",
        ],
    ]
}

guard let options = parseArguments() else {
    FileHandle.standardError.write(
        Data("usage: macos_device_event_bridge (--offline-synthetic-events|--live-device-events) --subscription-id ID [--stream-capacity N]\n".utf8)
    )
    exit(2)
}

let processor = NativeEventProcessor(
    subscriptionId: options.subscriptionId, mode: options.mode
)
let stream = NativeNotificationStream(
    processor: processor, capacity: options.capacity
)
let shutdownSemaphore = DispatchSemaphore(value: 0)

if options.mode == "offline" {
    // Handshake is written synchronously before the stdin source/stream starts.
    writeJSONLine(
        handshake(
            mode: "offline",
            subscriptionId: options.subscriptionId,
            listenersRegistered: false,
            ok: true,
            error: nil
        )
    )
    stream.open()
    let reader = StdinControlReader(
        stream: stream,
        allowSyntheticInjection: true,
        onShutdown: { shutdownSemaphore.signal() }
    )
    reader.start()
    shutdownSemaphore.wait()
    reader.stop()
    stream.finish()
    exit(0)
} else {
    let receiver = LiveNativeReceiver(stream: stream)
    let installed = receiver.install()
    // Never claim listeners registered when installation failed.
    writeJSONLine(
        handshake(
            mode: "live",
            subscriptionId: options.subscriptionId,
            listenersRegistered: installed,
            ok: installed,
            error: installed ? nil : "native_listener_install_failed"
        )
    )
    if !installed {
        receiver.uninstall()
        stream.abort()
        exit(1)
    }
    stream.open()
    let reader = StdinControlReader(
        stream: stream,
        allowSyntheticInjection: false,
        onShutdown: { shutdownSemaphore.signal() }
    )
    reader.start()
    while true {
        if shutdownSemaphore.wait(timeout: .now()) == .success {
            break
        }
        // Keep main RunLoop alive for AVAudioEngine/NSWorkspace notifications;
        // stdin is read on a background thread and never blocks this loop.
        RunLoop.main.run(mode: .default, before: Date(timeIntervalSinceNow: 0.05))
    }
    reader.stop()
    receiver.uninstall()
    stream.finish()
    exit(0)
}
