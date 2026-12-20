"""Turn UANodeSet XML into the semantic domain model.

XML is treated strictly as a serialization format: tags are read once, converted to
domain objects, and never consulted again.  ``NamespaceIndex`` attributes are resolved
to namespace URIs immediately, so identity survives document merging and reduction.

The reader accepts the schema-conformant serialization defined by OPC 10000-6 — the
``http://opcfoundation.org/UA/2011/03/UANodeSet.xsd`` namespace, an ``Aliases`` table,
``<References><Reference ReferenceType="HasProperty">i=46</Reference></References>``,
``Definition``/``Field``, ``Models`` as ``ModelTableEntry`` — plus the older attribute
form this project used before (``TargetId``/``TypeId`` attributes, ``DefinitionType``).
Files written by this linker are schema-valid, so they parse back with the same reader.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

from lxml.etree import _Element, tostring

from nodeset_linker.models.identifiers import (
    UA_NAMESPACE_URI,
    ExpandedNodeId,
    IdentifierKind,
    NodeId,
    QualifiedName,
    decode_uri,
)
from nodeset_linker.models.namespace import (
    DocumentInfo,
    ModelInfo,
    Namespace,
    RolePermission,
    alias_from_uri,
)
from nodeset_linker.models.namespace_metadata import NAMESPACE_METADATA_TYPE_ID
from nodeset_linker.models.node import (
    NODE_CLASS_BY_XML_TAG,
    Definition,
    EnumValue,
    FieldMetadata,
    LocalizedText,
    OptionSetValue,
    Reference,
    StructureField,
    UADataType,
    UAInterface,
    UAMethod,
    UANode,
    UAObjectType,
    UAReferenceType,
    UAVariable,
    UAVariableType,
    UAView,
    UnionAlternative,
    is_placeholder,
)
from nodeset_linker.models.node_class import ModellingRule, NodeClass, NodeRole
from nodeset_linker.models.standard import STANDARD_DATA_TYPE_IDS as CANONICAL_DATA_TYPE_IDS
from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.xml import (
    copy_element,
    iter_root_children,
    new_element,
    parse_xml,
)

UA_NAMESPACE = "http://opcfoundation.org/UA/"

REFERENCE_TYPE_NODE_ID = 37

# Modelling rule *nodes* of the OPC UA namespace (OPC 10000-5). Older linker releases
# emitted 462/463 for placeholders and accepted 290/387 for ordinary rules; keep those
# spellings readable as legacy input, but always export the standard identifiers.
MANDATORY_RULE_IDS = {"78": ModellingRule.MANDATORY, "11510": ModellingRule.MANDATORY_PLACEHOLDER}
OPTIONAL_RULE_IDS = {"80": ModellingRule.OPTIONAL, "11508": ModellingRule.OPTIONAL_PLACEHOLDER}
OTHER_RULE_IDS = {"83": ModellingRule.EXPOSES_ITS_ARRAY}
LEGACY_RULE_IDS = {
    "290": ModellingRule.MANDATORY,
    "387": ModellingRule.OPTIONAL,
    "462": ModellingRule.MANDATORY_PLACEHOLDER,
    "463": ModellingRule.OPTIONAL_PLACEHOLDER,
}
RULE_IDS: Mapping[str, ModellingRule] = {
    **MANDATORY_RULE_IDS,
    **OPTIONAL_RULE_IDS,
    **OTHER_RULE_IDS,
    **LEGACY_RULE_IDS,
}

#: Standard reference types, so alias-less documents can still be classified.
STANDARD_REFERENCE_TYPE_IDS: Mapping[str, int] = {
    "HasChild": 34,
    "Organizes": 35,
    "HasEventSource": 36,
    "HasModellingRule": 37,
    "HasEncoding": 38,
    "HasDescription": 39,
    "HasTypeDefinition": 40,
    "GeneratesEvent": 41,
    "Aggregates": 44,
    "HasSubtype": 45,
    "HasProperty": 46,
    "HasComponent": 47,
    "HasNotifier": 48,
    "HasOrderedComponent": 49,
    "FromState": 51,
    "ToState": 52,
    "HasCause": 53,
    "HasEffect": 54,
    "HasHistoricalConfiguration": 56,
    "HasSubStateMachine": 117,
    "HasArgumentDescription": 129,
    "HasOptionalInputArgumentDescription": 131,
    "AlwaysGeneratesEvent": 3065,
    "HasTrueSubState": 9004,
    "HasFalseSubState": 9005,
    "HasCondition": 9006,
    "HasGuard": 15112,
    "HasDictionaryEntry": 17597,
    "HasInterface": 17603,
    "HasAddIn": 17604,
    # OPC 10000-3 1.05 additions: DataTypeRefinement family, IsDeprecated, AssociatedWith.
    "UsesDataTypeRefinement": 19814,
    "HasFieldDescription": 19815,
    "HasFieldDescriptionSetMandatory": 19816,
    "IsDisabledOptionalField": 19817,
    "UsesSubtypeRestriction": 19818,
    "AllowedSubtype": 19819,
    "HasDataTypeRefinement": 19846,
    "IsDeprecated": 23562,
    "HasStructuredComponent": 24136,
    "AssociatedWith": 24137,
}

#: Standard datatypes, so ``DataType="String"`` works without an ``Aliases`` table.
STANDARD_DATA_TYPE_IDS: Mapping[str, int] = {
    **CANONICAL_DATA_TYPE_IDS,
    # Legacy input spellings remain accepted, but are never canonical display names.
    "DataType": 25,
    "Enum": 29,
    "Message": 332,
}

#: The datatype a structure field or union alternative takes when it declares none: i=24 is
#: BaseDataType (OPC 10000-5), not String and not ExtensionObject.
BASE_DATA_TYPE_ID = 24


def _local(tag: object) -> str:
    """Strip the XML namespace, so both namespace spellings of a UANodeSet read alike.

    Comments and processing instructions carry a callable tag, not a string; they match
    nothing and are skipped.
    """
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _absolute_uri(value: str) -> bool:
    """Whether a ModelUri has an absolute URI scheme (including non-HTTP URNs)."""
    if not value or any(character.isspace() for character in value):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if not parsed.scheme:
        return False
    return parsed.scheme.lower() not in {"http", "https"} or bool(parsed.netloc)


def _xml_boolean(raw: str | None, *, default: bool, context: str) -> bool:
    """Parse the four XML Schema boolean spellings, rejecting other lexical values."""
    if raw is None:
        return default
    value = raw.strip()
    if value in {"true", "1"}:
        return True
    if value in {"false", "0"}:
        return False
    raise ParseError(f"{context} must be an XML boolean, got {raw!r}")


#: An encoding declaration is named after what it encodes: ``<DataType> Binary Encoding``.
#: The standard spellings of the encoding objects of OPC 10000-5 are exact names, not suffixes,
#: so a suffix like ``Binary`` would also classify unrelated objects — ``OPC Binary`` is a
#: schema dictionary, not an encoding of a datatype.
ENCODING_NAME_SUFFIX = "Encoding"
STANDARD_ENCODING_OBJECT_NAMES = frozenset(
    {
        "Default Binary",
        "DefaultBinary",
        "Default XML",
        "DefaultXml",
        "Default JSON",
        "DefaultJson",
    }
)


def _is_encoding_name(*names: str | None) -> bool:
    """Whether any of a node's names spells an encoding declaration."""
    return any(
        name is not None
        and (name.endswith(ENCODING_NAME_SUFFIX) or name in STANDARD_ENCODING_OBJECT_NAMES)
        for name in names
    )


