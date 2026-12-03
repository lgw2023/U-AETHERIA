# IOS-13 配对实验夹具

研究结果见[安全 Spike C 报告](../../docs/spikes/spike-c-results.md)。所有 Python、Swift、SQLite 和证书输入均属于独立实验。程序没有生产 Core 客户端或通用 RPC 转发器。默认测试只在回环接口运行。

## 本机复现

在此目录运行。Mac 专项使用 Apple Silicon、完整 Xcode、已安装的 iOS Simulator runtime。用仓库外的证据目录和虚拟环境。示例工具链为 Python 3.12、cryptography 51.0.0 和 asn1crypto 1.5.1。

```sh
evidence=$(mktemp -d /Volumes/SSD1/ios13-recheck.XXXXXX)
python3.12 -m venv "$evidence/venv"
py="$evidence/venv/bin/python"
"$py" -m pip install cryptography==51.0.0 asn1crypto==1.5.1
"$py" -B -m unittest -v
"$py" -B bonjour_check.py
```

Apple 专项会安装、卸载自己的探针。请使用专为本次创建的 Simulator；下面的退出清理只针对新建的 UDID。从本机可用 runtime 列表选取对应版本。

```sh
(
  set -eu
  sim=$(xcrun simctl create IOS13-Disposable com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-26-5)
  trap 'xcrun simctl shutdown "$sim" 2>/dev/null || true; xcrun simctl delete "$sim"' EXIT
  xcrun simctl boot "$sim"
  xcrun simctl bootstatus "$sim" -b
  "$py" -B apple_checks.py "$evidence/apple" "$sim"
  # C2 原生安装与审批的调用见下方；需要先构建签名 helper。
)
```

`apple_checks.py` 比较默认系统信任与每安装独占锚，测量 Keychain/硬件 API，再对同一模拟器 app 实际卸载重装。`installation_check.py` 通过私有管道传入合成引导信息。iOS 生成安装 ID、容器 marker 和公钥绑定，签名后直接经 TLS 兑换证书。Mac 通过签名 AppKit 子进程审批，手机经 mTLS 取出、轮换并清理凭据。模拟器的系统授权提示不在该测试覆盖范围内。

## 一次性真机权限窗口

`privacy_fixture.py` 生成一个独立 Xcode 工程，资源只含测试根的公有 DER、预期 DNS 名和本次服务标识。它在指定接口开一个临时 TLS 服务，只有一次性 challenge 和设备签名核验。注册仅限该接口，默认窗口 600 秒，到期或中断后取消注册、关闭端口并回收临时私钥。下面以 lo0 构建和检查工程。

```sh
"$py" -B privacy_fixture.py lo0 "$evidence/privacy-build" --seconds 2
xcodebuild -project "$evidence/privacy-build/Privacy.xcodeproj" -scheme Privacy -sdk iphoneos \
  -derivedDataPath "$evidence/DerivedData" SYMROOT="$evidence/Products" OBJROOT="$evidence/Intermediates" \
  CODE_SIGNING_ALLOWED=NO build
```

约定真实 iPhone 验收窗口后，维护者选择实际 Wi-Fi 的 en 接口和新目录启动该脚本，保留进程，使用当前生成的工程、开发团队及测试机签名运行。每轮生成全新根，旧工程不会接受新一轮的服务。使用者只需在同一 Wi-Fi 的前台探针中触发发现，先拒绝，然后从设置放行并重试；维护者记录权限提示、连接、设备签名和清理结果。无需安装信任根或重置整机隐私。该 Mac CLI 专门用于验证手机侧。Mac 侧权限归属另需从正式签名的 app 启动实际 helper。

## C2 本机复核

以下命令在本目录执行。使用上文的专用 Simulator、虚拟环境和新证据目录，在同一 shell 中运行。签名身份由本机已授权的 Apple Development 证书提供，team 取签名结果。实验副本、日志及 SQLite 保存到工作树外。每次为输出目录选择新名称。

```sh
export PYTHONPATH="$(cd ../.. && pwd)"
export PYTHONDONTWRITEBYTECODE=1
identity=$(security find-identity -v -p codesigning | awk '/Apple Development/ {print $2; exit}')
test -n "$identity" || exit 1
swiftc apple/HostRoot.swift -o "$evidence/host-root"
codesign -f --options runtime --timestamp=none -s "$identity" "$evidence/host-root"
swiftc -D C2_FIXTURE_CONTROLS apple/Approval.swift -o "$evidence/approval-fixture"
codesign -f -i org.uaetheria.spike-c2.approval.fixture --options runtime --timestamp=none -s "$identity" "$evidence/approval-fixture"
team=$(codesign -dv --verbose=4 "$evidence/approval-fixture" 2>&1 | sed -n 's/^TeamIdentifier=//p')
C2_SQLITE_EVIDENCE="$evidence/restore" "$py" -m unittest -v test_spike test_c2
"$py" host_root_check.py "$evidence/host-root" "$evidence"
"$py" signed_lab_check.py "$identity" "$team" "$evidence/signed-lab"
"$py" installation_check.py "$sim" "$evidence/approval-fixture" "$team"
"$py" phone_binding_check.py "$sim" "$evidence/app-binding"
"$py" recount_wire.py /Volumes/SSD1/ios13-spike-c-evidence-1796283717173
```

人工审批版编译同一份 `Approval.swift`，省略 `C2_FIXTURE_CONTROLS`，签名标识取 `org.uaetheria.spike-c2.approval`；Host 调用 `signed_review` 时省略 `fixture_action`。该入口和测试控制只位于 Spike。真机放行后，核对探针显示的完整公钥指纹、服务端回传的签名确认，再点「清理本次测试身份」。清理成功后退出探针和 Mac 夹具。
