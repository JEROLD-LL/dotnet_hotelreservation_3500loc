"""A small JSON Schema validator (the draft 2020-12 subset the unit_test_facts schemas use).

Supported: $ref to #/..., type (name or list), enum, const, required, properties, additionalProperties
(boolean or schema), propertyNames, items, minItems, minLength, minimum, pattern, oneOf, not.
validate() returns a list of {"path", "message"}; an empty list means the instance is valid.
"""

from __future__ import annotations

import re


def _type_ok(inst, name):
    if name == "null":
        return inst is None
    if name == "boolean":
        return isinstance(inst, bool)
    if name == "integer":
        return (isinstance(inst, int) and not isinstance(inst, bool)) or (isinstance(inst, float) and inst.is_integer())
    if name == "number":
        return isinstance(inst, (int, float)) and not isinstance(inst, bool)
    if name == "string":
        return isinstance(inst, str)
    if name == "array":
        return isinstance(inst, list)
    if name == "object":
        return isinstance(inst, dict)
    return False


def _type_name(inst):
    if inst is None:
        return "null"
    if isinstance(inst, bool):
        return "boolean"
    if isinstance(inst, int):
        return "integer"
    if isinstance(inst, float):
        return "number"
    if isinstance(inst, str):
        return "string"
    if isinstance(inst, list):
        return "array"
    return "object"


def _resolve(ref, root):
    if not ref.startswith("#"):
        raise ValueError(f"unsupported $ref: {ref}")
    node = root
    for part in [p for p in ref[1:].split("/") if p]:
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def _join(path, key):
    if isinstance(key, int):
        return f"{path}[{key}]"
    return f"{path}.{key}" if path else str(key)


def validate(instance, schema, root=None):
    errors = []
    _check(instance, schema, root if root is not None else schema, "", errors)
    return [{"path": e[0] or "$", "message": e[1]} for e in errors]


def _check(inst, sch, root, path, errs):
    if sch is True or sch == {}:
        return
    if sch is False:
        errs.append((path, "no value is allowed here"))
        return
    if "$ref" in sch:
        _check(inst, _resolve(sch["$ref"], root), root, path, errs)
    if "type" in sch:
        names = sch["type"] if isinstance(sch["type"], list) else [sch["type"]]
        if not any(_type_ok(inst, n) for n in names):
            errs.append((path, f"expected {' or '.join(names)}, got {_type_name(inst)}"))
            return
    if "const" in sch and inst != sch["const"]:
        errs.append((path, f"must be {sch['const']!r}"))
    if "enum" in sch and inst not in sch["enum"]:
        errs.append((path, f"must be one of {sch['enum']}, got {inst!r}"))
    if isinstance(inst, str):
        if "minLength" in sch and len(inst) < sch["minLength"]:
            errs.append((path, f"shorter than {sch['minLength']} characters"))
        if "pattern" in sch and not re.search(sch["pattern"], inst):
            errs.append((path, f"does not match pattern {sch['pattern']}"))
    if isinstance(inst, (int, float)) and not isinstance(inst, bool):
        if "minimum" in sch and inst < sch["minimum"]:
            errs.append((path, f"smaller than {sch['minimum']}"))
    if isinstance(inst, list):
        if "minItems" in sch and len(inst) < sch["minItems"]:
            errs.append((path, f"needs at least {sch['minItems']} item(s)"))
        if "items" in sch:
            for i, item in enumerate(inst):
                _check(item, sch["items"], root, _join(path, i), errs)
    if isinstance(inst, dict):
        for key in sch.get("required", []):
            if key not in inst:
                errs.append((path, f"missing required property '{key}'"))
        props = sch.get("properties", {})
        for key, sub in props.items():
            if key in inst:
                _check(inst[key], sub, root, _join(path, key), errs)
        if "propertyNames" in sch:
            for key in inst:
                before = len(errs)
                _check(key, sch["propertyNames"], root, _join(path, key), errs)
                if len(errs) > before:
                    errs[before] = (errs[before][0], f"property name {key!r}: {errs[before][1]}")
        addl = sch.get("additionalProperties", True)
        for key, val in inst.items():
            if key in props:
                continue
            if addl is False:
                errs.append((path, f"unexpected property '{key}'"))
            elif isinstance(addl, dict):
                _check(val, addl, root, _join(path, key), errs)
    if "not" in sch:
        sub = []
        _check(inst, sch["not"], root, path, sub)
        if not sub:
            errs.append((path, "is not allowed here"))
    if "oneOf" in sch:
        branches = []
        for br in sch["oneOf"]:
            sub = []
            _check(inst, br, root, path, sub)
            branches.append(sub)
        ok = sum(1 for b in branches if not b)
        if ok != 1:
            if ok == 0:
                closest = min(branches, key=len)
                if len(closest) and len(branches) > 1:
                    errs.extend(closest)
                else:
                    errs.append((path, "does not match any allowed form"))
            else:
                errs.append((path, "matches more than one allowed form"))
