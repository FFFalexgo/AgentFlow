from copy import deepcopy
from typing import Any, Dict, Optional, TypeVar

from pydantic import BaseModel, ConfigDict

from .utils import get_dict_hash

T = TypeVar("T", bound=BaseModel)


class BaseModelNoExtra(BaseModel):
    model_config = ConfigDict(extra="forbid")


def get_pydantic_hash(obj: BaseModel, exclude: Optional[Dict[str, Any]] = None) -> str:
    """
    Generate a unique hash for the object based on its key fields.
    Returns a hex string representation of the hash.
    """
    hash_dict = obj.model_dump(exclude=exclude)
    return get_dict_hash(hash_dict)


def update_pydantic_model_with_dict(
    model_instance: T, update_data: Dict[str, Any]
) -> T:
    """
    Return an updated BaseModel instance based on the update_data.
    """
    # Integration: preserve Addict's recursive mapping merge without its dependency.
    # Lists/scalars replace; neither the model nor caller-owned patch is mutated.
    def merge(current: dict, patch: dict) -> None:
        for key, value in patch.items():
            if isinstance(current.get(key), dict) and isinstance(value, dict):
                merge(current[key], value)
            else:
                current[key] = value

    raw_data = model_instance.model_dump()
    merge(raw_data, deepcopy(update_data))
    return type(model_instance).model_validate(raw_data)