def _children(element: _Element, name: str) -> list[_Element]:
    return [child for child in element if _local(child.tag) == name]


def _child(element: _Element, name: str) -> _Element | None:
    for child in element:
        if _local(child.tag) == name:
            return child
    return None


def ua_number(number: int) -> ExpandedNodeId:
    return ExpandedNodeId.local(NodeId.numeric_id(number), UA_NAMESPACE)


class NamespaceResolver:
    """Maps document-local namespace and server indexes onto URIs."""

    def __init__(self, namespaces: Sequence[Namespace], server_uris: Sequence[str] = ()) -> None:
        self._by_index: dict[int, str] = {
            ns.index_in_document: ns.uri for ns in namespaces if ns.index_in_document is not None
        }
        self._servers: tuple[str, ...] = tuple(server_uris)

    def uri_for_index(self, index: int) -> str | None:
        if index == 0:
            return UA_NAMESPACE  # index 0 is the OPC UA namespace in every document
        return self._by_index.get(index)

    def server_uri_for_index(self, index: int) -> str | None:
        """``svr=0`` means the server the document was written for: no qualification."""
        if index == 0:
            return None
        if 1 <= index <= len(self._servers):
            return self._servers[index - 1]
        return None

    def resolve(self, text: str, default_namespace: str = UA_NAMESPACE) -> ExpandedNodeId:
        """Resolve an XML identifier string to identity.

        An identifier without a namespace prefix belongs to the OPC UA namespace: that is
        how official NodeSets refer to their bases (``i=49``, ``ParentNodeId="i=2004"``).
        An ``ns=<index>`` or ``svr=<index>`` that the document did not declare is an error,
        never a silent fallback to namespace 0 — guessing would point the identifier at the
        wrong namespace and make the reduced file claim a node that does not exist.
        """
        namespace_uri: str | None = None
        server_uri: str | None = None
        local_parts: list[str] = []
        for part in text.split(";"):
            if part.startswith("nsu="):
                namespace_uri = decode_uri(part[4:])
            elif part.startswith("ns="):
                raw = part[3:]
                if not raw.isdigit():
                    raise ParseError(f"identifier {text!r} has a non-numeric ns= index")
                resolved = self.uri_for_index(int(raw))
                if resolved is None:
                    raise ParseError(
                        f"identifier {text!r} uses namespace index {raw}, which this document"
                        " does not declare in NamespaceUris"
                    )
                namespace_uri = resolved
            elif part.startswith("svu="):
                server_uri = decode_uri(part[4:])
            elif part.startswith("svr="):
                raw = part[4:]
                if not raw.isdigit():
                    raise ParseError(f"identifier {text!r} has a non-numeric svr= index")
                resolved_server = self.server_uri_for_index(int(raw))
                if int(raw) and resolved_server is None:
                    raise ParseError(
                        f"identifier {text!r} uses server index {raw}, which this document"
                        " does not declare in ServerUris"
                    )
                server_uri = resolved_server
            elif part.startswith("srv="):
                # Accept the non-standard spelling emitted by older linker versions.
                raw = part[4:]
                if raw.isdigit():
                    resolved_server = self.server_uri_for_index(int(raw))
                    if resolved_server is None:
                        raise ParseError(
                            f"identifier {text!r} uses server index {raw}, which this document"
                            " does not declare in ServerUris"
                        )
                    server_uri = resolved_server
                else:
                    server_uri = decode_uri(raw)
            elif part:
                local_parts.append(part)
        if not local_parts:
            raise ParseError(f"identifier without local part: {text!r}")
        return ExpandedNodeId(
            identifier=NodeId.parse(";".join(local_parts)),
            namespace_uri=namespace_uri or default_namespace,
            server_uri=server_uri,
        )


#: Root-level document metadata that a streamed parse must read before any node.
_HEADER_TAGS = (
    "NamespaceUris",
    "ServerUris",
    "Aliases",
    "Models",
    "Extensions",
    "NamespaceMetadata",
)


