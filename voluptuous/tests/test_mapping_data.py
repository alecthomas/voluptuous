from collections import UserDict

from voluptuous import Schema


def test_non_dict_mapping_is_validated_as_dictionary():
    schema = Schema({"a": int})

    assert schema(UserDict({"a": 1})) == {"a": 1}
