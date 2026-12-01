import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public protocol CorePreviewTransporting: Sendable {
    func session() async throws -> CorePreviewEnvelope
    func submit(scope: CorePreviewScope, operationID: String, text: String) async throws -> CorePreviewEnvelope
    func snapshot(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope
    func cancel(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope
}

/// Only speaks the private IOS-04 bridge protocol. It never follows redirects,
/// persists cookies, or substitutes an in-memory Mock after a network failure.
public struct CorePreviewTransport: CorePreviewTransporting {
    private let configuration: CorePreviewConfiguration
    private let conversation: CoreConversationTarget?
    private let makeSessionConfiguration: @Sendable () -> URLSessionConfiguration

    public init(configuration: CorePreviewConfiguration, conversation: CoreConversationTarget? = nil) {
        self.configuration = configuration
        self.conversation = conversation
        makeSessionConfiguration = { .ephemeral }
    }

    init(configuration: CorePreviewConfiguration, conversation: CoreConversationTarget? = nil,
         makeSessionConfiguration: @escaping @Sendable () -> URLSessionConfiguration) {
        self.configuration = configuration
        self.conversation = conversation
        self.makeSessionConfiguration = makeSessionConfiguration
    }

    public func session() async throws -> CorePreviewEnvelope {
        guard let conversation else { return try await request(path: "session", kind: .session, body: nil) }
        let target = conversation.scope
        guard target.valid, target.bridgeID == configuration.bridgeID else { throw CorePreviewError.invalidResponse }
        let reply = try await request(namespace: "ios07", path: "session", kind: .session,
                                      body: ["bridge_id": target.bridgeID, "character_id": target.characterID,
                                             "conversation_id": target.conversationID])
        guard reply.scope.sameAuthority(as: target) else { throw CorePreviewError.invalidResponse }
        return reply
    }

    public func submit(scope: CorePreviewScope, operationID: String, text: String) async throws -> CorePreviewEnvelope {
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              text.unicodeScalars.count <= 4_000 else { throw CorePreviewError.invalidResponse }
        var body = try operationBody(scope: scope, operationID: operationID)
        body["text"] = text
        return try await request(path: "submit", kind: .operation, body: body)
    }

    public func snapshot(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        try await request(path: "snapshot", kind: .operation,
                          body: operationBody(scope: scope, operationID: operationID))
    }

    public func cancel(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        try await request(path: "cancel", kind: .cancellation,
                          body: operationBody(scope: scope, operationID: operationID))
    }

    private func operationBody(scope: CorePreviewScope, operationID: String) throws -> [String: String] {
        guard scope.valid, scope.bridgeID == configuration.bridgeID,
              conversation.map({ $0.scope.sameAuthority(as: scope) }) ?? true,
              CorePreviewConfiguration.safeIdentifier(operationID) else { throw CorePreviewError.invalidResponse }
        return ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
                "character_id": scope.characterID, "conversation_id": scope.conversationID,
                "operation": operationID]
    }

    private func request(namespace: String = "ios04", path: String, kind: CorePreviewWire.Kind,
                         body: [String: String]?) async throws -> CorePreviewEnvelope {
        let url = configuration.baseURL.appendingPathComponent(namespace).appendingPathComponent(path)
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        }
        let response = try await CorePreviewBoundedRequest().run(request, makeConfiguration: makeSessionConfiguration)
        guard response.1.statusCode == 200 else {
            throw namespace == "ios07"
                ? CoreConversationsWire.serverCode(response.0, status: response.1.statusCode)
                : CorePreviewWire.serverCode(response.0, status: response.1.statusCode)
        }
        return try CorePreviewWire.decode(response.0, kind: kind, bridgeID: configuration.bridgeID)
    }
}

/// A separate bounded collector for each request. The lock covers cancellation
/// from a Swift Task and the URLSession delegate queue. Data is capped while it
/// arrives, rather than after URLSession has allocated an unbounded response.
final class CorePreviewBoundedRequest: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<(Data, HTTPURLResponse), Error>?
    private var session: URLSession?
    private var task: URLSessionDataTask?
    private var expectedURL: URL?
    private var response: HTTPURLResponse?
    private var data = Data()
    private var finished = false

    func run(_ request: URLRequest,
             makeConfiguration: @Sendable () -> URLSessionConfiguration) async throws -> (Data, HTTPURLResponse) {
        try await withTaskCancellationHandler(operation: {
            try await withCheckedThrowingContinuation { continuation in
                lock.lock()
                if finished {
                    lock.unlock()
                    continuation.resume(throwing: CancellationError())
                    return
                }
                self.continuation = continuation
                expectedURL = request.url
                let configuration = makeConfiguration()
                configuration.urlCache = nil
                configuration.httpCookieStorage = nil
                configuration.httpShouldSetCookies = false
                configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
                configuration.timeoutIntervalForRequest = 6
                configuration.timeoutIntervalForResource = 8
                let session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
                let task = session.dataTask(with: request)
                self.session = session
                self.task = task
                lock.unlock()
                task.resume()
            }
        }, onCancel: {
            self.finish(.failure(CancellationError()))
        })
    }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        // In particular, never forward the bridge token to a redirect target.
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask,
                    didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        lock.lock()
        let expected = expectedURL
        let alreadyFinished = finished
        lock.unlock()
        guard !alreadyFinished, let response = response as? HTTPURLResponse,
              response.url == expected,
              response.mimeType?.lowercased() == "application/json" else {
            completionHandler(.cancel)
            finish(.failure(CorePreviewError.invalidResponse))
            return
        }
        guard response.expectedContentLength <= CorePreviewWire.maximumBytes else {
            completionHandler(.cancel)
            finish(.failure(CorePreviewError.responseTooLarge))
            return
        }
        lock.lock()
        self.response = response
        lock.unlock()
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive chunk: Data) {
        lock.lock()
        guard !finished else { lock.unlock(); return }
        guard chunk.count <= CorePreviewWire.maximumBytes - data.count else {
            lock.unlock()
            finish(.failure(CorePreviewError.responseTooLarge))
            return
        }
        data.append(chunk)
        lock.unlock()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let response = response
        let data = data
        lock.unlock()
        if let error {
            if (error as NSError).code == NSURLErrorCancelled {
                finish(.failure(CancellationError()))
            } else {
                finish(.failure(CorePreviewError.transport))
            }
        } else if let response {
            finish(.success((data, response)))
        } else {
            finish(.failure(CorePreviewError.invalidResponse))
        }
    }

    private func finish(_ result: Result<(Data, HTTPURLResponse), Error>) {
        lock.lock()
        guard !finished else { lock.unlock(); return }
        finished = true
        let continuation = continuation
        let session = session
        let task = task
        self.continuation = nil
        self.session = nil
        self.task = nil
        data.removeAll(keepingCapacity: false)
        lock.unlock()
        task?.cancel()
        session?.invalidateAndCancel()
        continuation?.resume(with: result)
    }
}
