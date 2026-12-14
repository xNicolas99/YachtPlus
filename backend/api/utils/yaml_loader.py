"""Bound YAML parsing before object construction."""
import re
import yaml
from fastapi import HTTPException


class _ComposeLoader(yaml.SafeLoader):
    # Compose interprets yes/no/on/off and sexagesimal scalars as strings.
    # Do not mutate PyYAML's global resolvers or the template loader.
    yaml_implicit_resolvers = {
        key: [(tag, pattern) for tag, pattern in entries
              if tag not in {"tag:yaml.org,2002:bool", "tag:yaml.org,2002:int",
                             "tag:yaml.org,2002:timestamp"}]
        for key, entries in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value):
            raise HTTPException(422, f"Duplicate YAML key in mapping starting on line {node.start_mark.line + 1}")
        return result


_ComposeLoader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$", re.I),
                                     list("tTfF"))
_ComposeLoader.add_implicit_resolver("tag:yaml.org,2002:int", re.compile(r"^[-+]?(?:0|[1-9][0-9_]*)$"),
                                     list("-+0123456789"))


def load_compose_yaml(content):
    return load_yaml(content, compose=True)


def load_yaml(content, *, compose=False):
    try:
        depth = 0
        for count, token in enumerate(yaml.scan(content)):
            if isinstance(token, yaml.tokens.AliasToken):
                raise HTTPException(422, "YAML aliases are not supported; inline their values")
            if isinstance(token, (yaml.tokens.BlockMappingStartToken, yaml.tokens.BlockSequenceStartToken,
                                  yaml.tokens.FlowMappingStartToken, yaml.tokens.FlowSequenceStartToken)):
                depth += 1
            elif isinstance(token, (yaml.tokens.BlockEndToken, yaml.tokens.FlowMappingEndToken, yaml.tokens.FlowSequenceEndToken)):
                depth -= 1
            if depth > 50 or count > 100000:
                raise HTTPException(422, "YAML document is too complex")
        return yaml.load(content, Loader=_ComposeLoader) if compose else yaml.safe_load(content)
    except yaml.YAMLError:
        raise HTTPException(422, "Invalid YAML document") from None
