import AetheriaPreview
import Foundation

/// Capability URLs are supplied explicitly by the local Simulator test runner.
/// No endpoint is discoverable or configurable in the device/Release product UI.
struct AvatarPreviewSource {
    let baseURL: URL

    static var configured: AvatarPreviewSource? {
        #if DEBUG && targetEnvironment(simulator)
        let arguments = ProcessInfo.processInfo.arguments
        guard let index = arguments.firstIndex(of: "--preview-renderer-url"),
              arguments.indices.contains(index + 1) else { return nil }
        return AvatarPreviewSource(rawValue: arguments[index + 1])
        #else
        return nil
        #endif
    }

    private init?(rawValue: String) {
        guard let parts = URLComponents(string: rawValue),
              parts.scheme == "http", parts.host == "127.0.0.1",
              let port = parts.port, (1...65_535).contains(port),
              parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil else { return nil }
        let path = parts.percentEncodedPath
        guard path.first == "/", path.last == "/" else { return nil }
        let token = String(path.dropFirst().dropLast())
        let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
        guard (32...128).contains(token.utf8.count),
              token.unicodeScalars.allSatisfy({ allowed.contains($0) }),
              let url = parts.url else { return nil }
        baseURL = url
    }

    func pageURL(for request: AvatarPreviewSession.Request) -> URL {
        var parts = URLComponents(url: baseURL.appendingPathComponent("host.html"), resolvingAgainstBaseURL: false)!
        parts.queryItems = [
            URLQueryItem(name: "generation", value: String(request.generation)),
            URLQueryItem(name: "mode", value: request.mode == .staticFrame ? "static" : "animated")
        ]
        return parts.url!
    }
}

#if DEBUG && targetEnvironment(simulator)
import CoreFoundation
import SwiftUI
import WebKit

/// Start loading only after UIKit attaches and sizes the surface. Layout/window
/// callbacks also release a validated receipt that arrived during reparenting.
@MainActor
final class AvatarViewportWebView: WKWebView {
    var onViewportReady: (() -> Void)?

    override func didMoveToWindow() {
        super.didMoveToWindow()
        notifyViewportReady()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        notifyViewportReady()
    }

    private func notifyViewportReady() {
        guard window != nil, bounds.width > 0, bounds.height > 0 else { return }
        onViewportReady?()
    }
}

@MainActor
struct AvatarWebView: UIViewRepresentable {
    let source: AvatarPreviewSource
    let request: AvatarPreviewSession.Request
    let controller: AvatarPreviewController

    func makeCoordinator() -> Coordinator {
        Coordinator(source: source, request: request, controller: controller)
    }

    func makeUIView(context: Context) -> AvatarViewportWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.mediaTypesRequiringUserActionForPlayback = .all
        configuration.allowsAirPlayForMediaPlayback = false
        configuration.userContentController.add(context.coordinator, name: "avatarPreview")

