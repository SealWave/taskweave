"""Small, predictable JSON output contracts for user-configured agents."""

from typing import Any


_TYPES = {"string", "number", "boolean", "object", "array"}


def validate_output_schema(schema: dict[str, Any] | None) -> None:
    if schema is None:
        return
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("Output schema must declare type object")
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ValueError("Output schema must declare properties")
    if set(schema) - {"type", "properties", "required", "additionalProperties"}:
        raise ValueError("Output schema contains unsupported keywords")
    for name, property_schema in properties.items():
        if not isinstance(name, str) or not name or len(name) > 100:
            raise ValueError("Output schema property name is invalid")
        if not isinstance(property_schema, dict) or set(property_schema) != {"type"}:
            raise ValueError("Output schema properties must declare only a type")
        if property_schema["type"] not in _TYPES:
            raise ValueError("Output schema property type is invalid")
    required = schema.get("required", [])
    if not isinstance(required, list) or len(required) != len(set(required)):
        raise ValueError("Output schema required properties are invalid")
    if any(name not in properties for name in required):
        raise ValueError("Output schema required property is not declared")
    if "additionalProperties" in schema and not isinstance(schema["additionalProperties"], bool):
        raise ValueError("Output schema additionalProperties must be boolean")


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return False


def validate_structured_output(result: Any, schema: dict[str, Any] | None) -> None:
    """Raise `ValueError` if an agent output does not meet its saved contract."""
    if schema is None:
        return
    validate_output_schema(schema)
    if not isinstance(result, dict):
        raise ValueError("Agent result must be an object")
    properties = schema["properties"]
    for name in schema.get("required", []):
        if name not in result:
            raise ValueError(f"Agent result required property is missing: {name}")
    if schema.get("additionalProperties", True) is False:
        for name in result:
            if name not in properties:
                raise ValueError(f"Agent result property is not declared: {name}")
    for name, value in result.items():
        if name in properties and not _matches_type(value, properties[name]["type"]):
            raise ValueError(f"Agent result property {name} must be {properties[name]['type']}")
