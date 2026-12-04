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
swiftc -D C2_FIXTURE_CONTROLS apple/Approval.swift -o "$evidence/approval-fixture"
codesign -f -i org.uaetheria.spike-c2.approval.fixture --options runtime --timestamp=none -s "$identity" "$evidence/approval-fixture"
team=$(codesign -dv --verbose=4 "$evidence/approval-fixture" 2>&1 | sed -n 's/^TeamIdentifier=//p')
C2_SQLITE_EVIDENCE="$evidence/restore" "$py" -m unittest -v test_spike test_c2
"$py" signed_lab_check.py "$identity" "$team" "$evidence/signed-lab"
"$py" installation_check.py "$sim" "$evidence/approval-fixture" "$team"
"$py" phone_binding_check.py "$sim" "$evidence/app-binding"
"$py" recount_wire.py /Volumes/SSD1/ios13-spike-c-evidence-1796283717173
```

人工审批版编译同一份 `Approval.swift`，省略 `C2_FIXTURE_CONTROLS`，签名标识取 `org.uaetheria.spike-c2.approval`；Host 调用 `signed_review` 时省略 `fixture_action`。该入口和测试控制只位于 Spike。真机放行后，核对探针显示的完整公钥指纹、服务端回传的签名确认，再点「清理本次测试身份」。清理成功后退出探针和 Mac 夹具。

## Final closure 隔离专项

C2 旧的 HostRoot CLI 在本分支已退役。评审原实现请使用固定父提交。closure 目录的原生签名器只接受系统提供的 IPC peer。每次构建把合成 namespace、独立钥匙串位置、两枚叶公钥和本次世代封进测试程序。开发签名的固定请求驱动仅用于实验。

在本目录导出 `PYTHONPATH="$PWD:$PWD/../.."` 和 `PYTHONDONTWRITEBYTECODE=1`。以仓库外全新目录作为 `run`，指定 `C2_TEST_KEYCHAIN="$run/synthetic.keychain-db"` 后执行 `python closure/check_signer.py "$run" "$identity"`。脚本使用 Swift、Go 标准库 X.509、本机 Security framework 和 SQLite。会生成单独的测试钥匙串并精确删除。Apple 证书必须来自本次核验过的 Team。SQLite、私有签名产物和系统日志只保留在 SSD。

`closure/device_build.py` 不带工程参数时生成无局域网输入的真机预检包。实际设备运行 `-fixture offline`，读回 Documents/offline.json。只有该项通过后，才启动一次性私网窗口。设备与 Mac 同一局域网时，`privacy_fixture.py` 可绑定选定接口的私网 IPv4 或带 scope 的 IPv6 链路本地地址。交互式探针必须持有尚未过期的 run。到期后回收旧夹具、重新生成工程并签名安装。测试身份清理使用串行队列和只读 missing 回查。锁屏采样按钮在限时后台任务中亲自调用 Security API，设备挂起导致的缺样单独登记。

`closure/phone_check.py` 使用专用 Simulator，一次新回环夹具覆盖延迟回包、重试、取消和清理，输出双端验签摘要。`closure/stage.py` 从当前安装的固定 A28 复制正式主包，逐件签名，更新摘要后封签。通过 LaunchServices 打开该副本并传入 `--closure-offline` 可单独检查运行目录、UUID 与 helper 责任链。前台观察时从同一路径启动局域网专项。