        let view = AvatarViewportWebView(frame: .zero, configuration: configuration)
        view.isOpaque = false
        view.backgroundColor = .clear
        view.scrollView.backgroundColor = .clear
        view.scrollView.isScrollEnabled = false
        view.isUserInteractionEnabled = false
        view.isAccessibilityElement = false
        view.accessibilityElementsHidden = true
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        context.coordinator.start(view)
        return view
    }

    func updateUIView(_ uiView: AvatarViewportWebView, context: Context) {
        // Request identity is the SwiftUI .id. A new generation creates a new view.
    }

    static func dismantleUIView(_ uiView: AvatarViewportWebView, coordinator: Coordinator) {
        coordinator.dispose()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler, WKUIDelegate {
        private let source: AvatarPreviewSource
        private let request: AvatarPreviewSession.Request
        private let pageURL: URL
        private let hostID = UUID()
        private weak var controller: AvatarPreviewController?
        private weak var webView: AvatarViewportWebView?
        private var timeout: Task<Void, Never>?
        private var disposed = false
        private var loadStarted = false
        private var firstFrameReceived = false
        private var pendingFirstFrame: AvatarPreviewContent?

        init(source: AvatarPreviewSource, request: AvatarPreviewSession.Request,
             controller: AvatarPreviewController) {
            self.source = source
            self.request = request
            self.pageURL = source.pageURL(for: request)
            self.controller = controller
        }

        func start(_ webView: AvatarViewportWebView) {
            self.webView = webView
            controller?.attachHost(id: hostID, generation: request.generation) { [weak self] in
                self?.dispose()
            }
            guard !disposed else { return }
            webView.onViewportReady = { [weak self] in
                self?.viewportReady()
            }
            viewportReady()
        }

        private func viewportReady() {
            guard !disposed, let webView, webView.window != nil,
                  webView.bounds.width > 0, webView.bounds.height > 0,
                  controller?.session.context.isVisible == true,
                  controller?.session.request?.generation == request.generation else { return }
            confirmPendingFirstFrame()
            guard !loadStarted else { return }
            loadStarted = true
            timeout = Task { [weak self] in
                do { try await Task.sleep(nanoseconds: 12_000_000_000) }
                catch { return }
                guard let self, !self.disposed, !self.firstFrameReceived else { return }
                self.fail(.firstFrameTimeout)
            }
            webView.load(URLRequest(url: pageURL, cachePolicy: .reloadIgnoringLocalCacheData,
                                    timeoutInterval: 12))
        }

        func dispose() {
            guard !disposed else { return }
            disposed = true
            timeout?.cancel()
            timeout = nil
            pendingFirstFrame = nil
            if let webView {
                webView.onViewportReady = nil
                webView.configuration.userContentController.removeScriptMessageHandler(forName: "avatarPreview")
                webView.navigationDelegate = nil
                webView.uiDelegate = nil
                webView.evaluateJavaScript("window.avatarPreviewDispose?.()", completionHandler: nil)
                webView.stopLoading()
                webView.removeFromSuperview()
            }
            webView = nil
            controller?.detachHost(id: hostID)
        }

        private func fail(_ reason: AvatarPreviewSession.Failure) {
            guard !disposed else { return }
            controller?.fail(generation: request.generation, reason: reason)
            dispose()
        }

        func userContentController(_ userContentController: WKUserContentController,
                                   didReceive message: WKScriptMessage) {
            guard !disposed, message.name == "avatarPreview",
                  message.webView === webView, message.frameInfo.isMainFrame,
                  message.frameInfo.request.url == pageURL,
                  webView?.url == pageURL,
                  message.frameInfo.securityOrigin.protocol == "http",
                  message.frameInfo.securityOrigin.host == "127.0.0.1",
                  message.frameInfo.securityOrigin.port == source.baseURL.port else { return }

            guard let body = message.body as? [String: Any],
                  let number = body["generation"] as? NSNumber,
                  CFGetTypeID(number) != CFBooleanGetTypeID(),
                  number.doubleValue.isFinite,
                  number.doubleValue >= 0,
                  number.doubleValue <= 9_007_199_254_740_991,
                  number.doubleValue.rounded(.down) == number.doubleValue else {
                fail(.invalidMessage)
                return
            }
            guard UInt64(number.doubleValue) == request.generation else { return }
            let mode = request.mode == .staticFrame ? "static" : "animated"
            guard body["mode"] as? String == mode else {
                fail(.invalidMessage)
                return
            }
            switch body["kind"] as? String {
            case "firstFrame":
                guard let rawContent = body["content"] as? String,
                      let content = AvatarPreviewContent(rawValue: rawContent) else {
                    fail(.invalidMessage)
                    return
                }
                guard !firstFrameReceived, pendingFirstFrame == nil else { return }
                pendingFirstFrame = content
                confirmPendingFirstFrame()
            case "failed":
                fail(.loadFailed)
            default:
                fail(.invalidMessage)
            }
        }

        private func confirmPendingFirstFrame() {
            guard !disposed, !firstFrameReceived, let content = pendingFirstFrame,
                  let webView, webView.window != nil,
                  webView.bounds.width > 0, webView.bounds.height > 0,
                  controller?.session.context.isVisible == true,
                  controller?.session.request?.generation == request.generation else { return }
            firstFrameReceived = true
            pendingFirstFrame = nil
            timeout?.cancel()
            timeout = nil
            controller?.receiveFirstFrame(generation: request.generation, content: content)
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let allowed = !disposed && navigationAction.targetFrame?.isMainFrame == true
                && navigationAction.request.url == pageURL
            decisionHandler(allowed ? .allow : .cancel)
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let allowed = !disposed && navigationResponse.isForMainFrame
                && navigationResponse.response.url == pageURL
                && (navigationResponse.response as? HTTPURLResponse)?.statusCode == 200
                && navigationResponse.canShowMIMEType
            decisionHandler(allowed ? .allow : .cancel)
            if !allowed && !disposed { fail(.loadFailed) }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                     withError error: Error) {
            fail(.loadFailed)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            fail(.loadFailed)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            fail(.webProcessTerminated)
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            nil
        }
    }
}
#endif
