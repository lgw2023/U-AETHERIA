"""Build the committed v1 JSON Schema from its field definitions."""
from pathlib import Path
from studio.io import json_bytes

number = {"type": "number"}
integer = {"type": "integer"}
string = {"type": "string", "minLength": 1}
ident = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$"}
sha = {"type": "string", "pattern": "^[0-9a-f]{64}$"}


def enum(*values):
    return {"enum": list(values)}


def arr(item, minimum=0, maximum=None, unique=False):
    result = {"type": "array", "items": item, "minItems": minimum}
    if maximum is not None:
        result["maxItems"] = maximum
    if unique:
        result["uniqueItems"] = True
    return result


def obj(required, **optional):
    return {"type": "object", "required": list(required), "additionalProperties": False,
            "properties": required | optional}


def mapping(value, minimum=0):
    return {"type": "object", "minProperties": minimum, "propertyNames": ident,
            "additionalProperties": value}


point = arr(number, 2, 2)
offset = arr(integer, 2, 2)
bounds = arr(integer, 4, 4)
scalar = {"type": "number", "minimum": 0, "maximum": 1}
status = enum("inferred", "confirmed", "frozen", "unknown")
distribution = enum("private", "redistributable", "conditional", "unknown")
semantic = enum("root", "torso", "neck", "head", "skin", "hair", "lid", "iris", "sclera", "mouth",
                "brow", "limb", "foot", "clothing", "accessory", "overlay", "unspecified")
capability = enum("head", "gaze", "blink", "breath", "lip_sync", "physics",
                  "expression", "action", "embodied")
properties = dict(
    schema_version={"const": 1},
    character_id=ident, body_form_id=ident, outfit_id=ident, package_id=ident,
    package_version={"type": "string", "pattern": r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"},
    canvas=obj(dict(size=offset, origin={"const": "top-left"}, axes={"const": "right-down"},
                    units={"const": "source-pixel"}, anatomy={"const": "character"},
                    rgba={"const": "straight-rgba8"})),
    sources=mapping(obj(dict(file=string, sha256=sha, author=string, origin=string,
                             license=string, distribution=distribution, status=status),
                        offset=offset, member=string, member_sha256=sha, layer=string,
                        rgba_sha256=sha), 1),
    anchors=mapping(obj(dict(point=point, status=status))),
    joints=mapping(obj(dict(parent={"anyOf": [ident, {"type": "null"}]}, pivot=ident)), 1),
    parts=arr(obj(dict(id=ident, source=ident, semantic=semantic, status=status,
                       side=enum("left", "right", "center", "unspecified"),
                       parent=ident, z=integer, neutral_opacity=scalar,
                       ownership=enum("exclusive", "allocate", "hidden"),
                       weights=mapping(scalar, 1)),
                  bounds=bounds, gaze_bounds=bounds, pivot=ident, mesh=offset, occluded_by=arr(ident, unique=True),
                  deformation=obj(dict(version={"const": 1}, max_offset_px=number),
                                  controls=mapping(arr(obj(dict(vertex=integer, offset=point)), 1), 1),
                                  vertex_weights=arr(mapping(scalar, 1), 4, 1024)),
                  hidden_source=enum("authored", "unknown")), 1, 256),
    parameters=mapping(obj(dict(range=point, effects=arr(
        obj(dict(target=ident, channel=enum("x", "y", "rotate", "scale_x", "scale_y", "opacity"),
                 gain=number)))))),
    actions=mapping(obj(dict(kind=capability, probe=mapping(number, 1)), side=enum("left", "right"))),
    declared_capabilities=arr(capability, unique=True),
    renderer_mappings=mapping(obj(dict(adapter_version=ident, status=enum("candidate", "experimental"),
                                      channels=mapping(ident), entrypoints=mapping(string)))),
)
motion_foot = obj(dict(x=ident, y=ident))
root = obj(properties, motion_binding=obj(dict(version={"const": 1}, facing=enum("left", "right", "front", "back"),
                                                left=motion_foot, right=motion_foot)), reference=ident, transparent_rgb=ident, notes=arr(string),
           physics=arr(obj(dict(driver=ident, output=ident, frequency_hz=number, damping=number)),
                       maximum=16),
           embodied_states=arr(enum("DoubleSupport", "Staggered", "Neutral", "Idle"), unique=True))
root.update({"$schema": "https://json-schema.org/draft/2020-12/schema",
             "$id": "https://u-aetheria.invalid/avatar-studio/recipe-v1.json"})
Path("schema/recipe-v1.json").write_bytes(json_bytes(root))
