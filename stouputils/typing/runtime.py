
# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import sys
from collections.abc import Collection, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import fields, is_dataclass
from types import GenericAlias, UnionType
from typing import Any, TypeAliasType, cast, get_args, get_origin, overload

from .aliases import ClassInfo, IterAny, JsonDict

if sys.version_info >= (3, 13):
	from typing import TypeIs
else:
	from typing_extensions import TypeIs

# Constants
JSON_SCALARS: frozenset[type] = frozenset({str, int, float, bool, type(None)})
""" Types of the values JSON holds as they are, most of those found in any data. """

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
	>>> type Table[V, K] = dict[K, V]
	>>> is_generic_instance({"a": 1}, Table[int, str]), is_generic_instance({"a": 1}, Table[str, str])
	(True, False)
	"""
	while isinstance(type_hint, TypeAliasType) or isinstance(get_origin(type_hint), TypeAliasType):
		type_hint = value_of_alias(type_hint)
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

def value_of_alias(alias: Any) -> Any:
	""" The type that an alias made by the ``type`` statement stands for, a parameter it was not given being Any.

	>>> type Table[V, K] = dict[K, V]
	>>> value_of_alias(Table[int, str]), value_of_alias(Table), value_of_alias(JsonDict)
	(dict[str, int], dict[typing.Any, typing.Any], dict[str, typing.Any])
	"""
	definition: TypeAliasType = get_origin(alias) or alias
	value: Any = definition.__value__
	given: dict[Any, Any] = dict(zip(definition.__type_params__, get_args(alias), strict=False))
	parameters: tuple[Any, ...] = getattr(value, "__parameters__", ())
	return value[tuple(given.get(parameter, Any) for parameter in parameters)] if parameters else value

def matches_generic_alias(obj: Any, type_hint: GenericAlias) -> bool:
	""" The part of :func:`is_generic_instance` that handles a parameterized type such as ``list[int]``.

	The origin type is always checked. Its parameters are checked only for a one-parameter container, against every item,
	for a mapping, against every key and value, and for ``type[...]``, against the class given.
	Any other parameterized type is matched on its origin alone, as is an iterator, which reading its items would empty.

	>>> matches_generic_alias({"a": 1}, dict[str, int]), matches_generic_alias([1, "x"], list[int])
	(True, False)
	>>> matches_generic_alias((1, "x"), tuple[int, str]), matches_generic_alias(bool, type[int]), matches_generic_alias(str, type[int])
	(True, True, False)
	"""
	origin: Any = get_origin(type_hint)
	if not isinstance(obj, origin):
		return False

	args = type_hint.__args__
	if origin is type:
		return args[0] is Any or issubclass(cast(type, obj), args[0])
	if len(args) == 1 and isinstance(obj, Collection):
		return all(is_generic_instance(item, args[0]) for item in cast(IterAny, obj))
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

	Dataclasses and objects with a `to_dict()` method are converted to their dictionary representation,
	arrays and their numbers to the Python ones that their `tolist()` method gives, and any other iterable to a list.
	The content of each one is recursively processed.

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
	...     some_set: set[int]
	>>> convert_to_serializable(Point(3, 4, {1, 2, 3}))
	{'x': 3, 'y': 4, 'some_set': [1, 2, 3]}
	>>> convert_to_serializable(number * 2 for number in range(3))
	[0, 2, 4]
	"""
	if type(obj) in JSON_SCALARS or isinstance(obj, type):
		return cast(Any, obj)
	if hasattr(obj, "to_dict"):
		return convert_to_serializable(obj.to_dict())
	if is_dataclass(obj):
		return {field.name: convert_to_serializable(getattr(obj, field.name)) for field in fields(obj)}
	if isinstance(obj, Mapping):
		return {key: convert_to_serializable(value) for key, value in cast(Mapping[Any, Any], obj).items()}
	if hasattr(obj, "tolist"):
		return convert_to_serializable(obj.tolist())
	if isinstance(obj, Iterable) and not isinstance(obj, str | bytes):
		return [convert_to_serializable(item) for item in cast(IterAny, obj)]
	return obj

