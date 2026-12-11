
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import sys
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from dataclasses import asdict, is_dataclass
from types import GenericAlias, UnionType
from typing import Any, TypeAliasType, cast, get_origin, overload

from .aliases import ClassInfo, IterAny, JsonDict

if sys.version_info >= (3, 13):
	from typing import TypeIs
else:
	from typing_extensions import TypeIs

# Functions
## Is Generic Instance
@overload
def is_generic_instance[T](obj: Any, type_hint: type[T]) -> TypeIs[T]: ...
@overload
def is_generic_instance(obj: Any, type_hint: UnionType) -> TypeIs[Any]: ...
@overload
def is_generic_instance[T: tuple[ClassInfo, ...]](obj: Any, type_hint: T) -> TypeIs[T]: ...
@overload
def is_generic_instance[T: GenericAlias](obj: Any, type_hint: T) -> TypeIs[T]: ...
@overload
def is_generic_instance(obj: Any, type_hint: Any) -> TypeIs[Any]: ...

def is_generic_instance(obj: Any, type_hint: Any) -> TypeIs[Any]:
	""" Runtime equivalent of isinstance() for generic type hints.
	``is_generic_instance(my_dict, dict[str, int])`` checks that `my_dict` is a dictionary with string keys and integer values.

	Note:
		This function is not a perfect replacement for static type checking, and may not cover all edge cases or complex type hints.

	Args:
		obj:       The object to check.
		type_hint: The type hint to check against.
	Returns:
		True if `obj` matches `type_hint`, False otherwise.
	>>> is_generic_instance(5, int)
	True
	>>> is_generic_instance("hello", str)
	True
	>>> is_generic_instance([1, 2, 3], list)
	True
	>>> is_generic_instance([1, 2, 3], list[int])
	True
	>>> is_generic_instance([1, 2, 3], list[str])
	False
	>>> is_generic_instance({"a": 1}, dict[str, int])
	True
	>>> is_generic_instance({"a": 1}, dict[str, int] | Mapping)
	True
	>>> is_generic_instance({"a": 1}, dict[str, int] | Mapping | JsonDict)
	True
	>>> is_generic_instance({"a": 1}, (dict[str, int], Mapping, JsonDict))
	True
	>>> is_generic_instance([1, 2, 3], dict[str, int])
	False
	>>> is_generic_instance({"a": 1}, "dict[str, int] | Mapping | JsonDict")
	True
	"""
	while isinstance(type_hint, TypeAliasType):
		type_hint = type_hint.__value__
	if isinstance(type_hint, str):
		try:
			type_hint = eval(type_hint, globals())
		except Exception:  # noqa: BLE001 # evaluating a string annotation may raise anything
			return False
	if type_hint is Any:
		return True
	if isinstance(type_hint, UnionType):
		return any(is_generic_instance(obj, t) for t in type_hint.__args__)
	if isinstance(type_hint, tuple):
		return any(is_generic_instance(obj, t) for t in cast(Any, type_hint))
	if isinstance(type_hint, GenericAlias):
		return matches_generic_alias(obj, type_hint)
	return isinstance(obj, type_hint)

def matches_generic_alias(obj: Any, type_hint: GenericAlias) -> bool:
	""" The part of :func:`is_generic_instance` that handles a parameterized type such as ``list[int]``.

	The origin type is always checked. Its parameters are checked only for a one-parameter container, against every item,
	and for a mapping, against every key and value. Any other parameterized type is matched on its origin alone.

	>>> matches_generic_alias({"a": 1}, dict[str, int]), matches_generic_alias([1, "x"], list[int])
	(True, False)
	>>> matches_generic_alias((1, "x"), tuple[int, str])
	True
	"""
	if not isinstance(obj, get_origin(type_hint)):
		return False
	args = type_hint.__args__
	if len(args) == 1:
		return all(is_generic_instance(item, args[0]) for item in obj)
	if len(args) == 2 and isinstance(obj, dict | Mapping | MutableMapping):
		return all(is_generic_instance(k, args[0]) and is_generic_instance(v, args[1]) for k, v in cast(JsonDict, obj).items())
	return True

## Is Sequence
@overload
def is_sequence[T: Any](obj: Iterable[T]) -> TypeIs[Sequence[T]]: ...

@overload
def is_sequence(obj: Any) -> TypeIs[Sequence[Any]]: ...

def is_sequence(obj: Any) -> TypeIs[Sequence[Any]]:
	""" Return ``True`` if *obj* supports O(1) ``__len__`` and ``__getitem__``.

	Such objects are used as-is without copying their contents into a list.
	Plain iterators (``iter()``, generators, ...) return ``False``.

	>>> is_sequence(range(int(1e15)))
	True
	>>> is_sequence([1, 2, 3])
	True
	>>> is_sequence(iter(range(10)))
	False
	>>> is_sequence((x for x in range(10)))
	False
	"""
	return hasattr(obj, "__len__") and hasattr(obj, "__getitem__")


## Utility functions
def convert_to_serializable(obj: Any) -> Any:
	""" Recursively convert objects to JSON-serializable forms.

	Objects with a `to_dict()` or `asdict()` method are converted to their dictionary representation.
	Dictionaries and lists are recursively processed.

	Can also be used to convert nested structures containing custom objects,
	such as defaultdict, dataclasses, or other user-defined types.

	Args:
		obj: The object to convert
	Returns:
		The JSON-serializable version of the object
	>>> from typing import defaultdict
	>>> my_dict = defaultdict(lambda: defaultdict(int))
	>>> my_dict['a']['b'] += 6
	>>> my_dict['c']['d'] = 4
	>>> my_dict['a']
	defaultdict(<class 'int'>, {'b': 6})
	>>> my_dict['c']
	defaultdict(<class 'int'>, {'d': 4})
	>>> convert_to_serializable(my_dict)
	{'a': {'b': 6}, 'c': {'d': 4}}

	>>> from dataclasses import dataclass
	>>> @dataclass
	... class Point:
	...     x: int
	...     y: int
	...     some_list: list[int]
	>>> convert_to_serializable(Point(3, 4, [1, 2, 3]))
	{'x': 3, 'y': 4, 'some_list': [1, 2, 3]}
	"""
	if hasattr(obj, "to_dict"):
		return obj.to_dict()
	if is_dataclass(obj):
		return asdict(obj) # pyright: ignore[reportArgumentType]
	if is_generic_instance(obj, JsonDict | Mapping | MutableMapping):
		return {k: convert_to_serializable(v) for k, v in obj.items()}
	if is_generic_instance(obj, IterAny) and not isinstance(obj, (str, bytes)):
		return [convert_to_serializable(item) for item in obj]
	return obj

