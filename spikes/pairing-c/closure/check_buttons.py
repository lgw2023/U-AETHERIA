"""Actual Simulator taps with sealed, per-case resources in a dedicated build."""

import base64
import json
import plistlib
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4
from pki import DER, Issuer
from privacy_fixture import project as create_project

p = Path(sys.argv[1]).resolve()
p.mkdir(mode=0o700)
w = Path(__file__).resolve().parents[3]
ident = str(uuid4())
inputs = dict(
    run=ident,
    expires=time.time() + 1500,
    anchor=base64.b64encode(Issuer().cert.public_bytes(DER)).decode(),
    candidates=[dict(dns=ident + ".local", port=1, name="valid", expected=True)],
)
project = create_project(p, inputs)
(p / "Phone/expired.json").write_text(json.dumps(dict(inputs, expires=1)))
(p / "Phone/damaged.json").write_text("{")
b = project / "project.pbxproj"
doc = plistlib.loads(b.read_bytes())
o = doc["objects"]
root = o[doc["rootObject"]]
app_id = root["targets"][0]


def obj(cls, **fields):
    k = f"B{len(o):023X}"
    o[k] = dict(isa=cls, **fields)
    return k


prod = obj(
    "PBXFileReference",
    explicitFileType="wrapper.cfbundle",
    path="BrowseTests.xctest",
    sourceTree="BUILT_PRODUCTS_DIR",
)
o[root["productRefGroup"]]["children"].append(prod)
folder = p / "BrowseTests"
folder.mkdir()
shutil.copyfile(Path(__file__).with_name("BrowseTests.swift"), folder / "Browse.swift")
group = obj(
    "PBXFileSystemSynchronizedRootGroup", path="BrowseTests", sourceTree="<group>"
)
o[root["mainGroup"]]["children"].append(group)
proxy = obj(
    "PBXContainerItemProxy",
    containerPortal=doc["rootObject"],
    proxyType=1,
    remoteGlobalIDString=app_id,
    remoteInfo="Privacy",
)
dep = obj("PBXTargetDependency", target=app_id, targetProxy=proxy)
conf = [
    obj(
        "XCBuildConfiguration",
        name=k,
        buildSettings={
            "PRODUCT_BUNDLE_IDENTIFIER": "org.uaetheria.c3.uicheck",
            "GENERATE_INFOPLIST_FILE": "YES",
            "TEST_TARGET_NAME": "Privacy",
            "SWIFT_VERSION": "5.0",
            "IPHONEOS_DEPLOYMENT_TARGET": "17.0",
            "TARGETED_DEVICE_FAMILY": "1",
            "PRODUCT_NAME": "BrowseTests",
            "SDKROOT": "iphoneos",
        },
    )
    for k in ["Debug", "Release"]
]
configs = obj(
    "XCConfigurationList",
    buildConfigurations=conf,
    defaultConfigurationIsVisible="0",
    defaultConfigurationName="Debug",
)
phases = [
    obj(
        t,
        files=[],
        buildActionMask="2147483647",
        runOnlyForDeploymentPostprocessing="0",
    )
    for t in [
        "PBXSourcesBuildPhase",
        "PBXFrameworksBuildPhase",
        "PBXResourcesBuildPhase",
    ]
]
ui = obj(
    "PBXNativeTarget",
    name="BrowseTests",
    productName="BrowseTests",
    productReference=prod,
    productType="com.apple.product-type.bundle.ui-testing",
    buildConfigurationList=configs,
    buildPhases=phases,
    buildRules=[],
    dependencies=[dep],
    fileSystemSynchronizedGroups=[group],
)
root["targets"].append(ui)
root.setdefault("attributes", {})["TargetAttributes"] = {ui: {"TestTargetID": app_id}}
b.write_bytes(plistlib.dumps(doc))
scheme = ET.parse(
    w
    / "clients/ios/AetheriaPreview.xcodeproj/xcshareddata/xcschemes/AetheriaPreview.xcscheme"
)
for ref in scheme.iter("BuildableReference"):
    istest = ref.get("BuildableName", "").endswith(".xctest")
    ref.attrib.update(
        BlueprintIdentifier=ui if istest else app_id,
        BuildableName="BrowseTests.xctest" if istest else "Privacy.app",
        BlueprintName="BrowseTests" if istest else "Privacy",
        ReferencedContainer="container:Privacy.xcodeproj",
    )
sd = project / "xcshareddata/xcschemes"
sd.mkdir(parents=True, exist_ok=True)
scheme.write(sd / "Privacy.xcscheme", encoding="utf-8", xml_declaration=True)
for entry in o.values():
    if entry["isa"] == "XCBuildConfiguration":
        entry["buildSettings"]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"] = (
            "IOS13_UI_FIXTURE"
        )
b.write_bytes(plistlib.dumps(doc))
sim = sys.argv[2]
container_query = [
    "xcrun",
    "simctl",
    "get_app_container",
    sim,
    "org.uaetheria.spike-c.privacy",
    "data",
]
previous = subprocess.run(container_query, capture_output=True, text=True)
old_events = set()
if previous.returncode == 0:
    timeline = Path(previous.stdout.strip()) / "Documents/Timeline"
    old_events = {f.name for f in timeline.glob("*.json")}
subprocess.run(
    [
        "xcodebuild",
        "test",
        "-project",
        project,
        "-scheme",
        "Privacy",
        "-destination",
        "id=" + sim,
        "-derivedDataPath",
        p / "dd",
        "SYMROOT=" + str(p / "products"),
        "OBJROOT=" + str(p / "objects"),
        "-parallel-testing-enabled",
        "NO",
        "-resultBundlePath",
        p / "tap.xcresult",
    ],
    check=True,
)
container = Path(subprocess.check_output(container_query, text=True).strip())
events = [
    json.loads(f.read_bytes())
    for f in (container / "Documents/Timeline").glob("*.json")
    if f.name not in old_events
]
buttons = [e for e in events if e["event"] == "browse-button"]
assert len(buttons) == 4
assert [e["run"] for e in events if e["event"] == "browse-start"] == [ident]
for e in buttons:
    scoped = [i for i in events if i.get("attempt") == e["attempt"]]
    start = [i for i in scoped if i["event"] == "browse-start"]
    ended = [i for i in scoped if i["event"] == "browse-ended"]
    assert (len(start), len(ended)) in [(1, 0), (0, 1)]
assert sorted(e["reason"] for e in events if e["event"] == "browse-ended") == [
    "damaged",
    "expired",
    "missing",
]
assert len([e for e in events if e["event"] == "cancel-button"]) == 1
assert not (container / "Library/Application Support/c2-marker").exists()
assert not any(
    e["event"] in ("bonjour-service-selected", "pending-no-session", "rotated")
    for e in events
)
(p / "button-events.json").write_text(json.dumps(events, indent=2))