class NodeSetParser:
    """Parse one UANodeSet XML document into immutable domain objects."""

    def __init__(self) -> None:
        self.namespaces: list[Namespace] = []
        self.server_uris: tuple[str, ...] = ()
        self.models: tuple[ModelInfo, ...] = ()
        self.nodes: list[UANode] = []
        self.aliases: dict[str, ExpandedNodeId] = {}
        self.root_extensions: tuple[str, ...] = ()
        self.root_extension_namespaces: tuple[str, ...] = ()
        self.source_path: str | None = None
        self._resolver: NamespaceResolver = NamespaceResolver(())

    @classmethod
    def parse_file(cls, path: Path | str) -> Self:
        return cls().parse_path(Path(path))

    def parse_path(self, path: Path) -> Self:
        root = parse_xml(path).getroot()
        if _local(root.tag) != "UANodeSet":
            raise ParseError(f"{path}: root element {root.tag!r}, expected UANodeSet")

        self.source_path = str(path)
        self.namespaces = self._parse_namespaces(root)
        self.server_uris = self._parse_server_uris(root)
        self._resolver = NamespaceResolver(self.namespaces, self.server_uris)
        resolver = self._resolver
        self.aliases = self._parse_aliases(root, resolver)
        self.models = self._parse_models(root)
        self.root_extensions = self._serialized_children(root, "Extensions", "Extension")
        self._attach_model_version_info()
        self.nodes = [
            self._parse_node(el, resolver)
            for el in root
            if _local(el.tag) in NODE_CLASS_BY_XML_TAG
        ]
        return self

    @classmethod
    def parse_stream(cls, path: Path | str, *, cap: int | None = None) -> Self:
        return cls().parse_path_stream(Path(path), cap=cap)

    def parse_path_stream(self, path: Path, *, cap: int | None = None) -> Self:
        """Parse ``path`` incrementally: header tables first, then one node at a time.

        The document is streamed through :func:`nodeset_linker.utils.xml.iter_root_children`, so
        no DOM tree is ever built: each node element is converted to domain objects and released
        before the next one arrives.  The header tables are read in a first pass because a
        ``NamespaceIndex`` has to be resolved to a URI while the nodes are converted; they are
        tiny, and copying them out of the stream keeps the second pass independent of document
        order.  The same hardened parser options and the same byte cap apply — streaming is a
        memory strategy, not a relaxation.
        """
        header = new_element("UANodeSet")
        for element in iter_root_children(
            path, tags=_HEADER_TAGS, root_tag="UANodeSet", cap=cap
        ):
            header.append(copy_element(element))

        self.source_path = str(path)
        self.namespaces = self._parse_namespaces(header)
        self.server_uris = self._parse_server_uris(header)
        self._resolver = NamespaceResolver(self.namespaces, self.server_uris)
        resolver = self._resolver
        self.aliases = self._parse_aliases(header, resolver)
        self.models = self._parse_models(header)
        self.root_extensions = self._serialized_children(header, "Extensions", "Extension")
        self._attach_model_version_info()
        for element in iter_root_children(
            path, tags=tuple(NODE_CLASS_BY_XML_TAG), root_tag="UANodeSet", cap=cap, release=True
        ):
            self.nodes.append(self._parse_node(element, resolver))
        return self

    def document_info(self) -> DocumentInfo:
        if self.source_path is None:
            raise ParseError("parser has not parsed a document yet")
        model_namespaces = tuple(
            dict.fromkeys(
                info.namespace_uri
                for info in self.models
                if info.namespace_uri != UA_NAMESPACE_URI
            )
        )
        owned_namespaces = tuple(
            dict.fromkeys(
                namespace.uri
                for namespace in self.namespaces
                if namespace.uri != UA_NAMESPACE_URI
            )
        )
        candidates = model_namespaces or owned_namespaces
        if len(candidates) == 1:
            extension_namespaces = (candidates[0],) * len(self.root_extensions)
        else:
            extension_namespaces = ()
        return DocumentInfo(
            source_path=self.source_path,
            namespaces=tuple(self.namespaces),
            models=self.models,
            server_uris=self.server_uris,
            extensions_xml=self.root_extensions,
            extension_namespaces=extension_namespaces,
        )

    def _parse_namespaces(self, root: _Element) -> list[Namespace]:
        """Read ``NamespaceUris``.

        Index 0 is always the OPC UA namespace: a document that does not list it gets it
        implicitly, and a listed URI table starts at index 1.  Documents that spell out
        ``UriIndex`` (the older form) keep their explicit indexes.
        """
        uri_el = _child(root, "NamespaceUris")
        entries: list[Namespace] = []
        if uri_el is not None:
            for position, child in enumerate(uri_el):
                if _local(child.tag) != "Uri":
                    continue
                uri = (child.text or "").strip()
                raw_index = child.get("UriIndex")
                # Index 0 is the OPC UA namespace wherever it appears in the table: an
                # identifier without an ns= prefix means namespace 0 to every importer, so a
                # listed UA URI must not take another position's index.
                index = (
                    int(raw_index)
                    if raw_index is not None
                    else (0 if uri == UA_NAMESPACE else position + 1)
                )
                entries.append(
                    Namespace(uri=uri, alias=child.get("Alias"), index_in_document=index)
                )
        if not any(entry.uri == UA_NAMESPACE for entry in entries):
            entries.insert(0, Namespace(uri=UA_NAMESPACE, index_in_document=0))
        return entries

    def _parse_server_uris(self, root: _Element) -> tuple[str, ...]:
        """Read ``ServerUris``.

        OPC 10000-6 states that the ``ServerIndex`` of an ``ExpandedNodeId`` identifies an
        element of this table and that the first index is 1; index 0 is the server the
        document itself was written for, so it needs no entry.
        """
        table = _child(root, "ServerUris")
        if table is None:
            return ()
        entries = [(child.text or "").strip() for child in _children(table, "Uri")]
        return tuple(text for text in entries if text)

    def _parse_aliases(
        self, root: _Element, resolver: NamespaceResolver
    ) -> dict[str, ExpandedNodeId]:
        aliases: dict[str, ExpandedNodeId] = {}
        table = _child(root, "Aliases")
        if table is None:
            return aliases
        for alias_el in _children(table, "Alias"):
            name = alias_el.get("Alias")
            text = (alias_el.text or "").strip()
            if not name or not text:
                continue
            aliases[name] = resolver.resolve(text)
        return aliases

    def _parse_models(self, root: _Element) -> tuple[ModelInfo, ...]:
        """Read ``Models`` as the ``ModelTableEntry`` list defined by OPC 10000-6."""
        infos: list[ModelInfo] = []
        models_el = _child(root, "Models")
        if models_el is not None:
            for model in _children(models_el, "Model"):
                uri = model.get("ModelUri") or ""
                if not uri:
                    legacy = _child(model, "NamespaceUri")
                    if legacy is not None:
                        uri = (legacy.text or "").strip()
                    else:
                        uri = model.get("NamespaceUri") or ""
                if not _absolute_uri(uri):
                    name = model.get("ModelName") or ""
                    raise ParseError(
                        f"Model {name!r} has no absolute ModelUri/NamespaceUri URI: {uri!r}"
                    )
                name = model.get("ModelName") or alias_from_uri(uri) or ""
                entries = self._parse_required_model_entries(model)
                infos.append(
                    ModelInfo(
                        namespace_uri=uri,
                        model_name=name,
                        xml_schema_uri=model.get("XmlSchemaUri"),
                        version=model.get("Version"),
                        publication_date=model.get("PublicationDate"),
                        model_version=model.get("ModelVersion"),
                        required_models=tuple(entry.namespace_uri for entry in entries),
                        required_model_entries=entries,
                        role_permissions=self._parse_role_permissions(model, self._resolver),
                        access_restrictions=self._unsigned_attribute(
                            model.get("AccessRestrictions"),
                            name="AccessRestrictions",
                            maximum=65535,
                        ),
                    )
                )
        for metadata in _children(root, "NamespaceMetadata"):
            # A pre-schema spelling some projects used to state a namespace version.
            uri = metadata.get("Uri") or ""
            if not _absolute_uri(uri):
                continue
            infos.append(
                ModelInfo(
                    namespace_uri=uri,
                    model_name=alias_from_uri(uri) or "",
                    version=metadata.get("Version"),
                    publication_date=metadata.get("PublicationDate"),
                )
            )
        return tuple(infos)

    def _parse_required_model_entries(self, parent: _Element) -> tuple[ModelInfo, ...]:
        """Keep every RequiredModel entry, including currently invalid nested metadata."""
        entries: list[ModelInfo] = []
        for entry in _children(parent, "RequiredModel"):
            if _child(entry, "RolePermissions") is not None:
                raise ParseError("RequiredModel entries must not contain RolePermissions")
            if _children(entry, "RequiredModel"):
                raise ParseError("RequiredModel entries must not contain nested RequiredModels")
            uri = entry.get("ModelUri") or (entry.text or "").strip()
            if not uri:
                continue
            nested = self._parse_required_model_entries(entry)
            entries.append(
                ModelInfo(
                    namespace_uri=uri,
                    model_name=alias_from_uri(uri) or "",
                    xml_schema_uri=entry.get("XmlSchemaUri"),
                    version=entry.get("Version"),
                    publication_date=entry.get("PublicationDate"),
                    model_version=entry.get("ModelVersion"),
                    required_models=tuple(child.namespace_uri for child in nested),
                    required_model_entries=nested,
                    role_permissions=self._parse_role_permissions(entry, self._resolver),
                    access_restrictions=self._unsigned_attribute(
                        entry.get("AccessRestrictions"),
                        name="RequiredModel AccessRestrictions",
                        maximum=65535,
                    ),
                )
            )
        for entry in _children(parent, "RequiredModels"):
            # A pre-schema spelling that listed the URIs as text.
            uri = (entry.text or "").strip()
            if uri:
                entries.append(ModelInfo(namespace_uri=uri, model_name=alias_from_uri(uri) or ""))
        return tuple(entries)

    def _parse_role_permissions(
        self, element: _Element, resolver: NamespaceResolver
    ) -> tuple[RolePermission, ...]:
        wrapper = _child(element, "RolePermissions")
        if wrapper is None:
            return ()
        permissions: list[RolePermission] = []
        for child in _children(wrapper, "RolePermission"):
            raw_id = (child.text or "").strip()
            if not raw_id:
                raise ParseError("RolePermission without a RoleId")
            role_id = self.aliases.get(raw_id)
            if role_id is None:
                try:
                    role_id = resolver.resolve(raw_id)
                except ValueError as exc:
                    raise ParseError(f"invalid RolePermission RoleId {raw_id!r}: {exc}") from exc
            if role_id.server_uri is not None:
                raise ParseError(
                    f"RolePermission RoleId {raw_id!r} must not use a ServerUri"
                )
            mask = self._unsigned_attribute(
                child.get("Permissions"), name="RolePermission Permissions", maximum=2**32 - 1
            )
            permissions.append(RolePermission(role_id, mask or 0))
        return tuple(permissions)

    @staticmethod
    def _unsigned_attribute(
        raw: str | None, *, name: str, maximum: int
    ) -> int | None:
        if raw is None:
            return None
        try:
            value = int(raw)
        except ValueError as exc:
            raise ParseError(f"{name} must be an unsigned integer, got {raw!r}") from exc
        if not 0 <= value <= maximum:
            raise ParseError(f"{name} is outside 0..{maximum}: {raw!r}")
        return value

    def _attach_model_version_info(self) -> None:
        """Version information comes from the ``ModelTableEntry`` (OPC 10000-6/5)."""
        by_uri = {info.namespace_uri: info for info in self.models}
        updated: list[Namespace] = []
        for namespace in self.namespaces:
            info = by_uri.get(namespace.uri)
            updated.append(
                Namespace(
                    uri=namespace.uri,
                    alias=namespace.alias or (info.model_name if info else None),
                    index_in_document=namespace.index_in_document,
                    version=namespace.version or (info.version if info else None),
                    publication_date=(
                        namespace.publication_date
                        or (info.publication_date if info else None)
                    ),
                    xml_schema_uri=(
                        namespace.xml_schema_uri or (info.xml_schema_uri if info else None)
                    ),
                    model_version=namespace.model_version or (info.model_version if info else None),
                )
            )
        self.namespaces = updated

    def _parse_node(self, element: _Element, resolver: NamespaceResolver) -> UANode:
        tag = _local(element.tag)
        if tag not in NODE_CLASS_BY_XML_TAG:
            raise ParseError(f"unsupported element {tag!r}")
        node_class = NODE_CLASS_BY_XML_TAG[tag]
        node_id = resolver.resolve(element.get("NodeId") or "")
        browse_name = self._parse_browse_name(element.get("BrowseName") or "", resolver)
        references, modelling_rule = self._parse_references(element, resolver)
        definition = (
            self._parse_definition(element, resolver)
            if node_class is NodeClass.DATA_TYPE
            else None
        )
        type_definition = next(
            (ref.target for ref in references if ref.type_name == "HasTypeDefinition"), None
        )
        role = self._derive_role(
            node_class, references, browse_name, element, definition, type_definition
        )
        value = _child(element, "Value")
        value_dependencies = self._value_dependencies(value)
        value_identifiers = self._value_identifiers(value, resolver)
        value_qualified_names = self._value_qualified_names(value, resolver)

        common: dict[str, Any] = {
            "node_id": node_id,
            "browse_name": browse_name,
            "node_class": node_class,
            "display_name": self._text(_child(element, "DisplayName")),
            "description": self._text(_child(element, "Description")),
            "display_names": self._localized_texts(element, "DisplayName"),
            "descriptions": self._localized_texts(element, "Description"),
            "references": references,
            "modelling_rule": modelling_rule,
            "is_abstract": _xml_boolean(
                element.get("IsAbstract"), default=False, context=f"IsAbstract of {node_id}"
            ),
            "attributes": {key: (value or "") for key, value in element.attrib.items()},
            "symbolic_name": element.get("SymbolicName"),
            "parent_node_id": self._required_id(
                element.get("ParentNodeId"), context="ParentNodeId"
            ),
            "method_declaration_id": self._required_id(
                element.get("MethodDeclarationId"), context="MethodDeclarationId"
            ),
            "categories": tuple(
                text for text in (self._text(el) for el in _children(element, "Category")) if text
            ),
            "documentation": self._text(_child(element, "Documentation")),
            "value_xml": self._serialize(value),
            "value_semantics_key": _semantic_value_key(
                value, dict(value_identifiers), dict(value_qualified_names)
            ),
            "value_dependencies": value_dependencies,
            "value_identifiers": value_identifiers,
            "value_qualified_names": value_qualified_names,
            "extensions_xml": self._serialized_children(element, "Extensions", "Extension"),
            "role_permissions_xml": self._serialized_children(
                element, "RolePermissions", "RolePermission"
            ),
            "role_permissions": self._parse_role_permissions(element, resolver),
            "inverse_name": self._text(_child(element, "InverseName")),
            "inverse_names": self._localized_texts(element, "InverseName"),
            "translations_xml": self._serialized_elements(element, "Translation"),
            "argument_descriptions_xml": self._serialized_elements(
                element, "ArgumentDescription"
            ),
        }
        match node_class:
            case NodeClass.DATA_TYPE:
                return UADataType(
                    role=role,
                    definition=definition,
                    is_encoding=role is NodeRole.ENCODING,
                    **common,
                )
            case NodeClass.VARIABLE:
                return UAVariable(role=role, **self._variable_kwargs(element), **common)
            case NodeClass.VARIABLE_TYPE:
                return UAVariableType(role=role, **self._variable_kwargs(element), **common)
            case NodeClass.OBJECT_TYPE:
                return UAObjectType(role=role, **common)
            case NodeClass.REFERENCE_TYPE:
                return UAReferenceType(role=role, **common)
            case NodeClass.INTERFACE:
                return UAInterface(role=role, **common)
            case NodeClass.VIEW:
                return UAView(role=role, **common)
            case NodeClass.METHOD:
                return UAMethod(role=role, **common)
            case NodeClass.OBJECT:
                return UANode(role=role, **common)

    def _parse_browse_name(self, text: str, resolver: NamespaceResolver) -> QualifiedName:
        """Resolve a ``BrowseName`` onto the namespace its index points at."""
        return self._resolve_qualified_name(text, resolver, context="BrowseName")

    @staticmethod
    def _resolve_qualified_name(
        text: str, resolver: NamespaceResolver, *, context: str
    ) -> QualifiedName:
        """Resolve a serialized QualifiedName while retaining its source-index hint."""
        head, sep, name = text.partition(":")
        if sep and head.isdigit():
            index = int(head)
            uri = resolver.uri_for_index(index)
            if uri is None:
                raise ParseError(
                    f"{context} {text!r} uses namespace index {head},"
                    " which this document does not declare in NamespaceUris"
                )
            return QualifiedName(name=name, namespace_index=index, namespace_uri=uri)
        return QualifiedName(name=text)

    def _parse_references(
        self, element: _Element, resolver: NamespaceResolver
    ) -> tuple[tuple[Reference, ...], ModellingRule]:
        """Read references plus the modelling rule carried as a ``HasModellingRule``.

        The OPC UA serialization writes every reference as
        ``<References><Reference ReferenceType="…">target</Reference></References>``.  A
        modelling rule is the same construct pointing at a rule node; it becomes a node
        *attribute* here, so it never creates a graph edge.
        """
        refs: list[Reference] = []
        rule = ModellingRule.NO_RULE
        has_rule_reference = False
        for refs_el in _children(element, "References"):
            if refs_el.get("TargetId") or refs_el.get("TypeId") or refs_el.get("ReferenceType"):
                refs.append(self._legacy_reference(refs_el, resolver))
                continue
            for ref_el in _children(refs_el, "Reference"):
                raw_type = ref_el.get("ReferenceType") or ""
                target_text = (ref_el.text or "").strip()
                if not raw_type:
                    raise ParseError(
                        f"Reference without ReferenceType/TypeId: target {target_text!r}"
                    )
                if not target_text:
                    raise ParseError(f"Reference {raw_type!r} without target")
                reference_type, type_name = self._reference_type(raw_type, None, resolver)
                target = resolver.resolve(target_text)
                is_modelling_rule_reference = type_name == "HasModellingRule" or (
                    reference_type is not None
                    and reference_type.namespace == UA_NAMESPACE_URI
                    and reference_type.identifier.numeric == REFERENCE_TYPE_NODE_ID
                )
                if is_modelling_rule_reference:
                    if has_rule_reference:
                        raise ParseError(
                            "node has more than one HasModellingRule reference"
                        )
                    has_rule_reference = True
                parsed_rule = self._modelling_rule(reference_type, type_name, target)
                if parsed_rule is not None:
                    rule = parsed_rule
                    continue
                refs.append(
                    Reference(
                        target=target,
                        reference_type=reference_type,
                        type_name=type_name,
                        is_forward=_xml_boolean(
                            ref_el.get("IsForward"),
                            default=True,
                            context=f"IsForward of reference {raw_type!r}",
                        ),
                    )
                )
        legacy_rule_el = _child(element, "ModellingRule")
        if legacy_rule_el is not None:
            target = resolver.resolve(legacy_rule_el.get("Id") or "")
            rule = self._standard_rule(target) or ModellingRule.NO_RULE
        return tuple(refs), rule

    def _legacy_reference(self, element: _Element, resolver: NamespaceResolver) -> Reference:
        """The pre-schema attribute form: attributes instead of element content."""
        raw_type = element.get("ReferenceType") or ""
        type_id = element.get("TypeId")
        if type_id is None and not raw_type:
            raise ParseError(f"reference without ReferenceType/TypeId: {element.get('TargetId')!r}")
        reference_type, type_name = self._reference_type(raw_type, type_id, resolver)
        target_text = element.get("TargetId") or ""
        if not target_text:
            raise ParseError(f"reference {type_name or raw_type!r} without TargetId")
        return Reference(
            target=resolver.resolve(target_text),
            reference_type=reference_type,
            type_name=type_name,
            is_forward=_xml_boolean(
                element.get("IsForward"),
                default=True,
                context=f"IsForward of reference {type_name or raw_type!r}",
            ),
        )

    def _reference_type(
        self, raw_type: str, type_id: str | None, resolver: NamespaceResolver
    ) -> tuple[ExpandedNodeId | None, str]:
        """Resolve a reference type onto its identifier and browse name.

        XML names may be aliases from the document table, plain browse names, or an
        identifier.  Numeric ids without a name are completed after merging, when the
        reference type declaration itself is known.
        """
        node_id: ExpandedNodeId | None = resolver.resolve(type_id) if type_id else None
        name = ""
        if raw_type:
            aliased = self.aliases.get(raw_type)
            if aliased is not None:
                node_id = aliased
                name = raw_type
            elif "=" in raw_type:
                node_id = node_id or resolver.resolve(raw_type)
            else:
                name = raw_type
                number = STANDARD_REFERENCE_TYPE_IDS.get(raw_type)
                if number is not None:
                    node_id = ua_number(number)
        if node_id is None and name:
            number = STANDARD_REFERENCE_TYPE_IDS.get(name)
            node_id = ua_number(number) if number is not None else None
        if node_id is not None:
            if node_id.identifier.kind is IdentifierKind.STRING:
                number = STANDARD_REFERENCE_TYPE_IDS.get(node_id.identifier.value)
                if number is not None:
                    node_id = ua_number(number)
                elif not name:
                    name = node_id.identifier.value
            elif not name:
                number = node_id.identifier.numeric
                if number is not None:
                    name = _name_of_standard_reference(number)
        return node_id, name

    def _modelling_rule(
        self,
        reference_type: ExpandedNodeId | None,
        type_name: str,
        target: ExpandedNodeId,
    ) -> ModellingRule | None:
        """A ``HasModellingRule`` reference is a node attribute, never a graph edge."""
        if reference_type is None:
            if type_name != "HasModellingRule":
                return None
        elif (
            reference_type.namespace != UA_NAMESPACE_URI
            or reference_type.server_uri is not None
            or reference_type.identifier.numeric != REFERENCE_TYPE_NODE_ID
        ):
            return None
        return self._standard_rule(target)

    @staticmethod
    def _standard_rule(target: ExpandedNodeId) -> ModellingRule | None:
        if (
            target.namespace != UA_NAMESPACE_URI
            or target.server_uri is not None
            or target.identifier.kind is not IdentifierKind.NUMERIC
        ):
            return None
        return RULE_IDS.get(target.identifier.value)

    def _required_id(self, raw: str | None, *, context: str) -> ExpandedNodeId | None:
        """Resolve an identifier the document states explicitly.

        A spelling that neither the ``Aliases`` table nor a standard OPC UA name resolves is a
        ``ParseError``. Falling back would invent a datatype or a reference type: a variable
        would silently become ``BaseDataType``, two different unknown datatypes would compare
        as identical, and the reduced file would claim a contract its source never stated.
        """
        if not raw:
            return None
        resolved = self._resolve_id(raw)
        if resolved is None:
            raise ParseError(
                f"{context} {raw!r} is neither an alias of this document nor a standard OPC UA name"
            )
        return resolved

    def _resolve_id(self, raw: str | None) -> ExpandedNodeId | None:
        """Resolve an identifier that may be an alias name (``DataType="String"``)."""
        if not raw:
            return None
        if "=" in raw:
            return self._resolver.resolve(raw)
        aliased = self.aliases.get(raw)
        if aliased is not None:
            return aliased
        number = STANDARD_DATA_TYPE_IDS.get(raw) or STANDARD_REFERENCE_TYPE_IDS.get(raw)
        return ua_number(number) if number is not None else None

    def _serialized_children(self, element: _Element, wrapper: str, child: str) -> tuple[str, ...]:
        """Serialise opaque child elements (extensions, role permissions) verbatim."""
        parent = _child(element, wrapper)
        if parent is None:
            return ()
        return tuple(
            serialized
            for serialized in (self._serialize(el) for el in _children(parent, child))
            if serialized
        )

    def _variable_kwargs(self, element: _Element) -> dict[str, Any]:
        rank_raw = element.get("ValueRank")
        dims_raw = element.get("ArrayDimensions")
        return {
            "data_type": self._required_id(
                element.get("DataType"), context=f"DataType of {element.get('NodeId')}"
            ),
            "value_rank": int(rank_raw) if rank_raw is not None else None,
            "array_dimensions": tuple(part for part in (dims_raw or "").split(",") if part),
        }

    def _derive_role(
        self,
        node_class: NodeClass,
        references: tuple[Reference, ...],
        browse_name: QualifiedName,
        element: _Element,
        definition: Definition | None,
        type_definition: ExpandedNodeId | None,
    ) -> NodeRole:
        if is_placeholder(browse_name.name):
            return NodeRole.PLACEHOLDER
        if (
            type_definition is not None
            and type_definition.identifier.numeric == NAMESPACE_METADATA_TYPE_ID
            and type_definition.namespace == UA_NAMESPACE_URI
        ):
            return NodeRole.NAMESPACE_METADATA
        if (element.get("SymbolicName") or "").endswith("NamespaceMetadata"):
            return NodeRole.NAMESPACE_METADATA
        if browse_name.name.startswith("UA_NamespaceMetadata"):
            return NodeRole.NAMESPACE_METADATA
        if browse_name.name in {"InputArguments", "OutputArguments"}:
            return NodeRole.ARGUMENT
        if node_class in {NodeClass.DATA_TYPE, NodeClass.OBJECT} and _is_encoding_name(
            browse_name.name,
            element.get("SymbolicName"),
            self._text(_child(element, "DisplayName")),
        ):
            # Encoding nodes come in two spellings: a declaration named "…Encoding" and the
            # standard "Default Binary"/"Default XML"/"Default JSON" objects newer files point at.
            # Only those two shapes count: a bare "…Binary" suffix would also classify objects
            # that merely carry a binary format in their name, e.g. the OPC Binary schema
            # dictionary, as an undroppable encoding of some datatype.
            return NodeRole.ENCODING
        if node_class is NodeClass.DATA_TYPE:
            if browse_name.name.endswith(ENCODING_NAME_SUFFIX):
                return NodeRole.ENCODING
            if definition is not None:
                return {
                    "Structure": NodeRole.STRUCTURE,
                    "Enum": NodeRole.ENUM,
                    "Union": NodeRole.UNION,
                    "OptionSet": NodeRole.OPTION_SET,
                }.get(definition.kind, NodeRole.INSTANCE)
            if element.get("IsAbstract") == "true" or browse_name.name.endswith(
                ("Type", "Enumeration")
            ):
                return NodeRole.BASE_TYPE
            return NodeRole.INSTANCE
        if node_class is NodeClass.REFERENCE_TYPE:
            if element.get("IsAbstract") == "true":
                return NodeRole.ABSTRACT_TYPE
            return NodeRole.BASE_TYPE
        if node_class in {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE}:
            if element.get("IsAbstract") == "true":
                return NodeRole.ABSTRACT_TYPE
            return NodeRole.TYPE_DEFINITION
        if node_class is NodeClass.INTERFACE:
            return NodeRole.INTERFACE
        if node_class is NodeClass.METHOD:
            return NodeRole.METHOD
        if node_class is NodeClass.VIEW:
            return NodeRole.VIEW
        return NodeRole.INSTANCE

    def _parse_definition(
        self, element: _Element, resolver: NamespaceResolver
    ) -> Definition | None:
        """Read a datatype definition in both the schema form and the older spelling.

        The schema form is ``<Definition Name="…" IsUnion IsOptionSet><Field …/></Definition>``:
        enum values are fields with a ``Value``, structure fields carry a ``DataType``.
        """
        def_el = _child(element, "Definition")
        if def_el is None:
            return None
        raw_name = def_el.get("Name")
        qualified_name = (
            self._resolve_qualified_name(
                raw_name, resolver, context="DataTypeDefinition Name"
            )
            if raw_name
            else None
        )
        fields_el = _children(def_el, "Field")
        legacy_kind = def_el.get("DefinitionType")
        is_union = _xml_boolean(
            def_el.get("IsUnion"), default=False, context="DataTypeDefinition IsUnion"
        )
        is_option_set = _xml_boolean(
            def_el.get("IsOptionSet"),
            default=False,
            context="DataTypeDefinition IsOptionSet",
        )
        enum_only = bool(fields_el) and all(
            el.get("Value") is not None and el.get("DataType") is None for el in fields_el
        )
        kind = legacy_kind or (
            "OptionSet"
            if is_option_set
            else "Union" if is_union else "Enum" if enum_only else "Structure"
        )
        # A union states its alternatives as fields; naming them alternatives in an error
        # tells the reader which definition shape they wrote.
        member_label = "union alternative" if kind == "Union" else "field"
        fields = tuple(
            StructureField(
                name=el.get("Name") or "",
                # A field that declares no DataType takes the schema default, BaseDataType; a
                # spelling that cannot be resolved is an error, never a silent retyping.
                data_type=self._required_id(
                    el.get("DataType"), context=f"DataType of {member_label} {el.get('Name')!r}"
                )
                or ua_number(BASE_DATA_TYPE_ID),
                description=self._text(_child(el, "Description")),
                display_name=self._text(_child(el, "DisplayName")),
                is_optional=_xml_boolean(
                    el.get("IsOptional"),
                    default=False,
                    context=f"IsOptional of field {el.get('Name')!r}",
                ),
                metadata=self._field_metadata(el),
                display_names=self._localized_texts(el, "DisplayName"),
                descriptions=self._localized_texts(el, "Description"),
            )
            for el in fields_el
            if el.get("DataType") is not None or kind in {"Structure", "Union"}
        )
        enum_values = (
            tuple(
                EnumValue(
                    name=el.get("Name") or "",
                    value=int(el.get("Value") or 0),
                    description=self._text(_child(el, "Description")),
                    display_name=self._text(_child(el, "DisplayName")),
                    metadata=self._field_metadata(el),
                    display_names=self._localized_texts(el, "DisplayName"),
                    descriptions=self._localized_texts(el, "Description"),
                )
                for el in (
                    _children(def_el, "EnumeratedValues")
                    if legacy_kind == "Enum"
                    else [el for el in fields_el if el.get("Value") is not None]
                )
            )
            if kind == "Enum"
            else ()
        )
        option_values = (
            tuple(
                OptionSetValue(
                    name=el.get("Name") or "",
                    value=int(el.get("Value") or 0),
                    description=self._text(_child(el, "Description")),
                    display_name=self._text(_child(el, "DisplayName")),
                    metadata=self._field_metadata(el),
                    display_names=self._localized_texts(el, "DisplayName"),
                    descriptions=self._localized_texts(el, "Description"),
                )
                for el in (
                    _children(def_el, "Values")
                    if legacy_kind == "OptionSet"
                    else [el for el in fields_el if el.get("Value") is not None]
                )
            )
            if kind == "OptionSet"
            else ()
        )
        alternatives = (
            tuple(
                UnionAlternative(
                    name=el.get("Name") or "",
                    # Same rule as a structure field: no DataType means the schema default, an
                    # unresolvable spelling is a parse error.
                    data_type=self._required_id(
                        el.get("DataType"),
                        context=f"DataType of union alternative {el.get('Name')!r}",
                    )
                    or ua_number(BASE_DATA_TYPE_ID),
                    description=self._text(_child(el, "Description")),
                    display_name=self._text(_child(el, "DisplayName")),
                    metadata=self._field_metadata(el),
                    is_optional=_xml_boolean(
                        el.get("IsOptional"),
                        default=False,
                        context=f"IsOptional of union alternative {el.get('Name')!r}",
                    ),
                    display_names=self._localized_texts(el, "DisplayName"),
                    descriptions=self._localized_texts(el, "Description"),
                )
                for el in (
                    _children(def_el, "Alternatives")
                    if legacy_kind == "Union"
                    else [el for el in fields_el if el.get("DataType") is not None]
                )
            )
            if kind == "Union"
            else ()
        )
        return Definition(
            kind=kind,
            fields=fields,
            enum_values=enum_values,
            union_alternatives=alternatives,
            option_set_values=option_values,
            name=qualified_name.name if qualified_name is not None else None,
            symbolic_name=def_el.get("SymbolicName") or None,
            name_namespace_uri=(
                qualified_name.namespace_uri if qualified_name is not None else None
            ),
            name_namespace_index=(
                qualified_name.namespace_index if qualified_name is not None else None
            ),
        )

    def _value_dependencies(
        self, value: _Element | None
    ) -> tuple[tuple[str, ExpandedNodeId], ...]:
        """Identifiers a serialised ``<Value>`` points at, resolved while reading.

        A value names the encoding or the argument datatype it is encoded with, so an
        identifier that cannot be resolved is an error: silently skipping it would drop the
        dependency and let the reduction remove a datatype the value still names.
        """
        dependencies: dict[str, ExpandedNodeId] = {}
        if value is not None:
            for element in value.iter():
                if _local(element.tag) not in {"TypeId", "DataType"}:
                    continue
                identifier = _child(element, "Identifier")
                text = self._text(identifier)
                if text is None:
                    continue
                resolved = self._required_id(text, context="identifier inside <Value>")
                if resolved is None:
                    continue
                dependencies[text] = resolved
        return tuple(dependencies.items())

    def _value_identifiers(
        self, value: _Element | None, resolver: NamespaceResolver
    ) -> tuple[tuple[str, ExpandedNodeId], ...]:
        """Resolve NodeId-valued Variant fields so export can re-index them."""
        identifiers: dict[str, ExpandedNodeId] = {}
        wrappers = {"TypeId", "DataType", "NodeId", "ExpandedNodeId"}
        if value is not None:
            for element in value.iter():
                if _local(element.tag) not in wrappers:
                    continue
                text = self._text(_child(element, "Identifier"))
                if text is None:
                    continue
                resolved = self.aliases.get(text)
                if resolved is None:
                    try:
                        resolved = resolver.resolve(text)
                    except ValueError as exc:
                        raise ParseError(
                            f"identifier inside <Value> {text!r} is invalid: {exc}"
                        ) from exc
                identifiers[text] = resolved
        return tuple(identifiers.items())

    def _value_qualified_names(
        self, value: _Element | None, resolver: NamespaceResolver
    ) -> tuple[tuple[str, str], ...]:
        """Map Variant QualifiedName indexes to source namespace URIs."""
        names: dict[str, str] = {}
        if value is not None:
            for element in value.iter():
                if _local(element.tag) != "QualifiedName":
                    continue
                index_el = _child(element, "NamespaceIndex")
                if index_el is None or not (index_el.text or "").strip():
                    continue
                raw_index = (index_el.text or "").strip()
                if not raw_index.isdigit():
                    raise ParseError(
                        f"QualifiedName inside <Value> has a non-numeric NamespaceIndex "
                        f"{raw_index!r}"
                    )
                namespace_uri = resolver.uri_for_index(int(raw_index))
                if namespace_uri is None:
                    raise ParseError(
                        f"QualifiedName inside <Value> uses namespace index {raw_index}, "
                        "which this document does not declare in NamespaceUris"
                    )
                names[raw_index] = namespace_uri
        return tuple(names.items())

    def _field_metadata(self, element: _Element) -> FieldMetadata:
        """The optional ``DataTypeField`` attributes, kept as they were stated.

        Schema defaults are not recorded: a field without ``ValueRank`` is a scalar, and
        writing ``ValueRank="-1"`` back would add noise without adding meaning.
        """
        rank_raw = element.get("ValueRank")
        dims_raw = element.get("ArrayDimensions")
        max_raw = element.get("MaxStringLength")
        value_raw = element.get("Value")
        value = int(value_raw) if value_raw is not None else None
        is_optional = _xml_boolean(
            element.get("IsOptional"),
            default=False,
            context=f"IsOptional of field {element.get('Name')!r}",
        )
        return FieldMetadata(
            symbolic_name=element.get("SymbolicName"),
            value_rank=int(rank_raw) if rank_raw is not None else None,
            array_dimensions=tuple(part for part in (dims_raw or "").split(",") if part),
            max_string_length=int(max_raw) if max_raw is not None else None,
            allow_sub_types=_xml_boolean(
                element.get("AllowSubTypes"),
                default=False,
                context=f"AllowSubTypes of field {element.get('Name')!r}",
            ),
            value=value,
            is_optional=is_optional,
        )

    def _localized_texts(self, element: _Element, name: str) -> tuple[LocalizedText, ...]:
        return tuple(
            LocalizedText(text=child.text or "", locale=child.get("Locale"))
            for child in _children(element, name)
        )

    def _serialized_elements(self, element: _Element, name: str) -> tuple[str, ...]:
        return tuple(
            serialized
            for serialized in (self._serialize(child) for child in _children(element, name))
            if serialized
        )

    @staticmethod
    def _text(element: _Element | None) -> str | None:
        if element is None:
            return None
        text = str(element.text or "")
        return text.strip() if text.strip() else None

    @staticmethod
    def _serialize(element: _Element | None) -> str | None:
        """Keep an opaque XML fragment verbatim — values and extensions are data, not tags."""
        if element is None:
            return None
        serialized = tostring(element)
        return str(serialized.decode("utf-8"))


