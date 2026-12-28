"""Offline mapping source generator for the bounded int-only DTO profile."""
import re
from dataclasses import dataclass

IDENT = re.compile(r"[a-z][a-z0-9_]{0,47}\Z", re.ASCII)
TYPE_NAME = re.compile(r"[A-Z][A-Za-z0-9]{0,47}\Z", re.ASCII)
RESERVED = frozenset("actor as await bool break case class const continue define do else end enum false fi fnc for if import int let match method module mtd mut new null panic pub raise record return self spawn struct switch then throw trap true type void while with".split())

@dataclass(frozen=True)
class Field:
    identity: int
    name: str

def checked(fields):
    if type(fields) is not tuple or not 1 <= len(fields) <= 8:
        raise ValueError("bounded nonempty field tuple required")
    ids, names = set(), set()
    for field in fields:
        if (type(field) is not Field or type(field.identity) is not int
                or not 0 <= field.identity <= 2**31-1
                or type(field.name) is not str or not IDENT.fullmatch(field.name)
                or field.name in RESERVED or field.name in names
                or field.identity in ids):
            raise ValueError("invalid or duplicate field")
        ids.add(field.identity)
        names.add(field.name)
    return {f.identity: f for f in fields}

def mapping_expression(source_fields, target_fields, target_type, source_var):
    source = checked(source_fields)
    checked(target_fields)
    if (type(target_type) is not str or not TYPE_NAME.fullmatch(target_type)
            or type(source_var) is not str or not IDENT.fullmatch(source_var)
            or source_var in RESERVED):
        raise ValueError("invalid name")
    if any(f.identity not in source for f in target_fields):
        raise ValueError("missing field identity")
    args = [f"{source_var}.get_{source[f.identity].name}()" for f in target_fields]
    return target_type + "(" + ", ".join(args) + ")"
