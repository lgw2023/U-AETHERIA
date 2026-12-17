import Foundation
import CoreGraphics
import QuartzCore

/// The host owns the clock and the layer. At most three decodes may be
/// outstanding, including cancelled jobs that have not left ImageIO yet.
@MainActor final class Playback {
    static let capacity = 12
    static let concurrency = 3
    let clip: Portrait
    private let folder: URL
    private let layer: CALayer
    private var bounds: CGRect
    private var scale: CGFloat
    private var ready: [Int: CGImage] = [:]
    private var jobs: [UInt64: Task<Void,Never>] = [:]
    private var loading = Set<Int>()
    private var serial: UInt64 = 0
    private var epoch: UInt64 = 0
    private var wanted: Int?
    private var preheating = false
    private var firstAfterSeek: Int?
    private(set) var highWater = 0
    private(set) var workerPeak = 0
    var count: Int { ready.count }
    var pending: Int { jobs.count }
    private(set) var shown: Int?
    private(set) var failure: Error?
    private(set) var stopped = false
    private(set) var delivered = 0
    private(set) var hits = 0

    init(_ folder: URL, layer: CALayer, bounds: CGRect, scale: CGFloat) throws {
        clip = try Portrait.load(folder,accelerated:true)
        self.folder = folder
        self.layer = layer
        self.bounds = bounds
        self.scale = scale
    }
    func resize(_ bounds: CGRect, scale: CGFloat) {
        guard !stopped else { return }
        self.bounds = bounds
        self.scale = scale
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        layer.frame = clip.rect(in: bounds)
        layer.contentsScale = scale
        CATransaction.commit()
    }
    func pause() {
        epoch &+= 1
        for job in jobs.values { job.cancel() }
        loading.removeAll()
        ready.removeAll()
        wanted = nil
        firstAfterSeek = nil
        preheating = false
    }
    private func show(_ image: CGImage, _ index: Int) {
        clip.present(image, in: layer, bounds: bounds, scale: scale)
        committedAt = DispatchTime.now().uptimeNanoseconds
        firstAfterSeek = nil
        shown = index
        delivered += 1
    }
    private(set) var committedAt: UInt64 = 0
    private func pump() {
        guard !stopped, failure == nil, let first = wanted else { return }
        let end = min(clip.frames.count,first+Self.capacity)
        for index in first..<end {
            guard jobs.count < Self.concurrency else { return }
            if index == shown && !preheating || ready[index] != nil || loading.contains(index) { continue }
            // Only the initial demand after a cold start or discontinuity is
            // exclusive. A miss during normal playback must not serialize
            // future decodes and prevent the queue from recovering.
            if firstAfterSeek == first && !preheating && shown != first && loading.contains(first) { return }
            serial &+= 1
            let id = serial, ticket = epoch
            loading.insert(index)
            jobs[id] = Task { [weak self, folder, clip] in
                let result = await Task.detached(priority: .userInitiated) {
                    try autoreleasepool {
                        try clip.playbackImage(folder,index:index)
                    }
                }.result
                guard let self else { return }
                jobs[id] = nil
                if ticket == epoch, let now = wanted {
                    loading.remove(index)
                    if index >= now && index < now+Self.capacity {
                        switch result {
                        case .success(let image):
                            if index == now && !preheating { show(image,index) }
                            else { ready[index] = image }
                            highWater = max(highWater,ready.count)
                        case .failure(let e):
                            failure = e
                            pause()
                        }
                    }
                }
                pump()
            }
            workerPeak = max(workerPeak,jobs.count)
        }
    }
    func prime(_ seconds: Double) async throws {
        guard !stopped else { return }
        pause()
        failure = nil
        let stamp = epoch
        wanted = clip.index(at:seconds)
        preheating = true
        pump()
        await drain()
        if let failure { throw failure }
        guard epoch == stamp else { return }
        preheating = false
        wanted = nil
    }
    func demand(_ seconds: Double) {
        guard !stopped else { return }
        let index = clip.index(at:seconds)
        if wanted == index && !preheating { return }
        if preheating || (wanted != nil && index != (wanted ?? 0)+1 && ready[index] == nil) { pause() }
        failure = nil
        firstAfterSeek = wanted == nil && ready[index] == nil ? index : nil
        wanted = index
        ready = ready.filter { $0.key >= index && $0.key < index+Self.capacity }
        if let image = ready.removeValue(forKey:index) {
            show(image,index)
            hits += 1
        } else if index == 0 && delivered == 0 && serial == 0, let image = clip.poster(folder) {
            // First demand only. No stale decode can own this slot.
            show(image,0)
        }
        pump()
    }
    func drain() async {
        while let job = jobs.values.first { await job.value }
    }
    func close() async {
        stopped = true
        pause()
        await drain()
        shown = nil
        clip.present(nil,in:layer,bounds:bounds,scale:scale)
    }
}