def _semantic_value_key(
    value: _Element | None,
    identifiers: dict[str, ExpandedNodeId],
    qualified_names: dict[str, str],
) -> tuple[object, ...] | None:
    """Return a value-tree key with document-local NodeId/QName indexes resolved.

    This is comparison metadata only: the original fragment is retained for export. XML
    namespace prefixes, attribute order and indentation between elements do not affect the key.
    """
    if value is None:
        return None

    identifier_wrappers = {"TypeId", "DataType", "NodeId", "ExpandedNodeId"}

    def significant_text(text: str | None, *, has_children: bool) -> str | None:
        if has_children and text is not None and not text.strip():
            return None
        return text

    def key(element: _Element, parent_name: str = "") -> tuple[object, ...]:
        name = _local(element.tag)
        children = list(element)
        text = significant_text(element.text, has_children=bool(children))
        if name == "Identifier" and parent_name in identifier_wrappers:
            raw = (element.text or "").strip()
            resolved = identifiers.get(raw)
            text_key: object = ("expanded-node-id", resolved) if resolved else ("raw", raw)
        elif name == "NamespaceIndex" and parent_name == "QualifiedName":
            raw = (element.text or "").strip()
            uri = qualified_names.get(raw)
            text_key = ("namespace-uri", uri) if uri is not None else ("index", raw)
        else:
            text_key = text
        tail = element.tail
        if tail is not None and not tail.strip():
            tail = None
        return (
            str(element.tag),
            tuple(sorted(element.attrib.items())),
            text_key,
            tuple(key(child, name) for child in children),
            tail,
        )

    return key(value)


def _name_of_standard_reference(number: int) -> str:
    for name, identifier in STANDARD_REFERENCE_TYPE_IDS.items():
        if identifier == number:
            return name
    return ""


def parse_nodeset(
    path: Path | str, *, stream: bool = False, cap: int | None = None
) -> tuple[list[UANode], DocumentInfo]:
    """Parse a NodeSet file and return its nodes plus document metadata.

    ``stream=True`` reads the document incrementally (see :meth:`NodeSetParser.parse_path_stream`):
    the same nodes, the same hardened parser, the same cap — only without holding the DOM tree.
    ``cap`` raises or lowers that limit; it is enforced while reading, never after.
    """
    parser = (
        NodeSetParser.parse_stream(path, cap=cap)
        if stream
        else NodeSetParser.parse_file(path)
    )
    return parser.nodes, parser.document_info()
