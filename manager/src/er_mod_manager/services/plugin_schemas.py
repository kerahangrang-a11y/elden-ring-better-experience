from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_mod_manager.protocols import ProtocolKind, load_document, validate_data
from er_mod_manager.services.cache import ArtifactCache, cached_file_sha256
from er_mod_manager.services.ini_config import FieldSpec, IniEntry


class PluginSchemaError(ValueError):
    """Raised when a package-owned configuration schema cannot be used."""


@dataclass(frozen=True)
class SchemaGroup:
    id: str
    label: str
    description: str
    order: int
    field_count: int


@dataclass(frozen=True)
class ConfigFieldMatch:
    spec: FieldSpec
    group_id: str
    group_label: str
    group_order: int
    source: str


@dataclass(frozen=True)
class _StaticField:
    section: str
    key: str
    spec: dict[str, Any]
    group_id: str
    group_label: str
    group_order: int


@dataclass(frozen=True)
class _DynamicRule:
    section_prefix: str
    section_equals: str | None
    key: str | None
    key_prefix: str | None
    spec: dict[str, Any]
    label_template: str | None
    help_template: str | None
    group_id: str
    group_label: str
    group_order: int


class PluginConfigSchema:
    def __init__(
        self,
        *,
        path: Path,
        sha256: str,
        plugin_id: str,
        format_name: str,
        groups: tuple[SchemaGroup, ...],
        fields: tuple[_StaticField, ...],
        dynamic_rules: tuple[_DynamicRule, ...],
    ) -> None:
        self.path = path
        self.sha256 = sha256
        self.plugin_id = plugin_id
        self.format = format_name
        self.groups = groups
        self._fields = fields
        self._dynamic_rules = dynamic_rules

    @property
    def field_count(self) -> int:
        return len(self._fields)

    @property
    def dynamic_rule_count(self) -> int:
        return len(self._dynamic_rules)

    @classmethod
    def load(
        cls,
        path: Path,
        *,
        expected_plugin_id: str | None = None,
        cache: ArtifactCache | None = None,
    ) -> PluginConfigSchema:
        path = Path(path)
        try:
            document = load_document(path)
        except Exception as exc:
            raise PluginSchemaError(f"无法读取配置 schema {path}: {exc}") from exc
        errors = validate_data(document, ProtocolKind.PLUGIN_CONFIG)
        if errors:
            raise PluginSchemaError(f"配置 schema 无效 {path}: {'；'.join(errors[:4])}")
        plugin_id = str(document["plugin_id"])
        if expected_plugin_id is not None and plugin_id != expected_plugin_id:
            raise PluginSchemaError(
                f"配置 schema 的 plugin_id={plugin_id} 与插件清单 {expected_plugin_id} 不一致"
            )
        try:
            digest = (
                cached_file_sha256(path, cache)
                if cache is not None
                else _direct_sha256(path)
            )
        except OSError as exc:
            raise PluginSchemaError(f"无法计算配置 schema 哈希 {path}: {exc}") from exc
        return cls._from_document(path, digest, document)

    @classmethod
    def from_document(
        cls,
        path: Path,
        document: dict[str, Any],
        *,
        expected_plugin_id: str | None = None,
        digest: str | None = None,
    ) -> PluginConfigSchema:
        errors = validate_data(document, ProtocolKind.PLUGIN_CONFIG)
        if errors:
            raise PluginSchemaError(f"配置 schema 无效 {path}: {'；'.join(errors[:4])}")
        plugin_id = str(document["plugin_id"])
        if expected_plugin_id is not None and plugin_id != expected_plugin_id:
            raise PluginSchemaError(
                f"配置 schema 的 plugin_id={plugin_id} 与插件清单 {expected_plugin_id} 不一致"
            )
        document_digest = digest
        if document_digest is None:
            encoded = json.dumps(
                document,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            document_digest = hashlib.sha256(encoded).hexdigest()
        return cls._from_document(path, document_digest, document)

    @classmethod
    def _from_document(
        cls,
        path: Path,
        digest: str,
        document: dict[str, Any],
    ) -> PluginConfigSchema:
        groups: list[SchemaGroup] = []
        fields: list[_StaticField] = []
        for order, group in enumerate(document.get("groups", [])):
            group_id = str(group["id"])
            group_label = str(group["label"])
            group_fields = group.get("fields", [])
            groups.append(
                SchemaGroup(
                    id=group_id,
                    label=group_label,
                    description=str(group.get("description", "")),
                    order=order,
                    field_count=len(group_fields),
                )
            )
            for field in group_fields:
                fields.append(
                    _StaticField(
                        section=str(field["section"]),
                        key=str(field["key"]),
                        spec=dict(field),
                        group_id=group_id,
                        group_label=group_label,
                        group_order=order,
                    )
                )
        dynamic_rules: list[_DynamicRule] = []
        for index, rule in enumerate(document.get("dynamic_rules", [])):
            dynamic_rules.append(
                _DynamicRule(
                    section_prefix=str(rule["section_prefix"]),
                    section_equals=(
                        str(rule["section_equals"])
                        if isinstance(rule.get("section_equals"), str)
                        else None
                    ),
                    key=str(rule["key"]) if isinstance(rule.get("key"), str) else None,
                    key_prefix=(
                        str(rule["key_prefix"])
                        if isinstance(rule.get("key_prefix"), str)
                        else None
                    ),
                    spec=dict(rule["spec"]),
                    label_template=(
                        str(rule["label_template"])
                        if isinstance(rule.get("label_template"), str)
                        else None
                    ),
                    help_template=(
                        str(rule["help_template"])
                        if isinstance(rule.get("help_template"), str)
                        else None
                    ),
                    group_id=str(rule.get("group_id", "dynamic")),
                    group_label=str(rule.get("group_label", "动态配置")),
                    group_order=int(rule.get("group_order", 1000 + index)),
                )
            )
        return cls(
            path=path,
            sha256=digest,
            plugin_id=str(document["plugin_id"]),
            format_name=str(document["format"]),
            groups=tuple(groups),
            fields=tuple(fields),
            dynamic_rules=tuple(dynamic_rules),
        )

    def match(self, entry: IniEntry) -> ConfigFieldMatch | None:
        section = entry.section.casefold()
        key = entry.key.casefold()
        for field in self._fields:
            if field.section.casefold() == section and field.key.casefold() == key:
                spec = _field_spec(
                    field.spec,
                    group_id=field.group_id,
                    group_label=field.group_label,
                    group_order=field.group_order,
                )
                return ConfigFieldMatch(
                    spec=spec,
                    group_id=field.group_id,
                    group_label=field.group_label,
                    group_order=field.group_order,
                    source="static",
                )

        for rule in self._dynamic_rules:
            section_matches = section.startswith(rule.section_prefix.casefold())
            if (
                rule.section_equals is not None
                and section != rule.section_equals.casefold()
            ):
                section_matches = False
            if not section_matches:
                continue
            keyword: str | None = None
            if rule.key is not None:
                if key != rule.key.casefold():
                    continue
                keyword = entry.key
            elif rule.key_prefix is not None:
                prefix = rule.key_prefix.casefold()
                if not key.startswith(prefix):
                    continue
                keyword = entry.key[len(rule.key_prefix) :]
            else:
                continue
            spec = _field_spec(
                rule.spec,
                group_id=rule.group_id,
                group_label=rule.group_label,
                group_order=rule.group_order,
                label=_render_template(rule.label_template, entry.key, keyword),
                help_text=_render_template(rule.help_template, entry.key, keyword),
            )
            return ConfigFieldMatch(
                spec=spec,
                group_id=rule.group_id,
                group_label=rule.group_label,
                group_order=rule.group_order,
                source="dynamic",
            )
        return None


def _direct_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _render_template(
    template: str | None,
    full_key: str,
    keyword: str | None,
) -> str | None:
    if template is None:
        return None
    rendered = template.replace("{key}", full_key)
    rendered = rendered.replace("{keyword}", keyword or full_key)
    return rendered


def _field_spec(
    document: dict[str, Any],
    *,
    group_id: str,
    group_label: str,
    group_order: int,
    label: str | None = None,
    help_text: str | None = None,
) -> FieldSpec:
    kind = str(document["kind"])
    choices_document = document.get("choices", [])
    choices = tuple(
        (str(item["value"]), str(item["label"]))
        for item in choices_document
        if isinstance(item, dict)
    )
    default_step = 1.0
    decimals = int(document.get("decimals", 0 if kind == "int" else 1))
    minimum = document.get("minimum")
    maximum = document.get("maximum")
    return FieldSpec(
        kind=kind,
        label=label or str(document["label"]),
        help_text=help_text or str(document["help"]),
        minimum=float_or_int(minimum),
        maximum=float_or_int(maximum),
        step=float(document.get("step", default_step)),
        decimals=decimals,
        choices=choices,
        use_slider=bool(document.get("use_slider", False)),
        group_id=group_id,
        group_label=group_label,
        group_order=group_order,
        advanced=bool(document.get("advanced", False)),
        effective=str(document.get("effective", "live")),
        unit=str(document.get("unit", "")),
        difficulty=str(document.get("difficulty", "")),
        default=document.get("default"),
    )


def float_or_int(value: object) -> int | float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None
